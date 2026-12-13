"""
Read-only ledger views over Transaction — see SCHEMA.md's "four ledgers, as
queries over Transaction" table. Nothing here is stored; every balance is
computed at query time.
"""

from datetime import datetime, time, timedelta
from decimal import ROUND_DOWN, Decimal

from django.db.models import Case, DecimalField, F, Q, Sum, Value, When, Window
from django.db.models.functions import Coalesce
from django.utils import timezone

from accounts.models import StaffUser

from .models import ActivityLog, GameDay, GameDayPlayer, GameDaySummary, ProfitSplitArrangement, Transaction

ZERO = Value(0, output_field=DecimalField(max_digits=14, decimal_places=2))

# Debits reduce a player's balance (chips issued, money paid out to them).
DEBIT_TYPES = {
    Transaction.Type.CHIPS_OUT,
    Transaction.Type.PAYOUT,
    Transaction.Type.DEAL_TRANSFER_OUT,
    # Added 2026-09-25 — the dateless half of drawing down a carried
    # forward credit against a buy-in; see PLAYER_BALANCE_IN below and
    # Transaction.Type's own comment.
    Transaction.Type.PLAYER_BALANCE_OUT,
    # Added 2026-10-02 — the house's cut of a cash-out ("SPA In"), paired
    # with the full-amount CHIPS_IN it's deducted from — see
    # Transaction.Type.PROFIT_SPLIT_RETURN's own comment and
    # services._compute_profit_split_return.
    Transaction.Type.PROFIT_SPLIT_RETURN,
    # Added 2026-12-12 — chips arriving at this game-day from another table.
    Transaction.Type.TABLE_MOVE_IN,
}
# Credits increase a player's balance (chips returned, any form of payment, write-offs).
CREDIT_TYPES = {
    Transaction.Type.CHIPS_IN,
    Transaction.Type.PAYMENT_CASH,
    Transaction.Type.PAYMENT_TRANSFER,
    Transaction.Type.PAYMENT_POS,
    Transaction.Type.PAYMENT_DEAL,
    Transaction.Type.WRITE_OFF,
    Transaction.Type.DEAL_TRANSFER_IN,
    # Revised 2026-09-28 (was excluded from both sets — a balance-neutral
    # audit note only): the paired CHIPS_OUT next to a PROFIT_SPLIT_STAKE
    # row now always records the FULL physical buy-in (see
    # services.record_transaction), so the stake needs to be a real credit
    # to bring the player's balance back down to what they actually owe —
    # otherwise the house's share would silently double-count as the
    # player's own debt. See services._apply_profit_split_stake and
    # gaming/views.py's "SPA" label (constants/transactionTypes.js).
    Transaction.Type.PROFIT_SPLIT_STAKE,
    # Added 2026-09-25 — the ledger-visible, game-day-dated credit half of
    # drawing down a player's carried-forward credit against a buy-in; see
    # services.record_transaction and Transaction.Type's own comment.
    Transaction.Type.PLAYER_BALANCE_IN,
    # Added 2026-12-12 — chips leaving this game-day for another table (pairs
    # with TABLE_MOVE_IN, so the player's overall balance is unchanged).
    Transaction.Type.TABLE_MOVE_OUT,
}
# A table move counts as chips issued at the destination / returned at the source.
CHIPS_ISSUED_TYPES = {Transaction.Type.CHIPS_OUT, Transaction.Type.TABLE_MOVE_IN}
CHIPS_RETURNED_TYPES = {Transaction.Type.CHIPS_IN, Transaction.Type.TABLE_MOVE_OUT}
# Rake/tips have no player and never touch a player or game-day balance.
EXCLUDED_FROM_GAME_DAY_LEDGER = {Transaction.Type.RAKE, Transaction.Type.TIP}

# The only rows that actually touch the bank (see SCHEMA.md's Main account ledger filter).
MAIN_ACCOUNT_FILTER = Q(channel=Transaction.Channel.TRANSFER_DVA) | Q(type=Transaction.Type.PAYOUT)


def _with_signed_amount(queryset):
    """
    signed_amount is a row's TRUE value regardless of is_voided — the ledger
    LISTING functions below (_with_running_balance's callers) want a voided
    row's real original amount to display struck through, not zeroed out. The
    BALANCE/aggregate functions (player_balance, player_game_day_balance,
    game_day_summary_data, dashboard_totals, ...) call this directly on a
    queryset they've already filtered to is_voided=False themselves, so a
    voided row never actually reaches Sum() in those — this annotation being
    voided-agnostic is safe there too.
    """
    return queryset.annotate(
        signed_amount=Case(
            When(type__in=DEBIT_TYPES, then=-F('amount')),
            When(type__in=CREDIT_TYPES, then=F('amount')),
            default=ZERO,
            output_field=DecimalField(max_digits=14, decimal_places=2),
        )
    )


def _with_running_balance(queryset, partition_by=None):
    """
    Found live 2026-09-14: a voided row was being filtered out of every
    ledger listing entirely, contradicting HiFiVoidEntry.dc.html's own text
    ("This stays visible in the ledger... for audit — it isn't deleted") and
    this file's own frozen hi-fi mockups (HiFiGameDayLedger.dc.html shows a
    voided row inline, struck through, "VOIDED" in place of a balance).
    Callers must stop filtering is_voided=False out of their queryset — a
    voided row still needs to be a row here. Its real amount stays visible
    via signed_amount (see _with_signed_amount), but it must contribute
    ZERO to the running balance, via this separate `contribution` annotation
    the window function sums over instead of summing signed_amount directly.
    """
    # `id` as a tiebreaker — two rows created in the same request (e.g.
    # seating auto-issuing a CHIPS_OUT) can share a created_at down to the
    # microsecond; `id` guarantees a stable, insertion-order sort instead of
    # leaving ties to the database's whim.
    #
    # select_related('recorded_by') added 2026-09-25 alongside
    # TransactionSerializer.recorded_by_name (the "Auto-<Cashier Name>"
    # badge) — every caller of this helper serializes through
    # TransactionSerializer/LedgerEntrySerializer, so this avoids an N+1
    # query per row for that field.
    queryset = _with_signed_amount(queryset).select_related('recorded_by').order_by('created_at', 'id')
    queryset = queryset.annotate(
        contribution=Case(
            When(is_voided=True, then=ZERO),
            default=F('signed_amount'),
            output_field=DecimalField(max_digits=14, decimal_places=2),
        )
    )
    return queryset.annotate(
        running_balance=Window(
            expression=Sum('contribution'),
            partition_by=partition_by,
            order_by=[F('created_at').asc(), F('id').asc()],
        )
    )


def game_day_ledger(game_day):
    """
    All chip/payment activity for one game-day, in order, with the CLUB'S
    running balance — a single cumulative total across every player's
    interleaved transactions, matching CONCEPT.md's "Game-day ledger" worked
    example exactly (see LedgerMathTests). This is NOT any individual
    player's balance — see game_day_activity_feed below for that.
    """
    # Voided rows stay in (see _with_running_balance) — not filtered here.
    qs = Transaction.objects.filter(game_day=game_day).exclude(type__in=EXCLUDED_FROM_GAME_DAY_LEDGER)
    return _with_running_balance(qs)


def game_day_activity_feed(game_day):
    """
    Same rows as game_day_ledger (all players, ordered by time), but each
    row's running_balance is scoped to THAT ROW'S PLAYER only — added
    2026-09-14 for the Cashier's live "today's activity" feed on the Active
    Game-Day working screen, where "bal" next to a player's name means their
    own balance, not the club's aggregate net position. Conflating the two
    was a real bug: game_day_ledger's unpartitioned running_balance is
    correct for (and only for) the separate, spec'd Game-Day Ledger view.
    """
    # Voided rows stay in (see _with_running_balance) — not filtered here.
    qs = Transaction.objects.filter(game_day=game_day).exclude(type__in=EXCLUDED_FROM_GAME_DAY_LEDGER)
    return _with_running_balance(qs, partition_by=[F('player')])


def player_game_day_ledger(game_day, player):
    """One player's activity within a single game-day. Voided rows stay in — see _with_running_balance."""
    qs = Transaction.objects.filter(game_day=game_day, player=player).exclude(
        type__in=EXCLUDED_FROM_GAME_DAY_LEDGER
    )
    return _with_running_balance(qs)



# Distinct from services.DEAL_TYPES ({PAYMENT_DEAL, WRITE_OFF} — which
# game-days a Deal/write-off may target), and from
# DealTypePickerView.vue's own former client-side DEAL_TYPES constant this
# replaces — this is specifically "what DealTypePickerView.vue's Deal
# history section shows."
DEAL_HISTORY_TYPES = {
    Transaction.Type.WRITE_OFF, Transaction.Type.DEAL_TRANSFER_OUT,
    Transaction.Type.DEAL_TRANSFER_IN, Transaction.Type.PROFIT_SPLIT_STAKE,
}


def player_deal_history(player):
    """
    One player's Deal-related activity only (Fixed write-off, Transfer in/
    out, Profit-split stake) — DealTypePickerView.vue's "Deal history"
    section. Added 2026-09-28 replacing that view's own GET /transactions/
    ?player=<id> call, which the generic TransactionViewSet never actually
    filtered by player at all (the param was silently ignored) — every
    player's full deal history club-wide was being fetched and only
    filtered by TYPE client-side, the real cause of that page loading
    slowly once there was real data, and of TransactionSerializer's plain
    (non-annotated) rows showing NaN for Amount/Balance in a component
    that expects LedgerEntrySerializer's signed_amount/running_balance.
    running_balance is scoped to just these 4 types, not the player's full
    account activity — matching what this section actually shows, same as
    player_game_day_ledger scoping to one game-day. Voided rows stay in —
    see _with_running_balance.
    """
    qs = Transaction.objects.filter(player=player, type__in=DEAL_HISTORY_TYPES)
    return _with_running_balance(qs)


def outstanding_ledger(player=None):
    """Between-game-day activity (payments/deals) — running balance kept per player.
    Voided rows stay in — see _with_running_balance."""
    qs = Transaction.objects.filter(game_day__isnull=True)
    if player is not None:
        qs = qs.filter(player=player)
    return _with_running_balance(qs, partition_by=[F('player')])


def main_account_ledger():
    """Only DVA sweep-ins and payouts — the rows that actually touch the bank.
    Voided rows stay in — see _with_running_balance."""
    qs = Transaction.objects.filter(MAIN_ACCOUNT_FILTER)
    return _with_running_balance(qs)


def player_balance(player):
    """A player's lifetime balance across every game-day and outstanding period."""
    qs = _with_signed_amount(Transaction.objects.filter(player=player, is_voided=False))
    return qs.aggregate(total=Coalesce(Sum('signed_amount'), ZERO))['total']


def player_game_day_balance(player, game_day):
    """
    A player's signed balance within a single game-day only — not lifetime.
    Feeds both chips-limit enforcement (current game-day debt) and the
    Cashier-facing "today's balance" view (see CONCEPT.md's "Chips limit" and
    "Cashier player-history visibility").
    """
    qs = _with_signed_amount(Transaction.objects.filter(game_day=game_day, player=player, is_voided=False))
    return qs.aggregate(total=Coalesce(Sum('signed_amount'), ZERO))['total']


def bulk_player_balances(player_ids):
    """
    Every listed player's lifetime balance, in ONE query — added 2026-09-28
    after the Players list page (accounts.PlayerSerializer.get_balance)
    turned out to call player_balance(player) once per row, an N+1 that was
    genuinely slow even with a handful of players (each call is its own
    aggregate query/round-trip). Same math as player_balance, just grouped
    by player instead of filtered to one. A player with no transactions at
    all has no row in the result — callers should default missing ids to 0.
    """
    qs = _with_signed_amount(Transaction.objects.filter(player_id__in=player_ids, is_voided=False))
    rows = qs.values('player').annotate(total=Sum('signed_amount'))
    return {row['player']: row['total'] for row in rows}


def bulk_player_game_day_balances(player_ids, game_day):
    """Same as bulk_player_balances, scoped to one club night (every game-day on it) — see player_night_balance."""
    scope = {'game_day__night': game_day.night} if game_day.night is not None else {'game_day': game_day}
    qs = _with_signed_amount(
        Transaction.objects.filter(player_id__in=player_ids, is_voided=False, **scope)
    )
    rows = qs.values('player').annotate(total=Sum('signed_amount'))
    return {row['player']: row['total'] for row in rows}


def player_prior_balance(player, game_day):
    """
    A player's lifetime balance from BEFORE this game-day started — the
    lifetime total with tonight's own activity excluded. Used to decide
    whether a carried-forward figure is safe to show a Cashier at all; see
    cashier_visible_balance.
    """
    lifetime = player_balance(player)
    if game_day is None:
        return lifetime
    return lifetime - player_night_balance(player, game_day)


def player_night_balance(player, game_day):
    """
    A player's signed balance over every game-day on the same club night as
    `game_day` (added 2026-12-12). With several tables open at once, debt at
    table A must count when chips are issued at table B — and a table move
    (MOVE_OUT credit at A, MOVE_IN debit at B) nets to zero here. Falls back
    to the single game-day when it has no `night` (older rows).
    """
    if game_day is None:
        return Decimal('0')
    if game_day.night is None:
        return player_game_day_balance(player, game_day)
    qs = _with_signed_amount(Transaction.objects.filter(
        game_day__night=game_day.night, player=player, is_voided=False,
    ))
    return qs.aggregate(total=Coalesce(Sum('signed_amount'), ZERO))['total']


def player_chips_held(player, game_day):
    """Chips a player currently holds at one game-day: issued (incl. moved in) minus returned (incl. moved out)."""
    txns = Transaction.objects.filter(game_day=game_day, player=player, is_voided=False)
    return _sum_amount(txns.filter(type__in=CHIPS_ISSUED_TYPES)) - _sum_amount(txns.filter(type__in=CHIPS_RETURNED_TYPES))


def player_available_money(player):
    """Money a player actually has (lifetime balance, never negative) — non-poker buy-ins draw on this only."""
    return max(player_balance(player), Decimal('0'))


def cashier_visible_balance(player, game_day):
    """
    What a Cashier is allowed to see and draw new buy-ins against (see
    CONCEPT.md's "Cashier player-history visibility"). A DEBT carried over
    from before today stays completely invisible — the Cashier only ever
    sees tonight's own game-day activity in that case, same as before.

    A CREDIT carried over (the house owes the player from an earlier
    game-day) is the opposite: it's shown, and it's folded into the figure
    returned here so it gets drawn against before any of tonight's own
    buy-ins count as new debt against chips_limit or force a cash payment
    — see record_transaction's CHIPS_OUT branch and chips_room_remaining,
    which both consume this instead of the raw game-day balance.

    Once a carried-over credit is fully consumed, the value returned here
    can legitimately go negative — that negative portion is tonight's own
    net activity (today's buy-ins minus the credit that covered part of
    them), not old debt resurfacing, so showing it doesn't violate the
    visibility rule above.
    """
    today = player_night_balance(player, game_day) if game_day else Decimal('0')
    prior = player_prior_balance(player, game_day)
    return today + prior if prior >= Decimal('0') else today


def player_has_failed_payout(player, game_day):
    """
    Whether this player currently has a payout stuck at TRANSFER_FAILED
    tonight — Owner approved it but the real transfer didn't go through
    (see gaming.services.approve_payout). A Cashier who initiated the
    payout otherwise has no way to learn this short of asking the Owner,
    so it's surfaced as a status badge on the Cashier's player panel
    (see GameDaySeatedPlayerSerializer.get_payout_failed). Clears itself
    once the Owner retries approve_payout successfully (APPROVED) or
    rejects it (REJECTED + is_voided) — both move the same Transaction
    row off TRANSFER_FAILED, so no separate "acknowledge" step is needed.
    Added 2026-09-23.
    """
    return Transaction.objects.filter(
        game_day=game_day, player=player, type=Transaction.Type.PAYOUT,
        status=Transaction.Status.TRANSFER_FAILED, is_voided=False,
    ).exists()


def main_account_balance():
    qs = _with_signed_amount(Transaction.objects.filter(MAIN_ACCOUNT_FILTER, is_voided=False))
    return qs.aggregate(total=Coalesce(Sum('signed_amount'), ZERO))['total']


def current_open_game_day():
    """The most recently opened game-day still in progress, or None if none is open."""
    return GameDay.objects.filter(status=GameDay.Status.OPEN).order_by('-started_at').first()


def open_game_days():
    """Every OPEN game-day, oldest first (several can be open at once — one per table)."""
    return GameDay.objects.filter(status=GameDay.Status.OPEN).select_related('game', 'table').order_by('started_at', 'id')


def live_cashier_assignments(game_day):
    """Cashiers currently on this game with a live session (seen in the last few minutes)."""
    from accounts.authentication import cashier_session_is_live, session_live_minutes
    rows = game_day.assigned_cashiers.select_related('user') if game_day.pk else []
    minutes = session_live_minutes()
    return [a for a in rows if cashier_session_is_live(a, minutes)]


def assigned_game_day(user):
    """The open game-day a Cashier is working, or None."""
    from .models import CashierAssignment
    row = CashierAssignment.objects.filter(user=user, game_day__status=GameDay.Status.OPEN).select_related(
        'game_day__game', 'game_day__table').first()
    return row.game_day if row else None


def active_game_day_for(user):
    """
    The game-day this user's calls act on by default. A Cashier: only the game
    they picked since logging in (2026-12-13: they choose at every login, even
    when one game is open). Anyone else: the most recently opened one.
    """
    if getattr(user, 'role', None) == 'CASHIER':
        return assigned_game_day(user)
    return current_open_game_day()


def player_live_poker_seat(player, exclude_game_day=None):
    """The player's active seat at an OPEN poker game-day, if any."""
    qs = GameDayPlayer.objects.filter(
        player=player, left_at__isnull=True, game_day__status=GameDay.Status.OPEN,
    ).select_related('game_day__game', 'game_day__table')
    if exclude_game_day is not None:
        qs = qs.exclude(game_day=exclude_game_day)
    for seat in qs:
        if seat.game_day.is_poker:
            return seat
    return None


def player_live_poker_seat_tonight(player, game_day):
    """Like player_live_poker_seat, but only on the same club night as `game_day` (a stale open game-day from an earlier night never blocks a seat)."""
    qs = GameDayPlayer.objects.filter(
        player=player, left_at__isnull=True, game_day__status=GameDay.Status.OPEN,
    ).exclude(game_day=game_day).select_related('game_day__game', 'game_day__table')
    if game_day.night is not None:
        qs = qs.filter(game_day__night=game_day.night)
    for seat in qs:
        if seat.game_day.is_poker:
            return seat
    return None


def player_current_game_day(player):
    """Where a player's incoming money should land: live poker seat, else latest active seat, else None."""
    seat = player_live_poker_seat(player)
    if seat:
        return seat.game_day
    other = GameDayPlayer.objects.filter(
        player=player, left_at__isnull=True, game_day__status=GameDay.Status.OPEN,
    ).select_related('game_day').order_by('-added_at').first()
    return other.game_day if other else None


def game_day_players(game_day):
    """
    Players seated at a given game-day (see GameDayPlayer) — the Cashier-facing
    Players list, added 2026-09-13. Distinct from the full club roster
    (accounts.PlayerSerializer's plain queryset), which is still what a
    "seat an existing player" search should use. Includes departed players
    (left_at set) — "total" seated, not "active"; see active_game_day_players_count.
    """
    return GameDayPlayer.objects.filter(game_day=game_day).select_related('player').order_by('added_at')


def active_game_day_players_count(game_day):
    """Seated AND still at the table (left_at is null) — what
    max_active_players caps. Added 2026-09-14."""
    return GameDayPlayer.objects.filter(game_day=game_day, left_at__isnull=True).count()


# Fallback ONLY for a game-day with no `game` set at all — pre-2026-09-21
# historical rows, from before Game.max_players existed. Every game-day
# opened through the "Start game-day" flow has a `game`, so this is never
# hit going forward; kept for the same reason GameDay.game/table are
# nullable in the first place. Was a single hard-coded 9 shared by every
# game (gaming.services.MAX_ACTIVE_PLAYERS_PER_GAME_DAY, and a duplicate
# _MAX_SEAT_NUMBER here) — see Game.max_players' docstring.
_DEFAULT_MAX_PLAYERS = 9


def max_active_players(game_day):
    """
    The active-seat cap for THIS game-day — Table.max_players (Owner/Floor-
    Manager-editable, added 2026-09-23) when the table has its own override,
    else Game.max_players for the game actually being played tonight (Texas
    Hold'em 9, Omaha 8, ...), else _DEFAULT_MAX_PLAYERS for a legacy
    game-day with no `game` set. The one place both gaming.services
    (seating/moving a player) and free_seat_numbers below resolve the cap
    through, so the two can never drift apart the way the old duplicated
    constants could. Added 2026-09-21.
    """
    if game_day.table_id and game_day.table.max_players:
        return game_day.table.max_players
    if game_day.game_id:
        return game_day.game.max_players
    return _DEFAULT_MAX_PLAYERS


def free_seat_numbers(game_day):
    """
    Every seat number (1..MAX) NOT currently held by an active (left_at is
    null) seat — what the Cashier's "empty seat" pills are built from, and
    what a move/swap picker offers as valid destinations. Added 2026-09-17.
    """
    occupied = set(
        GameDayPlayer.objects.filter(
            game_day=game_day, left_at__isnull=True, seat_number__isnull=False,
        ).values_list('seat_number', flat=True)
    )
    return sorted(set(range(1, max_active_players(game_day) + 1)) - occupied)


PAYMENT_TYPES = {
    Transaction.Type.PAYMENT_CASH,
    Transaction.Type.PAYMENT_TRANSFER,
    Transaction.Type.PAYMENT_POS,
    Transaction.Type.PAYMENT_DEAL,
}


def _sum_amount(qs):
    return qs.aggregate(total=Coalesce(Sum('amount'), ZERO))['total']


# What a discardable game-day may contain besides nothing at all: one
# player's chips going out and coming back, plus the rows record_transaction
# pairs with those automatically (a Profit Split's SPA Out/In, and the
# "Player balance" credit drawn against a buy-in). Anything else — any
# payment, rake, tip, deal, payout — is real activity.
DISCARDABLE_TRANSACTION_TYPES = {
    Transaction.Type.CHIPS_OUT,
    Transaction.Type.CHIPS_IN,
    Transaction.Type.PROFIT_SPLIT_STAKE,
    Transaction.Type.PROFIT_SPLIT_RETURN,
    Transaction.Type.PLAYER_BALANCE_IN,
}


def game_day_is_discardable(game_day):
    """
    Whether an OPEN game-day has nothing worth keeping, so it can be
    discarded instead of closed (services.discard_empty_game_day). True
    when either no entries exist at all (seated players don't count), or
    exactly one player was issued chips and returned exactly that amount,
    with nothing else recorded besides those chips' automatic pairs (SPA
    Out/In, Player balance — SPA doesn't count as a payment). Any voided
    entry makes it non-discardable: a void is part of the audit trail.
    """
    if game_day.status != GameDay.Status.OPEN:
        return False
    txns = Transaction.objects.filter(game_day=game_day)
    if not txns.exists():
        return True
    if txns.filter(is_voided=True).exists():
        return False
    if txns.exclude(type__in=DISCARDABLE_TRANSACTION_TYPES).exists():
        return False
    chip_rows = txns.filter(type__in=(Transaction.Type.CHIPS_OUT, Transaction.Type.CHIPS_IN))
    if chip_rows.values('player_id').distinct().count() != 1:
        return False
    issued = _sum_amount(chip_rows.filter(type=Transaction.Type.CHIPS_OUT))
    returned = _sum_amount(chip_rows.filter(type=Transaction.Type.CHIPS_IN))
    return issued > 0 and issued == returned


def game_day_chips_totals(game_day):
    """
    Live chips out/in/rake/tip totals for one game-day (not the frozen
    close-time summary — see game_day_summary_data for that). Added
    2026-09-22 so record_transaction can enforce "chips returned can never
    exceed chips issued" before a new CHIPS_IN posts, catching a miscount on
    the spot rather than only at close (where chips_variance would
    otherwise be the first place it surfaced).

    rake_total/tips_total added 2026-09-23: rake and tips are chips that
    legitimately never come back as a CHIPS_IN (skimmed from play / handed
    to staff — same reasoning as game_day_summary_data's chips_variance,
    which this now mirrors) — a game-day-wide cap that didn't net these out
    would let more chips be "returned" than could physically still be on
    the table.
    """
    txns = Transaction.objects.filter(game_day=game_day, is_voided=False)
    return {
        'chips_out_total': _sum_amount(txns.filter(type__in=CHIPS_ISSUED_TYPES)),
        'chips_in_total': _sum_amount(txns.filter(type__in=CHIPS_RETURNED_TYPES)),
        'rake_total': _sum_amount(txns.filter(type=Transaction.Type.RAKE)),
        'tips_total': _sum_amount(txns.filter(type=Transaction.Type.TIP)),
    }


def game_day_summary_data(game_day):
    """
    Everything GameDaySummary needs, computed fresh from Transaction — called once,
    at close, by gaming.services.close_game_day. Never called live/read-only; a
    closed game-day's summary is a frozen snapshot, not recomputed on each read.
    """
    txns = Transaction.objects.filter(game_day=game_day, is_voided=False)
    chips_out_total = _sum_amount(txns.filter(type__in=CHIPS_ISSUED_TYPES))
    chips_in_total = _sum_amount(txns.filter(type__in=CHIPS_RETURNED_TYPES))
    rake_total = _sum_amount(txns.filter(type=Transaction.Type.RAKE))
    tips_total = _sum_amount(txns.filter(type=Transaction.Type.TIP))
    total_payments = _sum_amount(txns.filter(type__in=PAYMENT_TYPES))
    num_players = txns.filter(player__isnull=False).values('player').distinct().count()
    game_balance = _with_signed_amount(txns.exclude(type__in=EXCLUDED_FROM_GAME_DAY_LEDGER)).aggregate(
        total=Coalesce(Sum('signed_amount'), ZERO)
    )['total']
    return {
        'num_players': num_players,
        'chips_out_total': chips_out_total,
        'chips_in_total': chips_in_total,
        'rake_total': rake_total,
        'tips_total': tips_total,
        'chips_variance': chips_out_total - chips_in_total - rake_total - tips_total,
        'total_payments': total_payments,
        'game_balance': game_balance,
    }


def outstanding_chips_total():
    """
    Club-wide unreturned-chips liability — the live running sum of every closed
    game-day's variance (positive days add to it, negative/excess days pay it
    down). See CONCEPT.md's "Off-site chips."
    """
    return GameDaySummary.objects.aggregate(total=Coalesce(Sum('chips_variance'), ZERO))['total']


def total_rake_this_month():
    """
    Club-wide RAKE total since the start of the current calendar month
    (Africa/Lagos — settings.TIME_ZONE), across every game-day, open or
    closed alike (unlike outstanding_chips_total, which only ever sees
    closed game-days via GameDaySummary — rake posts live as RAKE
    transactions the moment it's recorded, no close needed to count here).
    Feeds the Owner Dashboard's "Total rake this month" stat card, which
    replaced "Unreturned chips" there on 2026-09-23 — Accountant's own
    dashboard still gets outstanding_chips_total, unchanged.

    Scoped by the game-day's own `started_at`, not each transaction's own
    `created_at` (revised 2026-10-02) — a game-day that starts late one
    month and runs past midnight into the next belongs, in full, to the
    month it started in. Without this, a rake entry posted after midnight
    on a game-day that opened the night before would count toward the new
    month instead of the one the whole night belongs to.
    """
    start_of_month = timezone.localtime(timezone.now()).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0,
    )
    return _sum_amount(
        Transaction.objects.filter(
            type=Transaction.Type.RAKE, is_voided=False, game_day__started_at__gte=start_of_month,
        )
    )


def dashboard_totals():
    """
    (total owed BY players, total owed TO players, debtor count, creditor
    count) across every player, in a single grouped query — feeds the
    Accountant/Owner dashboard. creditor_count added 2026-09-23 — the
    "Owed to players" stat card was reading debtor_count's own sibling
    number off a hardcoded "7 players" in DashboardView.vue until then; it
    now comes from here like everything else on that card.
    """
    per_player = (
        _with_signed_amount(Transaction.objects.filter(is_voided=False, player__isnull=False))
        .values('player')
        .annotate(balance=Sum('signed_amount'))
    )
    total_debt = sum((-row['balance'] for row in per_player if row['balance'] < 0), Decimal('0'))
    total_credit = sum((row['balance'] for row in per_player if row['balance'] > 0), Decimal('0'))
    debtor_count = sum(1 for row in per_player if row['balance'] < 0)
    creditor_count = sum(1 for row in per_player if row['balance'] > 0)
    return total_debt, total_credit, debtor_count, creditor_count


def _profit_split_periods_elapsed(arrangement, game_day):
    """
    For PER_GAME: how many OTHER distinct game-days this arrangement has
    already seen stake activity on ("periods_elapsed" — compared against
    max_resets, now a count of games played, not calendar periods), and
    the current period's own start (the current game-day's started_at, for
    display). `game_day` itself is excluded from the count — it answers
    "how many games came before this one," not "including it."

    For ONE_OFF (or no current game-day): always (0, arrangement.created_at)
    — a single period spanning the arrangement's whole lifetime.

    Revised 2026-10-02 (was wall-clock Daily/Weekly/Monthly stepping from
    created_at — see ProfitSplitArrangement.ResetCadence's own comment on
    why that was the wrong basis for a cap meant to apply per game night).
    Computed live from Transaction rows, never stored (see
    ProfitSplitArrangement's docstring).
    """
    if arrangement.reset_cadence == ProfitSplitArrangement.ResetCadence.ONE_OFF or game_day is None:
        return 0, arrangement.created_at
    # INDEFINITE refills per game-day exactly like PER_GAME (it just has no
    # games limit to compare this count against).
    other_games_played = (
        Transaction.objects.filter(
            profit_split_arrangement=arrangement, type=Transaction.Type.PROFIT_SPLIT_STAKE, is_voided=False,
        )
        .exclude(game_day=game_day)
        .values_list('game_day_id', flat=True)
        .distinct()
        .count()
    )
    return other_games_played, game_day.started_at


def profit_split_return_progress(arrangement, player, game_day):
    """
    Tonight's running totals needed to compute the house's payout-side cut
    at cash-out — see services._compute_profit_split_return, which reads
    these to apply payout_basis/payout_split_method against THIS game-day's
    own activity: this player's total buy-ins and total chips already
    returned tonight (before whatever CHIPS_IN is currently being
    recorded), and how much PROFIT_SPLIT_RETURN has already been taken
    against this arrangement tonight. The last figure is what lets a
    partial cash-out work correctly: the caller computes the target total
    cut against the night's running total (including the new CHIPS_IN),
    then subtracts this off, so two partial returns end up taking the same
    total a single full return would.
    """
    non_voided = Transaction.objects.filter(player=player, game_day=game_day, is_voided=False)
    return {
        'buy_ins_tonight': _sum_amount(non_voided.filter(type=Transaction.Type.CHIPS_OUT)),
        'returned_before_this': _sum_amount(non_voided.filter(type=Transaction.Type.CHIPS_IN)),
        'already_taken_tonight': _sum_amount(
            non_voided.filter(profit_split_arrangement=arrangement, type=Transaction.Type.PROFIT_SPLIT_RETURN),
        ),
    }


def profit_split_status(arrangement, game_day=None, now=None):
    """
    Everything needed to enforce/display a Profit Split arrangement,
    computed live — never stored, matching this file's "balances are
    computed, not stored" philosophy (SCHEMA.md). "How much the house has
    covered" is a live SUM over PROFIT_SPLIT_STAKE rows FK'd to this
    arrangement, never a mutable counter.

    `game_day` (added 2026-10-02, defaults to current_open_game_day()) is
    the game-day the caller is asking about — it determines the current
    PER_GAME period (ignored entirely for a ONE_OFF arrangement).
    """
    now = now or timezone.now()
    if game_day is None:
        seat = player_live_poker_seat(arrangement.player) if getattr(arrangement, 'player_id', None) else None
        game_day = seat.game_day if seat else current_open_game_day()
    periods_elapsed, period_start = _profit_split_periods_elapsed(arrangement, game_day)

    stake_qs = Transaction.objects.filter(
        profit_split_arrangement=arrangement, type=Transaction.Type.PROFIT_SPLIT_STAKE, is_voided=False,
    )
    is_indefinite = arrangement.reset_cadence == ProfitSplitArrangement.ResetCadence.INDEFINITE
    is_per_game = is_indefinite or arrangement.reset_cadence == ProfitSplitArrangement.ResetCadence.PER_GAME
    if is_per_game and game_day is not None:
        covered_this_period = stake_qs.filter(game_day=game_day).aggregate(
            total=Coalesce(Sum('amount'), ZERO),
        )['total']
    else:
        covered_this_period = stake_qs.filter(created_at__gte=period_start).aggregate(
            total=Coalesce(Sum('amount'), ZERO),
        )['total']
    cumulative_covered = stake_qs.aggregate(total=Coalesce(Sum('amount'), ZERO))['total']
    # What the house has taken back from this deal (its payout cuts, "SPA In").
    cumulative_returned = _sum_amount(
        Transaction.objects.filter(
            profit_split_arrangement=arrangement, type=Transaction.Type.PROFIT_SPLIT_RETURN, is_voided=False,
        )
    )
    # The house's result so far: positive = in profit, negative = at a loss.
    net_result = cumulative_returned - cumulative_covered
    # What the max total value is measured against. INDEFINITE: net exposure —
    # stake covered minus payout cuts, never below zero — so returns free the
    # limit up again. One-off / Per game: the gross amount ever covered.
    if is_indefinite:
        at_risk = max(cumulative_covered - cumulative_returned, Decimal('0'))
    else:
        at_risk = cumulative_covered

    # Priority order (per explicit instruction, 2026-10-02 — was end date →
    # number of games → total value): total value → end date → number of
    # games. The first one hit is reported as the reason.
    exhausted_reason = None
    if arrangement.max_cumulative_value is not None and at_risk >= arrangement.max_cumulative_value:
        exhausted_reason = 'max cumulative value reached'
    elif arrangement.ends_at and _past_last_covered_game_day(arrangement.ends_at, game_day, now):
        exhausted_reason = 'end date reached'
    elif arrangement.max_resets is not None and periods_elapsed >= arrangement.max_resets:
        exhausted_reason = 'max resets reached'

    if exhausted_reason is not None:
        available_this_period = Decimal('0')
    else:
        available_this_period = max(arrangement.cap_amount - covered_this_period, Decimal('0'))
        if arrangement.max_cumulative_value is not None:
            cumulative_remaining = max(arrangement.max_cumulative_value - at_risk, Decimal('0'))
            available_this_period = min(available_this_period, cumulative_remaining)

    return {
        'period_start': period_start,
        'periods_elapsed': periods_elapsed,
        'covered_this_period': covered_this_period,
        'cumulative_covered': cumulative_covered,
        'cumulative_returned': cumulative_returned,
        'net_result': net_result,
        'at_risk': at_risk,
        'is_exhausted': exhausted_reason is not None,
        'exhausted_reason': exhausted_reason,
        'available_stake_this_period': available_this_period,
    }


# A game-day that starts after midnight is still "that night's" game. The end date is
# the LAST game-day that gets stake cover: any game-day that STARTED before this local
# hour on the morning after it still counts, but certainly not past it.
END_DATE_GRACE_HOUR = 6


def _past_last_covered_game_day(ends_at, game_day, now):
    """
    Whether stake cover has ended under the arrangement's end date. Only the
    calendar date of `ends_at` in the club's timezone matters (what an
    Owner's date pick means — existing deals, stored as midnight UTC, read back
    as the same date in Lagos). Cover lasts until END_DATE_GRACE_HOUR the next
    morning, judged by when the game-day STARTED — not by the current time —
    so a late-starting night stays covered for every buy-in that night.
    With no game-day in play, falls back to the current time.
    """
    end_date = timezone.localtime(ends_at).date()
    cutoff = timezone.make_aware(
        datetime.combine(end_date + timedelta(days=1), time(END_DATE_GRACE_HOUR, 0)),
        timezone.get_current_timezone(),
    )
    reference = game_day.started_at if game_day is not None else now
    return reference >= cutoff


def profit_split_results(arrangement_ids):
    """
    The house's result per deal over the deal's WHOLE life — stake covered (SPA Out)
    vs payout cuts taken (SPA In), voided entries excluded — for several deals in
    one grouped query. Returns {arrangement_id: {'stake_total', 'return_total', 'net',
    'net_pct'}}. `net` = returns − stake: positive = in profit, negative = at a loss.
    `net_pct` = net as a percentage of stake covered, or None when no stake has been
    covered (a payout-only deal, or one with no activity yet).
    """
    rows = (
        Transaction.objects.filter(
            profit_split_arrangement_id__in=arrangement_ids,
            type__in=(Transaction.Type.PROFIT_SPLIT_STAKE, Transaction.Type.PROFIT_SPLIT_RETURN),
            is_voided=False,
        )
        .values('profit_split_arrangement_id', 'type')
        .annotate(total=Coalesce(Sum('amount'), ZERO))
    )
    stake = {}
    returned = {}
    for row in rows:
        target = stake if row['type'] == Transaction.Type.PROFIT_SPLIT_STAKE else returned
        target[row['profit_split_arrangement_id']] = row['total']
    return {
        arrangement_id: _profit_split_result(stake.get(arrangement_id, Decimal('0')), returned.get(arrangement_id, Decimal('0')))
        for arrangement_id in arrangement_ids
    }


def profit_split_results_by_player(player_ids):
    """
    The same figures as profit_split_results, but summed across EVERY deal each player has
    ever had (ended ones included) — the "lifetime of all deals" view of the Deals list
    (ClubSettings.deals_list_scope). Returns {player_id: {...}}; one grouped query.
    """
    rows = (
        Transaction.objects.filter(
            profit_split_arrangement__player_id__in=player_ids,
            type__in=(Transaction.Type.PROFIT_SPLIT_STAKE, Transaction.Type.PROFIT_SPLIT_RETURN),
            is_voided=False,
        )
        .values('profit_split_arrangement__player_id', 'type')
        .annotate(total=Coalesce(Sum('amount'), ZERO))
    )
    stake = {}
    returned = {}
    for row in rows:
        target = stake if row['type'] == Transaction.Type.PROFIT_SPLIT_STAKE else returned
        target[row['profit_split_arrangement__player_id']] = row['total']
    return {
        player_id: _profit_split_result(stake.get(player_id, Decimal('0')), returned.get(player_id, Decimal('0')))
        for player_id in player_ids
    }


def _profit_split_result(stake_total, return_total):
    net = return_total - stake_total
    net_pct = (net / stake_total * Decimal('100')).quantize(Decimal('0.1')) if stake_total > 0 else None
    return {'stake_total': stake_total, 'return_total': return_total, 'net': net, 'net_pct': net_pct}


def chips_room_remaining(player, game_day):
    """
    The Cashier-facing "how much more can this player be issued right
    now" — added 2026-09-28, replacing an earlier attempt
    (effective_chips_limit) that tried to show a single inflated ceiling
    paired against chips_used_today as an "X of Y used" badge. That
    pairing broke once any of tonight's buy-ins had partially consumed the
    deal's stake cap — net debt (X) and gross chips issued don't share a
    basis except for a single clean-slate buy-in. This function sidesteps
    that entirely: it's not paired against anything, it's a single live
    answer, always correct because it's derived fresh from the two
    quantities the system already tracks correctly:
      - L' = the player's own remaining debt room (chips_limit plus their
        current cashier_visible_balance — already reflects any chips
        they've returned mid-session, and any credit carried forward from
        a previous game-day that the house still owes them; see
        cashier_visible_balance).
      - A' = the deal's remaining stake cap this period
        (profit_split_status's available_stake_this_period).

    room = min(L' / (1 − stake%), L' + A')

    Same shape as the "total from a clean slate" formula, applied to what
    L' is at THIS moment instead of the arrangement's original totals —
    correct at every point in a night, not just before the first buy-in.
    Worked example (limit 750000, stake 50%, cap 1000000): before any
    buy-in, L'=750000, A'=1000000, room=min(1500000, 1750000)=1500000.
    After one 1500000 buy-in (uses the player's FULL debt room and
    exactly 750000 of the cap): L'=0, A'=250000, room=min(0, 250000)=0 —
    correctly zero, matching record_transaction's own block. Reduces to
    plain (chips_limit + current balance) whenever there's no active
    arrangement (or it's exhausted, or stake%<=0) — one formula, one code
    path, for both cases.

    record_transaction's own chips_limit enforcement does not call this
    function itself, but computes L' the same way (against the player's
    own portion after _apply_profit_split_stake) — kept as two call sites
    on the same cashier_visible_balance rather than one shared function,
    since this one is purely for display and the other is the actual gate.
    """
    if player.chips_limit is None:
        return None
    current_balance = cashier_visible_balance(player, game_day)
    remaining_debt_room = max(player.chips_limit + current_balance, Decimal('0'))

    arrangement = (
        ProfitSplitArrangement.objects.filter(player=player, is_active=True).order_by('-created_at').first()
    )
    if arrangement is None or arrangement.house_stake_pct <= 0:
        return remaining_debt_room
    status = profit_split_status(arrangement, game_day=game_day)
    if status['is_exhausted']:
        return remaining_debt_room

    stake_fraction = arrangement.house_stake_pct / Decimal('100')
    via_stake_ratio = remaining_debt_room / (Decimal('1') - stake_fraction)
    via_remaining_cap = remaining_debt_room + status['available_stake_this_period']
    # Always round down: rounding up could advertise ₦1 more than
    # record_transaction's own gate will actually allow.
    return min(via_stake_ratio, via_remaining_cap).quantize(Decimal('1'), rounding=ROUND_DOWN)


def deals_ledger_summary():
    """
    One row per game-day with any Profit Split stake (SPA Out) or return
    (SPA In) activity — added 2026-10-02 for the Owner-only Ledgers ->
    Deals page (views/accountant/LedgersDealsView.vue), copying
    GameDaysListView's own master/detail-on-one-page pattern. Per the
    user's explicit spec: Stake = that night's total SPA Out,
    ROI = that night's total SPA In, Net = Stake − ROI (can be negative —
    a night where the house's SPA In exceeded its SPA Out is a net GAIN,
    shown as a negative "cost" here; this is the opposite sign from the
    Owner dashboard's "Deals ROI" card, which nets the other way — see
    dashboard_deals_roi below).
    """
    game_day_ids = (
        Transaction.objects.filter(
            type__in=(Transaction.Type.PROFIT_SPLIT_STAKE, Transaction.Type.PROFIT_SPLIT_RETURN),
            is_voided=False, game_day__isnull=False,
        )
        .values_list('game_day_id', flat=True)
        .distinct()
    )
    rows = []
    for gd in GameDay.objects.filter(id__in=game_day_ids).order_by('-started_at'):
        txns = Transaction.objects.filter(game_day=gd, is_voided=False)
        stake_total = _sum_amount(txns.filter(type=Transaction.Type.PROFIT_SPLIT_STAKE))
        roi_total = _sum_amount(txns.filter(type=Transaction.Type.PROFIT_SPLIT_RETURN))
        rows.append({
            'game_day_id': gd.id, 'number': gd.number, 'date': gd.started_at,
            'stake_total': stake_total, 'roi_total': roi_total, 'net': stake_total - roi_total,
        })
    return rows


def deals_ledger_detail(game_day):
    """
    One row per (player, arrangement) with Profit Split activity on this
    one game-day — the detail table under deals_ledger_summary's row for
    it. Per the user's spec: Player/Chips (this player's total CHIPS_OUT
    tonight, not scoped to the arrangement — a player's whole night, same
    as every other per-player total in this file) / Deal ID (the
    arrangement's own pk — displayed as "PS-<id>" by the frontend) /
    house_stake_pct + the raw payout-split fields (the frontend formats
    "Stake / Split" itself, same convention as DealProfitSplitView.vue's
    own PAYOUT_METHOD_LABEL) / SPA (this arrangement's total SPA Out
    tonight) / Cash-out (this player's total CHIPS_IN tonight) / ROI (this
    arrangement's total SPA In tonight).
    """
    arrangement_ids = (
        Transaction.objects.filter(
            game_day=game_day, is_voided=False,
            type__in=(Transaction.Type.PROFIT_SPLIT_STAKE, Transaction.Type.PROFIT_SPLIT_RETURN),
        )
        .values_list('profit_split_arrangement_id', flat=True)
        .distinct()
    )
    rows = []
    for arr in ProfitSplitArrangement.objects.filter(id__in=arrangement_ids).select_related('player'):
        player_txns = Transaction.objects.filter(game_day=game_day, player=arr.player, is_voided=False)
        rows.append({
            'player_id': arr.player_id,
            'player_name': arr.player.display_name,
            'chips': _sum_amount(player_txns.filter(type=Transaction.Type.CHIPS_OUT)),
            'arrangement_id': arr.id,
            'house_stake_pct': arr.house_stake_pct,
            'payout_split_method': arr.payout_split_method,
            'custom_ratio_pct': arr.custom_ratio_pct,
            'fixed_amount': arr.fixed_amount,
            'spa': _sum_amount(
                player_txns.filter(profit_split_arrangement=arr, type=Transaction.Type.PROFIT_SPLIT_STAKE),
            ),
            'cash_out': _sum_amount(player_txns.filter(type=Transaction.Type.CHIPS_IN)),
            'roi': _sum_amount(
                player_txns.filter(profit_split_arrangement=arr, type=Transaction.Type.PROFIT_SPLIT_RETURN),
            ),
        })
    return rows


def dashboard_deals_roi():
    """
    This calendar month's net Profit Split result, club-wide — total SPA
    In minus total SPA Out, confirmed with the user for the Owner
    dashboard's "Deals ROI" card (added 2026-10-02, previously a "—"
    placeholder — see DashboardView.vue). Opposite sign from
    deals_ledger_summary's own Net column by design (per the user's
    answer): this is the house's own net GAIN for the month, not its net
    spend.

    Scoped by each transaction's own game-day's `started_at`, not the
    transaction's own `created_at` (revised 2026-10-02, same reasoning as
    total_rake_this_month) — a game-day that crosses into a new month
    keeps its SPA In/Out with the month it started in, in full.
    """
    now = timezone.localtime(timezone.now())
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    txns = Transaction.objects.filter(is_voided=False, game_day__started_at__gte=month_start)
    spa_out = _sum_amount(txns.filter(type=Transaction.Type.PROFIT_SPLIT_STAKE))
    spa_in = _sum_amount(txns.filter(type=Transaction.Type.PROFIT_SPLIT_RETURN))
    return spa_in - spa_out


def visible_activity(user):
    """
    What a given role is allowed to see in the Activity log — see
    ActivityLog's own docstring. Owner: everything. Accountant and Floor
    Manager: every Cashier's entries, plus their own. Cashier: their own
    only. Filters on the SNAPSHOT actor_role (not a live join to the
    actor's current role) for the same reason ActivityLog stores it that
    way — see that model's docstring.
    """
    if user.role == StaffUser.Role.OWNER:
        return ActivityLog.objects.all()
    if user.role in (StaffUser.Role.ACCOUNTANT, StaffUser.Role.FLOOR_MANAGER):
        return ActivityLog.objects.filter(Q(actor_role=StaffUser.Role.CASHIER) | Q(actor=user))
    return ActivityLog.objects.filter(actor=user)
