"""
Authorization rules and state-changing actions, kept out of views.py so each
rule is independently callable/testable. See CONCEPT.md's "Scope decisions"
and "Floor Manager" sections for the rules encoded here.
"""

from datetime import timedelta
from decimal import Decimal

from django.db import transaction as db_transaction
from django.utils import timezone

from accounts.models import AccountCode, FloorManager, Player, StaffMember, StaffUser

from tenants.features import feature_enabled

from . import selectors
from .activity import log_activity
from .exceptions import AuthorizationError, InvalidStateError, MinimumPlayerTimeNotMetError, TableFullError
from .models import (
    ActivityLog,
    CashierAssignment,
    ClubBankAccount,
    ClubSettings,
    ConversionRate,
    GameDay,
    GameDayPlayer,
    GameDaySummary,
    ProfitSplitArrangement,
    Transaction,
)

# record_transaction's own Activity log entry, keyed by Transaction.Type —
# only the types a Cashier/Owner actually chooses from the entry grid, not
# the system-generated side effects record_transaction ALSO creates
# internally (PROFIT_SPLIT_STAKE, PLAYER_BALANCE_IN/OUT — covered by the
# primary action's own entry) or the ones that go through their own
# dedicated function instead (DEAL_TRANSFER_OUT/IN via record_deal_transfer,
# PAYOUT via initiate_payout/approve_payout).
ACTIVITY_LOG_ACTION_BY_TRANSACTION_TYPE = {
    Transaction.Type.CHIPS_OUT: ActivityLog.Action.CHIPS_OUT,
    Transaction.Type.CHIPS_IN: ActivityLog.Action.CHIPS_IN,
    Transaction.Type.PAYMENT_CASH: ActivityLog.Action.PAYMENT,
    Transaction.Type.PAYMENT_TRANSFER: ActivityLog.Action.PAYMENT,
    Transaction.Type.PAYMENT_POS: ActivityLog.Action.PAYMENT,
    Transaction.Type.PAYMENT_DEAL: ActivityLog.Action.PAYMENT,
    Transaction.Type.RAKE: ActivityLog.Action.RAKE,
    Transaction.Type.TIP: ActivityLog.Action.TIP,
    Transaction.Type.WRITE_OFF: ActivityLog.Action.WRITE_OFF,
}

# A real table only has so many seats. Revised 2026-09-15: a departed player
# returns ONLY by being issued chips (CHIPS_OUT) — never a bare re-add — and
# that revival is capped exactly like creating a brand-new seat is. See
# _ensure_seated's `revive` param and PLAN.md's "leave the table" entry.
#
# The cap itself is now per-game (Texas Hold'em 9, Omaha 8 — see
# Game.max_players and selectors.max_active_players, added 2026-09-21); this
# constant survives ONLY as selectors.max_active_players' fallback for a
# legacy game-day with no `game` set. Every usage below resolves through
# that function now, not this constant directly.
MAX_ACTIVE_PLAYERS_PER_GAME_DAY = 9

# The one exception to "a closed game-day accepts no new entries" — see
# _require_open_game_day. A Deal/write-off made right after a game-day closes
# (it really happened during it, entered a few minutes late) can still be
# attributed to that specific night, never an older one.
DEAL_TYPES = {Transaction.Type.PAYMENT_DEAL, Transaction.Type.WRITE_OFF}


def _require_open_game_day(game_day, type=None):
    """
    Enforced server-side, not left to whichever frontend is calling in: a client
    can go stale (another device closed this game-day moments ago) or simply not
    be the sanctioned UI at all, so this can't be a client-side-only rule.

    One narrow exception (2026-09-15): a Deal/write-off (`type` in DEAL_TYPES)
    may target the game-day that JUST closed — the single most-recently-closed
    one, never any older one, and no other transaction type — matching the
    choice RosterDetailView.vue's Deal form actually offers the Owner.
    """
    if game_day is None or game_day.status == GameDay.Status.OPEN:
        return
    if type in DEAL_TYPES:
        last_closed = GameDay.objects.filter(status=GameDay.Status.CLOSED).order_by('-number').first()
        if last_closed is not None and last_closed.pk == game_day.pk:
            return
    raise InvalidStateError(f'Game-day {game_day.number} is closed — it cannot accept new entries.')


def club_night(moment):
    """The club night a moment belongs to: before 12:00 local counts as the previous night."""
    local = timezone.localtime(moment)
    return local.date() - timedelta(days=1) if local.hour < 12 else local.date()


def _require_cashier_on_game_day(operator, game_day):
    """
    One cashier, one game (2026-12-12). A Cashier may act only on the game they
    picked — or, if they haven't picked, on the only open game. The Owner,
    Accountant and Floor Manager can act on any open game-day. A closed
    game-day is left to _require_open_game_day. A Cashier with no game yet is
    assigned to the first one they act on.
    """
    if operator is None or getattr(operator, 'role', None) != StaffUser.Role.CASHIER:
        return
    if game_day is None or game_day.status != GameDay.Status.OPEN:
        return
    mine = selectors.assigned_game_day(operator)
    if mine is not None:
        if mine.pk != game_day.pk:
            raise AuthorizationError(
                f'You are working {game_day_label(mine)} — switch game to record entries on {game_day_label(game_day)}.'
            )
        return
    # No game picked yet: the first game they act on becomes theirs (the apps make them
    # choose before any screen opens, so this only covers direct API use).
    CashierAssignment.objects.update_or_create(user=operator, defaults={'game_day': game_day})


def game_day_label(game_day):
    parts = [f'Game-Day #{game_day.number}']
    if game_day.table_id:
        parts.append(game_day.table.name)
    return ' · '.join(parts)


def _require_no_other_poker_seat(game_day, player):
    """A player may hold at most one live poker seat at a time (any number of other games)."""
    if game_day is None or player is None or not game_day.is_poker:
        return
    # Lock the player row so two Cashiers seating the same player at once serialise here.
    Player.objects.select_for_update().filter(pk=player.pk).first()
    other = selectors.player_live_poker_seat_tonight(player, game_day)
    if other is not None:
        raise InvalidStateError(
            f'{player.display_name} is already playing at {game_day_label(other.game_day)} — '
            f'move them or have them leave first.'
        )


def _resolve_floor_manager(floor_manager_id, pin):
    """Returns the authorizing FloorManager, or None if no PIN was offered at all."""
    if not floor_manager_id or not pin:
        return None
    try:
        fm = FloorManager.objects.get(pk=floor_manager_id, is_active=True)
    except FloorManager.DoesNotExist:
        raise AuthorizationError('Unknown or inactive Floor Manager.')
    if not fm.check_pin(pin):
        raise AuthorizationError('Incorrect Floor Manager PIN.')
    return fm


def _resolve_owner_pin(owner_id, pin):
    """
    Returns the authorizing Owner (validated by their own PIN, not the operator's
    session), or None if no PIN was offered at all. Mirrors _resolve_floor_manager.
    """
    if not owner_id or not pin:
        return None
    try:
        owner = StaffUser.objects.get(pk=owner_id, role=StaffUser.Role.OWNER, is_active=True)
    except StaffUser.DoesNotExist:
        raise AuthorizationError('Unknown or inactive Owner.')
    if not owner.check_pin(pin):
        raise AuthorizationError('Incorrect Owner PIN.')
    return owner


def _resolve_owner_or_floor_manager(
    operator, floor_manager_id=None, floor_manager_pin=None, owner_id=None, owner_pin=None, action='This',
):
    """
    Shared by open_game_day and set_conversion_rate — both are Owner-or-Floor-
    Manager-gated. A Cashier is never the authorizer, even as the session that
    submits someone else's PIN: attribution comes from whichever PIN/login
    resolves here, never from `operator` beyond the operator.role == OWNER
    shortcut (a real Owner login needs no PIN). Returns (owner_or_None, fm_or_None).
    """
    fm = _resolve_floor_manager(floor_manager_id, floor_manager_pin)
    if operator.role == StaffUser.Role.OWNER:
        return operator, fm if fm else None
    owner = _resolve_owner_pin(owner_id, owner_pin) if fm is None else None
    if owner is None and fm is None:
        raise AuthorizationError(f'{action} requires the Owner (login or PIN) or a Floor Manager PIN.')
    return owner, fm


def open_game_day(
    number, started_at, operator, floor_manager_id=None, floor_manager_pin=None,
    owner_id=None, owner_pin=None, game=None, table=None, buy_in_amount=None,
):
    """
    Owner (own login, or PIN) or a Floor Manager PIN authorizes this — a Cashier
    is never the authorizer, under any circumstance. See CONCEPT.md's "Open
    Game-Day flow."

    Added 2026-09-21: optionally records which Game/Table this game-day is
    running and the Buy-in amount for it — the "Start game-day" flow's
    three steps (see PLAN.md's "Game/Table selection + two-step chip
    custody" entry). `buy_in_amount` defaults to `table.default_buy_in`
    when a table is given but no amount is specified — an independent
    choice each night, but with a pre-filled default (confirmed). All
    three stay optional so a game-day can still be opened without them,
    same as every game-day before this change.

    Revised 2026-09-23: sign-off itself is now optional, per
    ClubSettings.require_approval_open_game_day — off, and this skips
    straight to creating the game-day with no owner/fm at all (the
    frontend still shows a plain, PIN-less confirm step first; see
    usePlainConfirm.js).
    """
    if ClubSettings.load().require_approval_open_game_day:
        owner, fm = _resolve_owner_or_floor_manager(
            operator, floor_manager_id, floor_manager_pin, owner_id, owner_pin, action='Opening a game-day',
        )
    else:
        owner, fm = None, None
    if buy_in_amount is None and table is not None:
        buy_in_amount = table.default_buy_in
    open_now = GameDay.objects.filter(status=GameDay.Status.OPEN)
    if table is not None and open_now.filter(table=table).exists():
        raise InvalidStateError(f'{table.name} already has an open game-day.')
    if open_now.exists() and not feature_enabled('multi_table'):
        raise InvalidStateError('A game-day is already open — close it first (several games at once is not in your plan).')
    gd = GameDay.objects.create(
        night=club_night(started_at),
        number=number, started_at=started_at, status=GameDay.Status.OPEN,
        opened_by=owner, opened_by_floor_manager=fm,
        game=game, table=table, buy_in_amount=buy_in_amount,
    )
    log_activity(operator, ActivityLog.Action.OPEN_GAME_DAY, f'Opened Game-Day #{gd.number}', game_day=gd)
    return gd


def close_blocked_reason(game_day):
    """
    Why close_game_day would refuse outright right now, or None if it
    wouldn't — added 2026-09-22, shared with GameDayViewSet.close_preview
    so the Cashier sees this up front rather than only after entering a
    PIN. HARD block only, never overridable: every seated player must have
    left the table first — an active seat means someone's still mid-play,
    nothing to reconcile against yet. A chip discrepancy is a SEPARATE,
    acknowledgeable condition — see game_day_chip_discrepancy — not a hard
    block at all.
    """
    active_count = selectors.active_game_day_players_count(game_day)
    if active_count > 0:
        noun = 'player' if active_count == 1 else 'players'
        return f'{active_count} {noun} still at the table — everyone must leave before closing.'
    waiting = Transaction.objects.filter(
        game_day=game_day, type=Transaction.Type.TABLE_MOVE_IN, is_voided=False, arrival_confirmed_at__isnull=True,
    ).count()
    if waiting:
        return f'{waiting} chip move(s) from another table still need accepting — accept or send them back first.'
    return None


def game_day_chip_discrepancy(game_day):
    """
    None once chips fully reconcile for the night; otherwise a dict
    describing the gap, used by close_game_day's acknowledge-and-sign-off
    path (see its own docstring) and surfaced on GameDayViewSet.close_preview
    so the Cashier sees it before attempting to close.

    Deliberately built on the SAME chips_variance formula GameDaySummary
    already freezes at close (chips_out − chips_in − rake − tips), not a
    bare chips_out-vs-chips_in comparison — rake and tips are chips that
    legitimately never come back as a CHIPS_IN (skimmed from play, or
    handed to staff as a tip), so they're not a discrepancy; only whatever
    is still unaccounted for after those is. Added 2026-09-22.
    """
    data = selectors.game_day_summary_data(game_day)
    variance = data['chips_variance']
    if variance == 0:
        return None
    return {
        'chips_out_total': data['chips_out_total'],
        'chips_in_total': data['chips_in_total'],
        'rake_total': data['rake_total'],
        'tips_total': data['tips_total'],
        'amount': abs(variance),
        'direction': 'short' if variance > 0 else 'excess',
    }


def close_game_day(
    game_day, operator, floor_manager_id=None, floor_manager_pin=None,
    owner_id=None, owner_pin=None, discrepancy_reason='',
):
    """
    Closing is the night's final physical reconciliation, witnessed
    independently just like any other physical-count entry (CHIPS_OUT/IN,
    cash, rake, tip — see PHYSICAL_COUNT_TYPES): an ordinary close (chips
    fully reconciled) requires a Floor Manager PIN, full stop — no
    Owner-login bypass, unlike open_game_day/set_conversion_rate,
    deliberately: the whole point of a signature here is independent
    verification, which an Owner closing solo wouldn't provide.

    A chip discrepancy (see game_day_chip_discrepancy) does NOT block
    closing outright — a player may genuinely have walked off with chips,
    which isn't something anyone can fix on the spot — but it must be
    ACKNOWLEDGED: `discrepancy_reason` is required (raises otherwise), and
    authorization widens to Owner (own login or PIN) OR Floor Manager PIN
    for that close specifically — either may sign off on a deficit or an
    excess. The reason is frozen onto GameDaySummary.chip_discrepancy_reason
    for the audit trail. Revised 2026-09-22 — see PLAN.md's dated entry for
    the full history (was Cashier/Owner/FM, any one alone, no PIN, no gate
    of any kind, before this).

    Still hard-blocks on close_blocked_reason (players still seated) —
    nothing to sign off on there, it's just not ready yet. Writes the
    GameDaySummary snapshot once, here — it's never recomputed after.

    Revised 2026-09-23: the ORDINARY (no-discrepancy) path's PIN is now
    optional, per ClubSettings.require_approval_close_game_day — off, and
    `fm` just stays None. A chip discrepancy always still requires
    Owner-or-FM sign-off regardless of this flag: it's a genuine anomaly
    (chips didn't reconcile), not the routine close this flag streamlines.
    """
    reason = close_blocked_reason(game_day)
    if reason is not None:
        raise InvalidStateError(reason)

    discrepancy = game_day_chip_discrepancy(game_day)
    if discrepancy is not None:
        if not discrepancy_reason.strip():
            raise InvalidStateError(
                f"Chips don't reconcile (₦{discrepancy['amount']:,} {discrepancy['direction']}) — "
                f'a reason is required to close anyway.'
            )
        owner, fm = _resolve_owner_or_floor_manager(
            operator, floor_manager_id, floor_manager_pin, owner_id, owner_pin,
            action='Closing with a chip discrepancy',
        )
    elif ClubSettings.load().require_approval_close_game_day:
        fm = _resolve_floor_manager(floor_manager_id, floor_manager_pin)
        if fm is None:
            raise AuthorizationError('Closing a game-day requires a Floor Manager PIN.')
    else:
        fm = None

    game_day.status = GameDay.Status.CLOSED
    game_day.ended_at = timezone.now()
    game_day.closed_by = operator
    game_day.closed_by_floor_manager = fm
    game_day.save(update_fields=['status', 'ended_at', 'closed_by', 'closed_by_floor_manager'])
    CashierAssignment.objects.filter(game_day=game_day).delete()  # cashiers on this game pick another
    summary_data = selectors.game_day_summary_data(game_day)
    summary_data['chip_discrepancy_reason'] = discrepancy_reason.strip() if discrepancy is not None else ''
    GameDaySummary.objects.update_or_create(game_day=game_day, defaults=summary_data)
    log_activity(
        operator, ActivityLog.Action.CLOSE_GAME_DAY, f'Closed Game-Day #{game_day.number}', game_day=game_day,
        details={'discrepancy_reason': discrepancy_reason.strip()} if discrepancy is not None else {},
    )
    return game_day


def discard_empty_game_day(game_day, operator):
    """
    Deletes an OPEN game-day that has nothing worth keeping (see
    selectors.game_day_is_discardable) instead of closing it: no sign-off,
    no reconciliation, no GameDaySummary, nothing left in any ledger, and
    its number is free for the next game-day. Any staff role may do this.

    Its own entries (one player's chips out and back, with their automatic
    SPA/Player-balance pairs) are deleted with it, including the dateless
    PLAYER_BALANCE_OUT half of any carried credit a buy-in drew on, so that
    credit is the player's again. Seat rows and that night's exchange rates
    go with the game-day (CASCADE). Activity log entries stay, with their
    game-day/transaction links cleared, plus one new DISCARD_GAME_DAY entry.

    The game-day row is locked first, and emptiness re-checked under that
    lock: a seat or entry recorded on another device in the meantime either
    shows up here (refused) or waits on the lock and then fails, since its
    game-day is gone.
    """
    with db_transaction.atomic():
        try:
            game_day = GameDay.objects.select_for_update().get(pk=game_day.pk)
        except GameDay.DoesNotExist:
            raise InvalidStateError('This game-day no longer exists — it may already have been discarded.')
        if game_day.status != GameDay.Status.OPEN:
            raise InvalidStateError(f'Game-Day #{game_day.number} is already closed.')
        if not selectors.game_day_is_discardable(game_day):
            raise InvalidStateError(
                f'Game-Day #{game_day.number} has activity to reconcile — close it normally instead.'
            )
        number = game_day.number
        txns = list(Transaction.objects.filter(game_day=game_day))
        balance_out_ids = [
            t.linked_transaction_id for t in txns
            if t.type == Transaction.Type.PLAYER_BALANCE_IN and t.linked_transaction_id
        ]
        deleted, _ = Transaction.objects.filter(pk__in=[t.pk for t in txns] + balance_out_ids).delete()
        game_day.delete()
        log_activity(
            operator, ActivityLog.Action.DISCARD_GAME_DAY,
            f'Discarded Game-Day #{number} — nothing to reconcile',
            details={'number': number, 'entries_removed': deleted},
        )


def set_conversion_rate(
    currency, rate_to_naira, operator, game_day=None, floor_manager_id=None, floor_manager_pin=None,
    owner_id=None, owner_pin=None,
):
    """Owner (own login, or PIN) or a Floor Manager PIN. Cashier/Accountant cannot."""
    owner, fm = _resolve_owner_or_floor_manager(
        operator, floor_manager_id, floor_manager_pin, owner_id, owner_pin, action='Setting the FX rate',
    )
    return ConversionRate.objects.create(
        currency=currency, rate_to_naira=rate_to_naira, game_day=game_day,
        set_by=owner, set_by_floor_manager=fm,
    )


def _ensure_seated(game_day, player, operator=None, block_departed=False):
    """
    Idempotently ensures `player` has a GameDayPlayer row for `game_day` — a
    no-op for the between-game-day case (game_day is None) or rake/tip
    (player is None); called from both record_transaction and
    initiate_payout so a player can never have real activity tonight without
    also showing up in the Cashier's seated-players list.

    `block_departed` (renamed from `revive` 2026-09-22, default False) —
    pass True only for a CHIPS_OUT (record_transaction). Until 2026-09-22
    this silently cleared a departed player's left_at, reviving them onto
    whatever seat_number they still carried from before — but leave_table
    never clears seat_number, so that seat could since have been taken by
    someone else, and the Cashier had no chance to pick a (possibly
    different) seat first. Now it raises instead, directing the caller to
    gaming.services.rejoin_at_seat — an explicit seat pick, THEN chips.
    Every other transaction type, and initiate_payout, still record
    normally against a departed player without touching left_at at all
    (e.g. a Return-Chips correction after the fact — see PLAN.md).

    Creating a brand-new seat (never seated tonight, regardless of who's
    calling) is always capped — closes a gap where record_transaction/
    initiate_payout could otherwise seat a 10th active player without ever
    going through seat_player's check.
    """
    if game_day is None or player is None:
        return
    seat = GameDayPlayer.objects.filter(game_day=game_day, player=player).first()
    max_players = selectors.max_active_players(game_day)
    if seat is None:
        if selectors.active_game_day_players_count(game_day) >= max_players:
            raise TableFullError(
                f'The table is full ({max_players} active players right now) — '
                f"{player.display_name} wasn't seated. Try again once someone leaves the table.",
                player=player,
            )
        with db_transaction.atomic():
            _require_no_other_poker_seat(game_day, player)
            GameDayPlayer.objects.create(game_day=game_day, player=player, added_by=operator)
    elif block_departed and seat.left_at is not None:
        raise InvalidStateError(
            f'{player.display_name} left the table tonight — pick a seat to bring them back '
            f'(Rejoin) before issuing chips.'
        )


def _validate_seat_number(game_day, seat_number, exclude_player=None):
    """
    Raises a clean InvalidStateError for an out-of-range or already-taken
    seat, rather than letting the DB's partial-unique constraint (see
    GameDayPlayer.Meta) surface as a raw IntegrityError. `exclude_player`
    lets a player "take" the seat they're already sitting in (a no-op move).
    """
    max_players = selectors.max_active_players(game_day)
    if not (1 <= seat_number <= max_players):
        raise InvalidStateError(f'Seat number must be between 1 and {max_players}.')
    occupied = GameDayPlayer.objects.filter(game_day=game_day, seat_number=seat_number, left_at__isnull=True)
    if exclude_player is not None:
        occupied = occupied.exclude(player=exclude_player)
    if occupied.exists():
        raise InvalidStateError(f'Seat {seat_number} is already taken.')


def normalize_player_name(name):
    """Trim and collapse inner whitespace — "  Ada   Obi " and "Ada Obi" are the same name."""
    return ' '.join((name or '').split())


def player_name_taken(name, exclude_pk=None):
    """True if an ACTIVE player already has this name (case-insensitive)."""
    qs = Player.objects.filter(is_active=True, display_name__iexact=normalize_player_name(name))
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    return qs.exists()


def _assign_next_account_code(display_name, creation_key=None):
    """
    Creates a new Player, consuming the oldest available AccountCode row —
    added 2026-09-25, see AccountCode's own docstring. select_for_update
    inside its own atomic block so two Cashiers registering a new player at
    the same instant can never be handed the same code.

    Revised 2026-12-12 (duplicate players): a request carrying a
    `creation_key` that was already used returns THAT player and consumes
    nothing (a retry after a dropped response); and player names must be
    unique among active players. The name check runs after the code row is
    locked, so concurrent registrations are serialized through it.
    """
    display_name = normalize_player_name(display_name)
    if not display_name:
        raise InvalidStateError('A player needs a name.')
    if creation_key:
        existing = Player.objects.filter(creation_key=creation_key).first()
        if existing is not None:
            return existing
    with db_transaction.atomic():
        code_row = AccountCode.objects.select_for_update().filter(linked_player__isnull=True).first()
        if creation_key:
            existing = Player.objects.filter(creation_key=creation_key).first()
            if existing is not None:
                return existing
        if code_row is None:
            raise InvalidStateError(
                'No available account codes — add more from the Admin page before registering a new player.'
            )
        if player_name_taken(display_name):
            raise InvalidStateError(
                f'A player named "{display_name}" already exists — search for them instead, '
                'or add a nickname or initial to tell them apart.'
            )
        player = Player.objects.create(
            account_code=code_row.code, display_name=display_name, creation_key=creation_key or None,
        )
        code_row.linked_player = player
        code_row.save(update_fields=['linked_player'])
        return player


def seat_player(game_day, operator, player=None, player_fields=None, seat_number=None, creation_key=None):
    """
    The explicit "add a player for tonight" action — see CONCEPT.md's Buy-in
    flow. Either pass an existing `player`, or `player_fields` to create a new
    club-wide Player record and seat it in one call. Idempotent: seating an
    already-active player is a no-op, not an error.

    Registering a brand-new player (player_fields) always succeeds, even if
    the table is full — only seating them for tonight is capped (via
    _ensure_seated). Revised 2026-09-15: this can no longer revive a departed
    player at all — a departed player_id raises a clear InvalidStateError
    instead of silently re-seating them. Revised again 2026-09-22: bringing
    a departed player back is now rejoin_at_seat (explicit seat pick), not
    issuing them chips — see _ensure_seated's block_departed docstring.

    `seat_number` (added 2026-09-17, optional) assigns a specific numbered
    seat at the same time — used when the Cashier taps an empty seat
    directly. Left null (e.g. the bulk "+ Add Player" flow), the player is
    seated "unassigned" and can be placed into a seat later via move_seat.

    Added 2026-09-21, made OPT-IN 2026-10-02 (see
    ClubSettings.auto_issue_buy_in_on_seating, default off): if this
    game-day has a Table and a Buy-in amount set (see GameDay.table/
    buy_in_amount and the "Start game-day" flow), and this player has no
    CHIPS_OUT yet tonight, seating them can ALSO automatically issue that
    default buy-in — house to the player — with NO Floor Manager PIN at
    all. This is the one deliberate automation confirmed for this specific
    case (see record_transaction's `_skip_pin_check`); a manual top-up
    beyond this default still requires the PIN, exactly as before. Off by
    default: Issue Chips now pre-fills the same buy_in_amount (see
    TransactionEntryModal.vue), so the Cashier issues the first buy-in
    themselves instead of chips appearing with no action behind them.
    Wrapped in one atomic block with the seating itself: a rejection here
    (e.g. the default exceeds this player's chips_limit) rolls the seat
    back too, rather than leaving them seated but unchipped.

    Revised 2026-09-25: `player_fields` no longer carries `account_code` —
    a brand-new player is assigned the next available one from the
    AccountCode pool (see _assign_next_account_code) instead of a Cashier
    typing one in free-hand. Raises InvalidStateError if the pool is empty;
    the Add Player form is expected to check GET
    /account-codes/available-count/ first and disable itself, but this is
    the real, authoritative gate.
    """
    _require_open_game_day(game_day)
    _require_cashier_on_game_day(operator, game_day)
    if player is None:
        if not player_fields:
            raise ValueError('Either player or player_fields is required.')
        player = _assign_next_account_code(player_fields['display_name'], creation_key=creation_key)

    existing_seat = GameDayPlayer.objects.filter(game_day=game_day, player=player).first()
    if existing_seat is not None and existing_seat.left_at is not None:
        raise InvalidStateError(
            f'{player.display_name} left the table tonight — rejoin them at a seat instead of re-seating.'
        )
    if seat_number is not None:
        _validate_seat_number(game_day, seat_number, exclude_player=player)

    with db_transaction.atomic():
        _ensure_seated(game_day, player, operator)  # raises TableFullError for a brand-new seat at cap
        if seat_number is not None:
            GameDayPlayer.objects.filter(game_day=game_day, player=player).update(seat_number=seat_number)

        if (
            ClubSettings.load().auto_issue_buy_in_on_seating and
            game_day.table_id and game_day.buy_in_amount and
            not Transaction.objects.filter(
                game_day=game_day, player=player, type=Transaction.Type.CHIPS_OUT,
            ).exists()
        ):
            record_transaction(
                type=Transaction.Type.CHIPS_OUT, amount=game_day.buy_in_amount, recorded_by=operator,
                game_day=game_day, player=player, channel=Transaction.Channel.CASHIER,
                notes='Default buy-in on seating', _skip_pin_check=True,
            )
    # Only a genuinely new seating, or assigning a seat number that's
    # actually different, counts as the action — a plain idempotent re-call
    # (seat_player on an already-seated player, no seat_number change)
    # isn't one.
    newly_seated = existing_seat is None
    seat_assigned = seat_number is not None and (existing_seat is None or existing_seat.seat_number != seat_number)
    if newly_seated or seat_assigned:
        log_activity(
            operator, ActivityLog.Action.SEAT_PLAYER,
            f'Seated {player.display_name}' + (f' at seat {seat_number}' if seat_number is not None else ''),
            player=player, game_day=game_day,
        )
    return player


def move_seat(game_day, player, seat_number, operator=None):
    """
    Relocates an already-seated, still-active player into `seat_number` —
    the Cashier just picks a destination; this figures out whether that's a
    plain move (seat is free) or a SWAP (occupied by someone else) and
    handles both identically from the caller's point of view. Added
    2026-09-17.

    Swapping nulls both rows' seat_number first, inside one atomic block,
    before setting final values — sidesteps the partial-unique constraint
    (GameDayPlayer.Meta) without needing a DB-specific deferrable
    constraint, so it works the same on every backend.
    """
    _require_open_game_day(game_day)
    max_players = selectors.max_active_players(game_day)
    if not (1 <= seat_number <= max_players):
        raise InvalidStateError(f'Seat number must be between 1 and {max_players}.')
    seat = GameDayPlayer.objects.filter(game_day=game_day, player=player, left_at__isnull=True).first()
    if seat is None:
        raise InvalidStateError(f"{player.display_name} isn't currently seated at tonight's table.")

    with db_transaction.atomic():
        occupant = GameDayPlayer.objects.filter(
            game_day=game_day, seat_number=seat_number, left_at__isnull=True,
        ).exclude(pk=seat.pk).first()
        previous_seat_number = seat.seat_number
        seat.seat_number = None
        seat.save(update_fields=['seat_number'])
        if occupant is not None:
            occupant.seat_number = None
            occupant.save(update_fields=['seat_number'])
            occupant.seat_number = previous_seat_number
            occupant.save(update_fields=['seat_number'])
        seat.seat_number = seat_number
        seat.save(update_fields=['seat_number'])
    log_activity(
        operator, ActivityLog.Action.MOVE_SEAT, f'Moved {player.display_name} to seat {seat_number}',
        player=player, game_day=game_day,
    )
    return seat


def rejoin_at_seat(game_day, player, seat_number, operator=None):
    """
    Brings a departed player back to the table at a specific seat, in one
    atomic step — added 2026-09-22 so bringing someone back always goes
    through an explicit seat pick FIRST, rather than the old "Issue Chips
    silently revives them onto whatever seat_number they still carried from
    before they left" behavior (leave_table never clears seat_number, so
    that seat could since have been taken by someone else — a real, if
    quiet, correctness gap this closes). Once rejoined here, the player is
    active again and Issue Chips works on them exactly like anyone else —
    see _ensure_seated's block_departed, which now refuses to do this
    implicitly.
    """
    _require_open_game_day(game_day)
    seat = GameDayPlayer.objects.filter(game_day=game_day, player=player).first()
    if seat is None or seat.left_at is None:
        raise InvalidStateError(f"{player.display_name} hasn't left tonight's table.")
    max_players = selectors.max_active_players(game_day)
    if selectors.active_game_day_players_count(game_day) >= max_players:
        raise TableFullError(
            f'The table is full ({max_players} active players right now) — '
            f"{player.display_name} wasn't seated. Try again once someone leaves the table.",
            player=player,
        )
    _validate_seat_number(game_day, seat_number, exclude_player=player)
    with db_transaction.atomic():
        _require_no_other_poker_seat(game_day, player)
        seat.left_at = None
        seat.seat_number = seat_number
        seat.save(update_fields=['left_at', 'seat_number'])
    log_activity(
        operator, ActivityLog.Action.SEAT_PLAYER, f'Rejoined {player.display_name} at seat {seat_number}',
        player=player, game_day=game_day,
    )
    return seat


def leave_table(game_day, player, operator=None):
    """
    Marks a seated player as having left tonight's table — frees their
    active "slot" (see MAX_ACTIVE_PLAYERS_PER_GAME_DAY) without deleting
    their GameDayPlayer row or touching any transaction history. Idempotent:
    calling this again on an already-departed player just refreshes the
    timestamp. Re-seating them (seat_player / _ensure_seated) clears left_at.

    Not a physical count or financial action on its own — returning chips
    is its own separate CHIPS_IN entry (PIN-witnessed, same as any other
    physical count), recorded before this is called, same as it always was.

    Briefly (2026-09-21) became a 3-way disposition (LeaveDisposition:
    NO_RETURN/HOLD/CASH_OUT) as part of a two-step chip-custody model
    (TABLE_BUY_IN/TABLE_CASH_OUT) — reverted the same day: HOLD/CASH_OUT
    were never reachable from the frontend (it always called this with no
    body), and the custody model itself read as confusing/redundant in the
    ledger. See PLAN.md's dated revert entry.
    """
    _require_open_game_day(game_day)
    seat = GameDayPlayer.objects.filter(game_day=game_day, player=player).first()
    if seat is None:
        raise InvalidStateError(f"{player.display_name} isn't seated for tonight's game-day.")
    seat.left_at = timezone.now()
    seat.save(update_fields=['left_at'])
    log_activity(
        operator, ActivityLog.Action.LEAVE_TABLE, f'{player.display_name} left the table',
        player=player, game_day=game_day,
    )
    return seat


@db_transaction.atomic
def assign_cashier_to_game_day(user, game_day):
    """A Cashier picks the game they are working (one at a time; picking again replaces the last)."""
    if game_day.status != GameDay.Status.OPEN:
        raise InvalidStateError(f'Game-Day #{game_day.number} is closed.')
    previous = CashierAssignment.objects.filter(user=user).select_related('game_day__table', 'game_day__game').first()
    if previous is not None and previous.game_day_id == game_day.pk:
        return game_day
    if ClubSettings.load().one_cashier_per_game:
        # Lock the game row so two Cashiers picking at once can't both get it.
        game_day = GameDay.objects.select_for_update().get(pk=game_day.pk)
        others = [a for a in selectors.live_cashier_assignments(game_day) if a.user_id != user.pk]
        if others:
            name = others[0].user.get_full_name() or others[0].user.username
            raise InvalidStateError(
                f'{name} is working {game_day_label(game_day)}. Ask them to log out, '
                'or ask the Owner to move them.'
            )
        # A session that was simply abandoned no longer holds the game.
        for stale in game_day.assigned_cashiers.exclude(user=user):
            release_cashier_game(stale.user)
    CashierAssignment.objects.update_or_create(user=user, defaults={'game_day': game_day})
    # Who worked which game, and when (2026-12-13) — the trail for tracing a shortfall to a person and a time.
    details = {'game_day': game_day.pk}
    if previous is not None:
        details['switched_from'] = previous.game_day_id
    summary = f'Started working {game_day_label(game_day)}'
    if previous is not None:
        summary += f' (switched from {game_day_label(previous.game_day)})'
    log_activity(user, ActivityLog.Action.GAME_STARTED, summary, game_day=game_day, details=details)
    return game_day


def release_cashier_game(user, released_by=None):
    """Login/logout drops a Cashier's pick; the activity log keeps who left which game, and when.
    `released_by` is the Owner / Floor Manager who freed it (2026-12-13), recorded in the log."""
    assignment = CashierAssignment.objects.filter(user=user).select_related('game_day__table', 'game_day__game').first()
    if assignment is None:
        return
    game_day = assignment.game_day
    assignment.delete()
    details = {'game_day': game_day.pk}
    summary = f'Stopped working {game_day_label(game_day)}'
    if released_by is not None:
        details['released_by'] = released_by.pk
        summary += f' (released by {released_by.get_full_name() or released_by.username})'
    log_activity(released_by or user, ActivityLog.Action.GAME_LEFT, summary, game_day=game_day, details=details)


def release_cashier_from_game_day(game_day, cashier_id, operator):
    """The Owner or a Floor Manager frees a game a Cashier is holding (a dead tablet, a forgotten login)."""
    if operator.role not in (StaffUser.Role.OWNER, StaffUser.Role.FLOOR_MANAGER):
        raise AuthorizationError('Only the Owner or a Floor Manager can release a Cashier.')
    held = CashierAssignment.objects.filter(game_day=game_day, user_id=cashier_id).select_related('user').first()
    if held is None:
        raise InvalidStateError('That Cashier is not working this game.')
    release_cashier_game(held.user, released_by=operator)


def _chip_set(game_day):
    return game_day.game.chip_set if game_day.game_id else 'standard'


def move_between_tables(source, destination, player, amount, operator, notes=''):
    """
    Moves a player's chips from one open game to another (2026-12-12) — one
    action, written as a linked TABLE_MOVE_OUT (at `source`) / TABLE_MOVE_IN
    (at `destination`) pair. Closes the player's seat at the source and seats
    them at the destination; the destination's Cashier then accepts or sends
    the arrival back. Allowed only between games that use the same chips.
    """
    if not feature_enabled('multi_table'):
        raise AuthorizationError('Moving chips between games is not in your club\'s plan.')
    _require_open_game_day(source)
    _require_open_game_day(destination)
    if source.pk == destination.pk:
        raise InvalidStateError('Pick a different game to move to.')
    if source.status != GameDay.Status.OPEN or destination.status != GameDay.Status.OPEN:
        raise InvalidStateError('Both games must be open.')
    _require_cashier_on_game_day(operator, source)
    if _chip_set(source) != _chip_set(destination):
        raise InvalidStateError(
            "These two games don't use the same chips — cash out at one and buy in at the other instead."
        )
    if amount is None or amount <= 0:
        raise InvalidStateError('The amount must be greater than zero.')
    seat = GameDayPlayer.objects.filter(game_day=source, player=player, left_at__isnull=True).first()
    if seat is None:
        raise InvalidStateError(f"{player.display_name} isn't seated at {game_day_label(source)}.")
    held = selectors.player_chips_held(player, source)
    if amount > held:
        raise InvalidStateError(
            f"{player.display_name} only has ₦{held:,} in chips at {game_day_label(source)} — recount before moving."
        )
    with db_transaction.atomic():
        seat.left_at = timezone.now()
        seat.save(update_fields=['left_at'])
        dest_seat = GameDayPlayer.objects.filter(game_day=destination, player=player).first()
        if dest_seat is None:
            _ensure_seated(destination, player, operator)
        else:
            if dest_seat.left_at is not None:
                cap = selectors.max_active_players(destination)
                if selectors.active_game_day_players_count(destination) >= cap:
                    raise TableFullError(
                        f'{game_day_label(destination)} is full ({cap} active players).', player=player,
                    )
                _require_no_other_poker_seat(destination, player)
                dest_seat.left_at = None
                dest_seat.seat_number = None
                dest_seat.save(update_fields=['left_at', 'seat_number'])
        out_txn = Transaction.objects.create(
            game_day=source, player=player, type=Transaction.Type.TABLE_MOVE_OUT, amount=amount,
            channel=Transaction.Channel.CHIPS, recorded_by=operator,
            notes=notes or f'Moved to {game_day_label(destination)}',
        )
        in_txn = Transaction.objects.create(
            game_day=destination, player=player, type=Transaction.Type.TABLE_MOVE_IN, amount=amount,
            channel=Transaction.Channel.CHIPS, recorded_by=operator,
            notes=notes or f'Moved from {game_day_label(source)}',
        )
        out_txn.linked_transaction = in_txn
        out_txn.save(update_fields=['linked_transaction'])
        in_txn.linked_transaction = out_txn
        in_txn.save(update_fields=['linked_transaction'])
    log_activity(
        operator, ActivityLog.Action.SEAT_PLAYER,
        f'Moved {player.display_name} (₦{amount:,}) from {game_day_label(source)} to {game_day_label(destination)}',
        player=player, game_day=destination, details={'source_game_day': source.pk, 'amount': str(amount)},
    )
    return out_txn, in_txn


def _arrival(transaction_obj):
    if transaction_obj.type != Transaction.Type.TABLE_MOVE_IN or transaction_obj.is_voided:
        raise InvalidStateError('This is not a pending chip move.')
    if transaction_obj.arrival_confirmed_at is not None:
        raise InvalidStateError('This arrival was already accepted.')
    return transaction_obj


def accept_arrival(transaction_obj, operator):
    """The destination Cashier confirms the chips arrived."""
    _arrival(transaction_obj)
    _require_cashier_on_game_day(operator, transaction_obj.game_day)
    transaction_obj.arrival_confirmed_at = timezone.now()
    transaction_obj.save(update_fields=['arrival_confirmed_at'])
    return transaction_obj


def send_back_arrival(transaction_obj, operator, reason):
    """
    The destination Cashier refuses the arrival: both rows are voided and the
    player is put back at the source game.
    """
    _arrival(transaction_obj)
    if not (reason or '').strip():
        raise InvalidStateError('A reason is required to send a move back.')
    _require_cashier_on_game_day(operator, transaction_obj.game_day)
    out_txn = transaction_obj.linked_transaction
    player = transaction_obj.player
    with db_transaction.atomic():
        now = timezone.now()
        for row in (transaction_obj, out_txn):
            row.is_voided = True
            row.voided_by = operator
            row.voided_at = now
            row.void_reason = f'Sent back: {reason.strip()}'
            row.save(update_fields=['is_voided', 'voided_by', 'voided_at', 'void_reason'])
        GameDayPlayer.objects.filter(game_day=transaction_obj.game_day, player=player).update(left_at=now)
        back = GameDayPlayer.objects.filter(game_day=out_txn.game_day, player=player).first()
        if back is not None:
            back.left_at = None
            back.save(update_fields=['left_at'])
    log_activity(
        operator, ActivityLog.Action.VOID,
        f'Sent back {player.display_name}\'s move from {game_day_label(out_txn.game_day)}: {reason.strip()}',
        player=player, game_day=transaction_obj.game_day,
    )
    return transaction_obj


def confirm_transaction(transaction_obj, floor_manager_id, floor_manager_pin):
    """A Floor Manager co-signs a physical-count entry they independently witnessed."""
    fm = _resolve_floor_manager(floor_manager_id, floor_manager_pin)
    if fm is None:
        raise AuthorizationError('A valid Floor Manager PIN is required to confirm this entry.')
    transaction_obj.floor_manager = fm
    transaction_obj.confirmed_at = timezone.now()
    transaction_obj.save(update_fields=['floor_manager', 'confirmed_at'])
    return transaction_obj


def void_transaction(transaction_obj, actor, reason):
    """
    Cashier can void their own entry only while its game-day is still open.
    Once closed (or for a between-game-day entry that's otherwise settled),
    only the Owner can amend/void it.

    Everything connected to this row is voided together, atomically —
    voiding only one piece of a related group would leave the rest of it
    standing for an action that (from the ledger's point of view) never
    happened. Three relationships chain together, and voiding any one row
    now pulls in everything reachable through them, not just its immediate
    partner: `linked_transaction` (a Deals Transfer's OUT/IN legs, a
    stake-split CHIPS_OUT with its PROFIT_SPLIT_STAKE credit — see
    record_transaction's 2026-09-28 revision, or a PLAYER_BALANCE_IN/OUT
    pair — see record_transaction's 2026-09-25 revision), `source_buy_in`
    (a PLAYER_BALANCE_IN row pointing at the CHIPS_OUT it was applied to —
    a separate, non-unique FK, since that CHIPS_OUT's `linked_transaction`
    slot may already be taken by a PROFIT_SPLIT_STAKE credit), and its
    reverse, `balance_applications` (a CHIPS_OUT finding the
    PLAYER_BALANCE_IN applied to it). Without walking all three, voiding
    just one row of a group — say, only the "Player balance" credit —
    would leave its buy-in standing as if the player's own carried credit
    had never covered any of it, silently understating their real debt.
    Every row found this way is voided with the same actor/reason, no
    separate authorization check (voiding any row in a connected group is
    already gated the same way creating the group was).
    """
    game_day = transaction_obj.game_day
    is_open = game_day is None or game_day.status == GameDay.Status.OPEN

    if actor.role == StaffUser.Role.OWNER:
        pass  # Owner can always void
    elif is_open and actor.role == StaffUser.Role.CASHIER and transaction_obj.recorded_by_id == actor.id:
        pass  # Cashier voiding their own same-day entry
    else:
        raise AuthorizationError(
            'Only the recording Cashier (while the game-day is open) or the Owner can void this entry.'
        )

    def _void(txn, seen):
        if txn.pk in seen or txn.is_voided:
            return
        seen.add(txn.pk)
        txn.is_voided = True
        txn.voided_by = actor
        txn.voided_at = timezone.now()
        txn.void_reason = reason
        txn.save(update_fields=['is_voided', 'voided_by', 'voided_at', 'void_reason'])

        if txn.linked_transaction is not None:
            _void(txn.linked_transaction, seen)
        if txn.source_buy_in is not None:
            _void(txn.source_buy_in, seen)
        applied = txn.balance_applications.filter(is_voided=False).first()
        if applied is not None:
            _void(applied, seen)

    with db_transaction.atomic():
        _void(transaction_obj, set())
    log_activity(
        actor, ActivityLog.Action.VOID,
        f'Voided {transaction_obj.get_type_display()} (₦{transaction_obj.amount:,})' + (
            f' for {transaction_obj.player.display_name}' if transaction_obj.player_id else ''
        ),
        player=transaction_obj.player, game_day=transaction_obj.game_day, transaction=transaction_obj,
        details={'reason': reason},
    )
    return transaction_obj


# Physical-count types: a Floor Manager independently witnessed the same count, so
# these can't save without their PIN — see CONCEPT.md's Floor Manager section.
PHYSICAL_COUNT_TYPES = {
    Transaction.Type.CHIPS_OUT,
    Transaction.Type.CHIPS_IN,
    Transaction.Type.PAYMENT_CASH,
    Transaction.Type.RAKE,
    Transaction.Type.TIP,
}

# Which of PHYSICAL_COUNT_TYPES has an Owner-configurable "require
# approval" toggle (see ClubSettings) — PAYMENT_CASH isn't here, so it
# keeps requiring the Floor Manager PIN unconditionally. Added 2026-09-23;
# CHIPS_OUT added the same day. Doesn't touch seat_player's own automatic
# default buy-in (_skip_pin_check=True) — that bypass runs before this
# lookup is ever consulted (see the `if not _skip_pin_check` guard below),
# same as before this toggle existed.
_APPROVAL_SETTING_BY_TYPE = {
    Transaction.Type.CHIPS_OUT: 'require_approval_issue_chips',
    Transaction.Type.CHIPS_IN: 'require_approval_return_chips',
    Transaction.Type.TIP: 'require_approval_add_tip',
    Transaction.Type.RAKE: 'require_approval_add_rake',
}

DEFAULT_CHANNEL_BY_TYPE = {
    Transaction.Type.CHIPS_OUT: Transaction.Channel.CASHIER,
    Transaction.Type.CHIPS_IN: Transaction.Channel.CHIPS,
    Transaction.Type.PAYMENT_CASH: Transaction.Channel.CASH,
    Transaction.Type.PAYMENT_TRANSFER: Transaction.Channel.TRANSFER_DVA,
    Transaction.Type.PAYMENT_POS: Transaction.Channel.POS,
    Transaction.Type.PAYMENT_DEAL: Transaction.Channel.DEAL,
    Transaction.Type.WRITE_OFF: Transaction.Channel.WRITE_OFF,
    Transaction.Type.PAYOUT: Transaction.Channel.CASHIER,
    Transaction.Type.RAKE: Transaction.Channel.CASHIER,
    Transaction.Type.TIP: Transaction.Channel.CASHIER,
    Transaction.Type.DEAL_TRANSFER_OUT: Transaction.Channel.DEAL,
    Transaction.Type.DEAL_TRANSFER_IN: Transaction.Channel.DEAL,
}


def _apply_profit_split_stake(player, amount, game_day):
    """
    Returns (player_portion, house_portion, arrangement_or_None) for a
    CHIPS_OUT of `amount` — see ProfitSplitArrangement's docstring and
    record_transaction's CHIPS_OUT branch. No active arrangement, a zero
    stake %, or an already-exhausted arrangement (total value / end date /
    number of games reached) all fall through to "house covers nothing,"
    so this is a no-op for every player without one, by construction.

    `game_day` (added 2026-10-02 for the PER_GAME cadence) is passed
    straight through to profit_split_status — it's the game-day THIS buy-in
    belongs to, which for PER_GAME determines both which cap period applies
    and whether it counts as a new "game played" toward max_resets.

    player_portion is used two ways by the caller: (1) as the amount of the
    real PROFIT_SPLIT_STAKE credit that brings the player's balance back
    down from the full CHIPS_OUT to what they actually owe (house_portion,
    strictly — player_portion itself is never written anywhere; it exists
    here only for the chips_limit check, which still enforces against it
    directly). The CHIPS_OUT row itself is always recorded at the full
    `amount`, physical-chip-count-accurate, regardless of any stake — see
    record_transaction's 2026-09-28 revision.
    """
    arrangement = (
        ProfitSplitArrangement.objects.filter(player=player, is_active=True).order_by('-created_at').first()
    )
    if arrangement is None or arrangement.house_stake_pct <= 0:
        return amount, Decimal('0'), arrangement
    status = selectors.profit_split_status(arrangement, game_day=game_day)
    if status['is_exhausted']:
        return amount, Decimal('0'), arrangement
    uncapped_house_share = amount * arrangement.house_stake_pct / Decimal('100')
    house_portion = min(uncapped_house_share, status['available_stake_this_period'], amount)
    house_portion = house_portion.quantize(Decimal('1'))  # whole Naira only — no kobo
    return amount - house_portion, house_portion, arrangement


def _compute_profit_split_return(player, game_day, amount):
    """
    Returns (house_portion, arrangement_or_None) — the house's cut taken at
    cash-out ("SPA In" on the Cashier ledger) for a CHIPS_IN of `amount`,
    per the arrangement's payout_basis/payout_split_method/
    custom_ratio_pct/fixed_amount/fixed_offset. No active arrangement, or
    one whose payout math comes out to zero, falls through to "house takes
    nothing," so this is a no-op for every player without a live payout
    cut, by construction — mirrors _apply_profit_split_stake's own shape.

    Terms confirmed with the user via a worked example, 2026-10-02 (see
    PLAN.md's dated entry): buy-in ₦500,000; deal stake 40%, capped at
    ₦100,000/game (so the house actually covers ₦100,000 tonight — 20% of
    the buy-in); ₦800,000 returned.
      - `payout_basis=AFTER_BUYIN`: the cut applies to PROFIT only —
        max(returned − bought-in, 0) for the night, here ₦300,000.
        `BEFORE_BUYIN`: it applies to the whole amount returned, ₦800,000.
      - `STAKE_RATIO`: the house takes the arrangement's WRITTEN
        `house_stake_pct` of that amount (40% of ₦300,000 = ₦120,000) — NOT
        the smaller share actually covered after the cap (20%).
        `CUSTOM_RATIO`: `custom_ratio_pct` of that amount. `FIXED`:
        `fixed_amount`, but only once that amount exceeds `fixed_offset` —
        a threshold, not a subtraction; a blank offset means 0.
      - Capped at the amount it's taken from, rounded to whole Naira
        (never kobo, matching every other amount in this schema).

    Computed over THIS game_day's own totals, not lifetime — the split
    applies per game, matching the stake side's own PER_GAME cadence —
    recomputed fresh on every cash-out rather than stored (this schema's
    usual "computed, not stored" philosophy). Handles PARTIAL cash-outs:
    the target cut is computed against the night's running total chips
    returned so far INCLUDING this one, then whatever's already been taken
    as PROFIT_SPLIT_RETURN tonight is subtracted off — two partial returns
    end up taking the same total the house would take from one full return.
    """
    if game_day is None:
        return Decimal('0'), None
    arrangement = (
        ProfitSplitArrangement.objects.filter(player=player, is_active=True).order_by('-created_at').first()
    )
    if arrangement is None:
        return Decimal('0'), None

    progress = selectors.profit_split_return_progress(arrangement, player, game_day)
    buy_ins_tonight = progress['buy_ins_tonight']
    returned_total = progress['returned_before_this'] + amount

    if arrangement.payout_basis == ProfitSplitArrangement.PayoutBasis.AFTER_BUYIN:
        split_base = max(returned_total - buy_ins_tonight, Decimal('0'))
    else:
        split_base = returned_total

    method = arrangement.payout_split_method
    if method == ProfitSplitArrangement.PayoutSplitMethod.STAKE_RATIO:
        target_house_share = split_base * arrangement.house_stake_pct / Decimal('100')
    elif method == ProfitSplitArrangement.PayoutSplitMethod.CUSTOM_RATIO:
        target_house_share = split_base * (arrangement.custom_ratio_pct or Decimal('0')) / Decimal('100')
    else:  # FIXED
        offset = arrangement.fixed_offset or Decimal('0')
        target_house_share = (arrangement.fixed_amount or Decimal('0')) if split_base > offset else Decimal('0')
    target_house_share = min(target_house_share, split_base).quantize(Decimal('1'))

    house_portion = max(target_house_share - progress['already_taken_tonight'], Decimal('0'))
    house_portion = min(house_portion, amount)  # never more than this specific cash-out
    return house_portion, arrangement


def _require_feature_for_type(type):
    """Platform plan check (2026-12-12): Deals and Tips can be switched off per club."""
    from tenants.features import feature_enabled

    needs = {
        Transaction.Type.PAYMENT_DEAL: 'deals', Transaction.Type.WRITE_OFF: 'deals', Transaction.Type.TIP: 'tips',
    }.get(type)
    if needs and not feature_enabled(needs):
        raise AuthorizationError("This isn't included in your club's plan.")


def _validate_received_into(type, received_into):
    """
    Transfer/POS payments must say which club bank account they landed in
    (added 2026-12-12) — but only once the Owner has set one up for that
    method, so a club that hasn't configured banks keeps working as before.
    """
    from tenants.features import feature_enabled

    flag = {Transaction.Type.PAYMENT_TRANSFER: 'for_transfer', Transaction.Type.PAYMENT_POS: 'for_pos'}.get(type)
    if flag is not None and not feature_enabled('club_banks'):
        if received_into is not None:
            raise InvalidStateError("Receiving banks aren't included in your club's plan.")
        return
    if flag is None:
        if received_into is not None:
            raise InvalidStateError('A receiving bank only applies to Transfer and POS payments.')
        return
    if received_into is None:
        if ClubBankAccount.objects.filter(is_active=True, **{flag: True}).exists():
            label = 'transferred to' if flag == 'for_transfer' else 'that operated the POS'
            raise InvalidStateError(f'Select the bank the money was {label}.')
        return
    if not received_into.is_active or not getattr(received_into, flag):
        raise InvalidStateError('That bank account is not available for this payment method.')


def record_transaction(
    *, type, amount, recorded_by, game_day=None, player=None, notes='', currency='NGN',
    conversion_rate=None, channel=None, floor_manager_id=None, floor_manager_pin=None,
    tip_category=None, masseuse=None, received_into=None, _skip_pin_check=False,
):
    """
    The general entry point for recording a ledger-affecting event (chips, cash,
    POS, transfer, deal, write-off, rake, tip — everything except PAYOUT, which
    goes through initiate_payout/approve_payout instead).

    Physical-count types require a valid Floor Manager PIN inline — the entry
    cannot be created without one.

    `_skip_pin_check` (added 2026-09-21, private — never exposed through
    RecordTransactionSerializer or any view) is set ONLY by seat_player's
    automatic default buy-in: the one deliberate, explicitly-requested
    exception where a CHIPS_OUT needs no Floor Manager PIN at all, because
    it's a known, system-computed default amount, not a manual physical
    count. Every other CHIPS_OUT — including a manual rebuy through the
    normal endpoint — keeps requiring the PIN exactly as before.

    A CHIPS_OUT that would push the player's current-game-day debt past their
    chips_limit is rejected before the Floor Manager PIN step ever runs — see
    CONCEPT.md's "Chips limit."

    A Deal/write-off may target a CLOSED game-day, but only the one that just
    ended — see _require_open_game_day and DEAL_TYPES. When that happens,
    seating (_ensure_seated) is skipped entirely: that night's roster is
    already final, and a retroactive ledger entry shouldn't reopen its
    active-player cap or resurrect anyone into its seated list.

    A TIP requires `tip_category` (added 2026-09-17, values renamed
    2026-09-23): SERVICE_STAFF stays anonymous/aggregate exactly as every Tip
    did before this (no recipient, tips_total arithmetic unaffected — this is
    attribution layered on top, not a new ledger figure); MASSEUSE requires
    an active `masseuse` recipient. Neither field applies to any other type.

    A WRITE_OFF (added 2026-09-20, part of "Deals" — see CONCEPT.md's Deals
    section) always requires a `notes` reason — it's the one Transaction
    type presented to the Owner with an on-screen "this can't be reversed"
    warning, so the audit trail can't be left blank — and can't exceed the
    player's current outstanding (lifetime) balance: a Deal can only ever
    relieve debt, never push a player into or further into one. Capped
    against player_balance (lifetime), not player_game_day_balance, since a
    write-off is a general debt-relief tool, not scoped to one night's play.
    """
    _require_feature_for_type(type)
    _require_open_game_day(game_day, type)
    _require_cashier_on_game_day(recorded_by, game_day)
    _validate_received_into(type, received_into)
    if type == Transaction.Type.WRITE_OFF:
        if player is None:
            raise InvalidStateError('A write-off requires a player.')
        if not notes.strip():
            raise InvalidStateError('A reason is required for a write-off.')
        outstanding = max(-selectors.player_balance(player), Decimal('0'))
        if amount > outstanding:
            raise InvalidStateError(
                f"This exceeds {player.display_name}'s outstanding balance "
                f'(outstanding: ₦{outstanding:,}).'
            )
    if type == Transaction.Type.TIP:
        if tip_category not in Transaction.TipCategory.values:
            raise InvalidStateError('A Tip must specify a category: Service staff, Masseuse or Others.')
        if tip_category == Transaction.TipCategory.MASSEUSE:
            if masseuse is None or not masseuse.is_active or masseuse.role != StaffMember.Role.MASSEUSE:
                raise InvalidStateError('A Masseuse tip requires an active Masseuse recipient.')
        elif masseuse is not None:
            raise InvalidStateError('Only a Masseuse tip can have a Masseuse recipient.')
        if tip_category == Transaction.TipCategory.OTHER and not (notes or '').strip():
            raise InvalidStateError("A tip to 'Others' needs a note saying who received it.")
    elif tip_category is not None or masseuse is not None:
        raise InvalidStateError('tip_category/masseuse only apply to a Tip.')

    # "Deals" Profit Split stake (added 2026-09-20): if this player has an
    # active arrangement, part of this buy-in is house-covered rather than
    # owed by the player — see _apply_profit_split_stake. Computed BEFORE
    # the chips_limit check below, since chips_limit caps the player's own
    # debt, not the total chips handed to them at the table.
    #
    # This check itself needed NO changes for the 2026-09-28 revision below
    # (full-amount CHIPS_OUT + a real PROFIT_SPLIT_STAKE credit) — it was
    # already checking player_portion (the player's own real share) against
    # their own real chips_limit, which is exactly right regardless of how
    # the buy-in ends up recorded. It already naturally "reduces back to
    # the original chips_limit" once the deal's own cap is exhausted, since
    # _apply_profit_split_stake's house_portion then collapses to 0 and
    # player_portion rises to the full amount — no special-casing needed.
    # See selectors.chips_room_remaining for the Cashier-facing DISPLAY
    # number this same math is mirrored into, so the Cashier's own screen
    # stays internally consistent without ever being told a deal exists.
    player_portion, house_portion, arrangement = amount, Decimal('0'), None
    on_poker = game_day is None or game_day.is_poker  # credit limits and Deals apply to live poker only
    if type == Transaction.Type.CHIPS_OUT and player is not None and on_poker:
        player_portion, house_portion, arrangement = _apply_profit_split_stake(player, amount, game_day)

    # "Deals" Profit Split payout (added 2026-10-02): the house's cut of a
    # cash-out ("SPA In"), computed the same way the stake side is — see
    # _compute_profit_split_return for the full math. The CHIPS_IN amount
    # itself is never reduced (same "always the full physical amount"
    # principle as the stake side's CHIPS_OUT) — the cut is posted as its
    # own linked debit below instead.
    return_portion, return_arrangement = Decimal('0'), None
    if type == Transaction.Type.CHIPS_IN and player is not None and on_poker:
        return_portion, return_arrangement = _compute_profit_split_return(player, game_day, amount)

    if type == Transaction.Type.CHIPS_OUT and player is not None and not on_poker:
        # Outside live poker nothing can create debt: chips are bought only with
        # money the player already has (2026-12-12). Chips still held at a
        # poker table are not money, so a short balance means "pay first".
        available = selectors.player_available_money(player)
        if amount > available:
            raise InvalidStateError(
                f"Not enough balance for {player.display_name} (available ₦{available:,}) — record a payment first."
            )
    if type == Transaction.Type.CHIPS_OUT and player is not None and on_poker and player.chips_limit is not None:
        # cashier_visible_balance (not the raw game-day balance): a credit
        # carried over from a previous game-day (the house owes the
        # player) is drawn against before any of tonight's own chips count
        # as new debt against chips_limit — see that selector's docstring
        # and CONCEPT.md's "Cashier player-history visibility". A debt
        # carried over stays invisible here exactly as before.
        current_balance = selectors.cashier_visible_balance(player, game_day)
        debt_after = max(Decimal('0'), player_portion - current_balance)
        if debt_after > player.chips_limit:
            # Revised 2026-09-26: no longer names the credit limit or the
            # debt this issuance would create — a Profit-Split deal is now
            # deliberately hidden from the Cashier entirely (not just its
            # ratio/cap — the credit limit itself and any "used" figure
            # too), so the rejection names only the one figure the Cashier
            # is shown on screen: chips_room_remaining, the most that could
            # have been issued right now. See CONCEPT.md's "Chips limit".
            room = selectors.chips_room_remaining(player, game_day)
            raise InvalidStateError(
                f'This exceeds the maximum available for {player.display_name} right now (₦{room:,}).'
            )

    # How much of the player's own carried-forward credit (the house owes
    # them from before today — see player_prior_balance) is drawn down by
    # THIS buy-in, against their own share only (player_portion, after any
    # stake deal) — never against the house's own stake share. Recorded
    # below as its own ledger line ("Player balance"), see CONCEPT.md's
    # "Cashier player-history visibility" (widened 2026-09-25).
    applied_balance = Decimal('0')
    if type == Transaction.Type.CHIPS_OUT and player is not None and player_portion > 0:
        applied_balance = min(max(selectors.player_prior_balance(player, game_day), Decimal('0')), player_portion)

    # Per-issuance cap (added 2026-09-23, Owner/Floor-Manager-editable via
    # Table.max_chips_issuable — see the Settings screen): how much can be
    # issued to a player IN ONE GO. Corrected same day — this is NOT a
    # running/cumulative total (a player can buy in at the cap multiple
    # times over the night; there's no limit on total chips outstanding at
    # once) — just a ceiling on any single CHIPS_OUT amount. Distinct from
    # player.chips_limit above, which caps one player's own overall debt
    # tonight, not the size of any one issuance. null = no cap.
    if (
        type == Transaction.Type.CHIPS_OUT and game_day is not None
        and game_day.table_id and game_day.table.max_chips_issuable is not None
        and amount > game_day.table.max_chips_issuable
    ):
        raise InvalidStateError(
            f'This exceeds the most that can be issued in one go on this table '
            f"(₦{amount:,} requested, cap ₦{game_day.table.max_chips_issuable:,})."
        )

    # Chips returned can never exceed what could still physically be on the
    # table for the game-day, full stop — added 2026-09-22 after a request
    # to catch this on the spot (a miscount, or forgetting someone already
    # cashed out) rather than only at close. Deliberately game-day-wide, not
    # per-player: an excess return is still a discrepancy in the physical
    # chip count even if it nets out across different players' CHIPS_OUT/
    # CHIPS_IN rows. Blocks the entry outright — no override — until the
    # amount (or a missing CHIPS_OUT elsewhere) is corrected.
    #
    # Revised 2026-09-23: rake and tips are chips that legitimately never
    # come back as a CHIPS_IN (skimmed from play / handed to staff) — same
    # reasoning close-time's chips_variance already used (see
    # game_day_chip_discrepancy). Netting them out of the ceiling here
    # means this on-the-spot check now agrees with that close-time one,
    # instead of being looser than it (it would otherwise let a return
    # through that close would immediately flag as an excess).
    if type == Transaction.Type.CHIPS_IN and game_day is not None:
        totals = selectors.game_day_chips_totals(game_day)
        max_returnable = totals['chips_out_total'] - totals['rake_total'] - totals['tips_total']
        chips_in_after = totals['chips_in_total'] + amount
        if chips_in_after > max_returnable:
            over_by = chips_in_after - max_returnable
            raise InvalidStateError(
                f'This would put total chips returned tonight (₦{chips_in_after:,}) above what could still be '
                f'on the table (₦{max_returnable:,} — chips issued minus rake/tips already taken out) '
                f'by ₦{over_by:,} — recount before returning.'
            )

    # Same invariant, the other direction (added 2026-09-28): chips already
    # returned tonight can just as easily push RAKE/TIP over the line — if
    # chips_in was recorded first and rake/tip comes in after, the CHIPS_IN
    # check above never saw this rake/tip coming and couldn't have caught
    # it. Whichever entry is recorded second is the one that's actually
    # inconsistent with the physical count, so it's this one that gets
    # blocked, not a retroactive flag on the earlier CHIPS_IN.
    if type in (Transaction.Type.RAKE, Transaction.Type.TIP) and game_day is not None:
        totals = selectors.game_day_chips_totals(game_day)
        rake_after = totals['rake_total'] + (amount if type == Transaction.Type.RAKE else Decimal('0'))
        tips_after = totals['tips_total'] + (amount if type == Transaction.Type.TIP else Decimal('0'))
        max_returnable_after = totals['chips_out_total'] - rake_after - tips_after
        if totals['chips_in_total'] > max_returnable_after:
            over_by = totals['chips_in_total'] - max_returnable_after
            label = 'rake' if type == Transaction.Type.RAKE else 'tip'
            raise InvalidStateError(
                f'This {label} would leave less on the table (₦{max_returnable_after:,} — chips issued minus '
                f'rake/tips) than has already been returned tonight (₦{totals["chips_in_total"]:,}) '
                f'by ₦{over_by:,} — recount before adding this.'
            )
    fm = None
    # Off-day payment received (added 2026-12-12): an Owner recording cash that
    # arrived outside any game-day has no table, no cashier count and no
    # Floor Manager to witness it — the Owner IS the authority, so no PIN.
    # The view restricts game_day=None manual payments to the Owner.
    owner_off_day_payment = (
        game_day is None and type == Transaction.Type.PAYMENT_CASH
        and getattr(recorded_by, 'role', None) == StaffUser.Role.OWNER
    )
    if not _skip_pin_check and not owner_off_day_payment and type in PHYSICAL_COUNT_TYPES:
        # CHIPS_OUT/CHIPS_IN/TIP/RAKE's sign-off is Owner-configurable
        # (added 2026-09-23, ClubSettings.require_approval_*) —
        # PAYMENT_CASH has no entry here, so it keeps requiring the PIN
        # unconditionally, same as before this change.
        setting_name = _APPROVAL_SETTING_BY_TYPE.get(type)
        requires_pin = getattr(ClubSettings.load(), setting_name) if setting_name else True
        if requires_pin:
            fm = _resolve_floor_manager(floor_manager_id, floor_manager_pin)
            if fm is None:
                raise AuthorizationError('A Floor Manager PIN is required to record this entry.')

    # Minimum player time (added 2026-09-27, ClubSettings.observe_min_player_time)
    # — a player can LEAVE the table any time (leave_table has no time gate
    # at all) but chips can't be RETURNED for them until they've been
    # seated at least min_player_time_minutes, unless a Floor Manager PIN
    # overrides it. Independent of require_approval_return_chips above —
    # even when that toggle is off (no PIN normally needed to return
    # chips), a too-early return still forces one; if `fm` was already
    # resolved by the block above, that same PIN satisfies both, no second
    # prompt. GameDayPlayer.added_at is the anchor — a player who leaves and
    # rejoins doesn't get their clock reset (Track Away From Table, when
    # it's actually built, is the mechanism for adjusting this, not a
    # reset). Player-facing debt/time figures stay visible here (unlike the
    # Cashier's lifetime-balance blind spot) — this isn't about hiding
    # history, just gating an early cash-out.
    if type == Transaction.Type.CHIPS_IN and game_day is not None and player is not None:
        settings_obj = ClubSettings.load()
        if settings_obj.observe_min_player_time:
            seat = GameDayPlayer.objects.filter(game_day=game_day, player=player).first()
            if seat is not None:
                minimum = timedelta(minutes=settings_obj.min_player_time_minutes)
                elapsed = timezone.now() - seat.added_at
                if elapsed < minimum:
                    if fm is None:
                        fm = _resolve_floor_manager(floor_manager_id, floor_manager_pin)
                    if fm is None:
                        elapsed_minutes = int(elapsed.total_seconds() // 60)
                        raise MinimumPlayerTimeNotMetError(
                            f'{player.display_name} must be seated at least {settings_obj.min_player_time_minutes} '
                            f'minutes before chips can be returned (seated {elapsed_minutes} minute(s) so far) — '
                            f'a Floor Manager PIN is required to override this.'
                        )

    if game_day is not None and game_day.status == GameDay.Status.OPEN:
        _ensure_seated(game_day, player, recorded_by, block_departed=(type == Transaction.Type.CHIPS_OUT))

    with db_transaction.atomic():
        # Revised 2026-09-28: amount is always the FULL amount, matching the
        # chips actually physically handed to the player — was
        # player_portion, which under-recorded chips_out_total by the
        # house's share and broke physical chip-count integrity (the whole
        # point of this schema is that the four ledgers, derived from one
        # verified stream, can never disagree — see CONCEPT.md). The
        # PROFIT_SPLIT_STAKE row below is now a real credit (see
        # selectors.CREDIT_TYPES) that brings the player's balance back
        # down to their true player_portion, instead of baking the discount
        # directly into this row. Same principle on the CHIPS_IN side,
        # added 2026-10-02: a CHIPS_IN row always records the full amount
        # physically returned, and PROFIT_SPLIT_RETURN (a real debit — see
        # selectors.DEBIT_TYPES) is the house's cut of it, posted as its
        # own linked row below rather than shrinking this one.
        txn = Transaction.objects.create(
            game_day=game_day, player=player, type=type, amount=amount,
            currency=currency, conversion_rate=conversion_rate,
            channel=channel or DEFAULT_CHANNEL_BY_TYPE[type], notes=notes,
            recorded_by=recorded_by, floor_manager=fm,
            confirmed_at=timezone.now() if fm else None,
            tip_category=tip_category, masseuse=masseuse, received_into=received_into,
            profit_split_arrangement=(
                arrangement if house_portion > 0 else (return_arrangement if return_portion > 0 else None)
            ),
        )
        if house_portion > 0:
            stake_txn = Transaction.objects.create(
                game_day=game_day, player=player, type=Transaction.Type.PROFIT_SPLIT_STAKE,
                amount=house_portion, channel=Transaction.Channel.DEAL,
                notes=f'House stake ({arrangement.house_stake_pct}%) toward this buy-in',
                recorded_by=recorded_by, profit_split_arrangement=arrangement,
                linked_transaction=txn,
            )
            # Bidirectional, same pattern as record_deal_transfer's OUT/IN
            # pair — see void_transaction, which voids whichever leg's
            # linked_transaction it finds along with it. Without this, a
            # voided CHIPS_OUT would leave its stake credit standing,
            # wrongly crediting the player for a buy-in that never happened.
            txn.linked_transaction = stake_txn
            txn.save(update_fields=['linked_transaction'])
        if return_portion > 0:
            # "SPA In" (added 2026-10-02) — the payout-side counterpart to
            # the stake side's "SPA Out" above: the house's cut of this
            # cash-out, posted as its own linked debit rather than reducing
            # the CHIPS_IN amount itself (same "always the full physical
            # amount" principle). Bidirectional linked_transaction, same
            # pattern as the stake pairing — this CHIPS_IN's own
            # linked_transaction slot is never taken by anything else, so
            # no conflict with that pattern's source_buy_in fallback.
            return_txn = Transaction.objects.create(
                game_day=game_day, player=player, type=Transaction.Type.PROFIT_SPLIT_RETURN,
                amount=return_portion, channel=Transaction.Channel.DEAL,
                notes=f'House cut of this cash-out ({return_arrangement.get_payout_split_method_display()})',
                recorded_by=recorded_by, profit_split_arrangement=return_arrangement,
                linked_transaction=txn,
            )
            txn.linked_transaction = return_txn
            txn.save(update_fields=['linked_transaction'])
        if applied_balance > 0:
            # "Player balance" (added 2026-09-25): one line per action — the
            # CHIPS_OUT row above stays "chips issued" only, and this pair
            # is the separate, explicit record of the player's own carried
            # credit being drawn down to cover (part of) it, rather than
            # that happening silently via cashier_visible_balance alone.
            # PLAYER_BALANCE_OUT is dateless (game_day=None, an Outstanding-
            # ledger entry — same convention as record_deal_transfer)
            # because it's debiting the pre-existing credit itself, not
            # tonight's activity; PLAYER_BALANCE_IN is dated tonight because
            # it's what actually offsets tonight's CHIPS_OUT on the
            # Cashier's own ledger. linked_transaction pairs the two (same
            # pattern as record_deal_transfer's OUT/IN); source_buy_in on
            # the IN leg points back at this CHIPS_OUT specifically, since
            # linked_transaction on this CHIPS_OUT may already be taken by
            # a PROFIT_SPLIT_STAKE credit above — see void_transaction,
            # which follows both to void everything together.
            balance_out_txn = Transaction.objects.create(
                player=player, type=Transaction.Type.PLAYER_BALANCE_OUT, amount=applied_balance,
                channel=Transaction.Channel.DEAL, notes='Carried-forward balance applied to a buy-in',
                recorded_by=recorded_by,
            )
            balance_in_txn = Transaction.objects.create(
                game_day=game_day, player=player, type=Transaction.Type.PLAYER_BALANCE_IN, amount=applied_balance,
                channel=Transaction.Channel.DEAL, notes='Existing balance applied to this buy-in',
                recorded_by=recorded_by, source_buy_in=txn, linked_transaction=balance_out_txn,
            )
            balance_out_txn.linked_transaction = balance_in_txn
            balance_out_txn.save(update_fields=['linked_transaction'])
    if type in ACTIVITY_LOG_ACTION_BY_TRANSACTION_TYPE:
        action = ACTIVITY_LOG_ACTION_BY_TRANSACTION_TYPE[type]
        who = f' for {player.display_name}' if player is not None else ''
        log_activity(
            recorded_by, action, f'{txn.get_type_display()}: ₦{amount:,}{who}',
            player=player, game_day=game_day, transaction=txn,
        )
    return txn


def record_deal_transfer(source_player, destination_player, amount, reason, operator):
    """
    "Deals" Transfer (added 2026-09-20) — settles one player's debt (or tops
    up their credit) using another player's excess, as a linked pair of
    Transaction rows: DEAL_TRANSFER_OUT (debit, source) and DEAL_TRANSFER_IN
    (credit, destination), both game_day=None (an Outstanding-ledger entry,
    not tied to one night — the source's excess and the destination's debt
    are both lifetime figures). Owner-only, checked here explicitly (not
    just at the view layer) since this is a standalone single-purpose
    action with no other legitimate caller — same pattern as
    approve_payout/reject_payout.

    Can only ever relieve debt, never create or worsen it: the source must
    currently have a positive lifetime balance, and the amount can't exceed
    it — mirrors initiate_payout's `available = max(balance, 0)` capping
    pattern, but against lifetime player_balance rather than one game-day.
    """
    if operator.role != StaffUser.Role.OWNER:
        raise AuthorizationError('Only the Owner can record a Deals transfer.')
    if source_player.pk == destination_player.pk:
        raise InvalidStateError('Cannot transfer a player\'s balance to themselves.')
    if amount <= 0:
        raise InvalidStateError('Transfer amount must be greater than zero.')
    if not reason.strip():
        raise InvalidStateError('A reason is required for a transfer.')

    available = max(selectors.player_balance(source_player), Decimal('0'))
    if amount > available:
        raise InvalidStateError(
            f"This exceeds {source_player.display_name}'s available balance "
            f'(available: ₦{available:,}).'
        )

    with db_transaction.atomic():
        out_txn = Transaction.objects.create(
            player=source_player, type=Transaction.Type.DEAL_TRANSFER_OUT, amount=amount,
            channel=Transaction.Channel.DEAL, notes=reason, recorded_by=operator,
        )
        in_txn = Transaction.objects.create(
            player=destination_player, type=Transaction.Type.DEAL_TRANSFER_IN, amount=amount,
            channel=Transaction.Channel.DEAL, notes=reason, recorded_by=operator,
        )
        out_txn.linked_transaction = in_txn
        out_txn.save(update_fields=['linked_transaction'])
        in_txn.linked_transaction = out_txn
        in_txn.save(update_fields=['linked_transaction'])
    log_activity(
        operator, ActivityLog.Action.DEAL_TRANSFER,
        f'Transferred ₦{amount:,} from {source_player.display_name} to {destination_player.display_name}',
        player=destination_player, details={'source_player_id': source_player.pk, 'reason': reason},
    )
    return out_txn, in_txn


def _validate_profit_split_arrangement(
    house_stake_pct, cap_amount, reset_cadence, ends_at, max_resets, max_cumulative_value,
    payout_split_method, custom_ratio_pct, fixed_amount,
):
    if not (Decimal('0') <= house_stake_pct <= Decimal('100')):
        raise InvalidStateError('House stake % must be between 0 and 100.')
    if cap_amount < 0:
        raise InvalidStateError('Cap amount cannot be negative.')
    if reset_cadence == ProfitSplitArrangement.ResetCadence.ONE_OFF:
        if ends_at or max_resets or max_cumulative_value:
            raise InvalidStateError(
                'End date / number of games / max value only apply to a Per game or Indefinite reset.'
            )
    if reset_cadence == ProfitSplitArrangement.ResetCadence.INDEFINITE:
        if max_cumulative_value is None:
            raise InvalidStateError('An Indefinite deal requires a max total value covered.')
        if max_cumulative_value <= 0:
            raise InvalidStateError('Max total value covered must be greater than zero.')
        if ends_at or max_resets:
            raise InvalidStateError('An Indefinite deal has no end date or number of games — only a max total value.')
    if max_resets is not None and max_resets <= 0:
        raise InvalidStateError('Number of games must be a positive number.')
    if max_cumulative_value is not None and max_cumulative_value < 0:
        raise InvalidStateError('Max value cannot be negative.')
    if payout_split_method == ProfitSplitArrangement.PayoutSplitMethod.STAKE_RATIO and house_stake_pct <= 0:
        raise InvalidStateError('Ratio-according-to-stake requires a stake percentage greater than zero.')
    if payout_split_method == ProfitSplitArrangement.PayoutSplitMethod.CUSTOM_RATIO:
        if custom_ratio_pct is None or not (Decimal('0') <= custom_ratio_pct <= Decimal('100')):
            raise InvalidStateError('A custom house percentage (0-100) is required for this payout split method.')
    if payout_split_method == ProfitSplitArrangement.PayoutSplitMethod.FIXED:
        if fixed_amount is None or fixed_amount < 0:
            raise InvalidStateError('A fixed amount is required for this payout split method.')


def create_profit_split_arrangement(
    player, operator, house_stake_pct, cap_amount, reset_cadence=ProfitSplitArrangement.ResetCadence.ONE_OFF,
    ends_at=None, max_resets=None, max_cumulative_value=None,
    payout_basis=ProfitSplitArrangement.PayoutBasis.AFTER_BUYIN,
    payout_split_method=ProfitSplitArrangement.PayoutSplitMethod.STAKE_RATIO,
    custom_ratio_pct=None, fixed_amount=None, fixed_offset=None,
):
    """
    "Deals" Profit Split (added 2026-09-20) — Owner-only, checked here
    explicitly (not just at the view layer), same pattern as
    record_deal_transfer/approve_payout: a standalone single-purpose action
    with no other legitimate caller. A player with an active arrangement
    can't be given another: the Owner must end the current one first
    (revised 2026-12-03 — it used to deactivate the previous one
    automatically). See ProfitSplitArrangement's docstring on why only one
    is meant to apply at a time. Both the stake side (record_transaction's CHIPS_OUT
    branch) and the payout side (that same function's CHIPS_IN branch, via
    _compute_profit_split_return) are enforced automatically.
    """
    if operator.role != StaffUser.Role.OWNER:
        raise AuthorizationError('Only the Owner can set up a Profit Split arrangement.')
    _validate_profit_split_arrangement(
        house_stake_pct, cap_amount, reset_cadence, ends_at, max_resets, max_cumulative_value,
        payout_split_method, custom_ratio_pct, fixed_amount,
    )
    with db_transaction.atomic():
        # Lock the player's row so two simultaneous requests can't both pass this check.
        Player.objects.select_for_update().get(pk=player.pk)
        if ProfitSplitArrangement.objects.filter(player=player, is_active=True).exists():
            raise InvalidStateError(
                f"{player.display_name} already has an active deal — end it before setting up a new one."
            )
        arrangement = ProfitSplitArrangement.objects.create(
            player=player, house_stake_pct=house_stake_pct, cap_amount=cap_amount,
            reset_cadence=reset_cadence, ends_at=ends_at, max_resets=max_resets,
            max_cumulative_value=max_cumulative_value, payout_basis=payout_basis,
            payout_split_method=payout_split_method, custom_ratio_pct=custom_ratio_pct,
            fixed_amount=fixed_amount, fixed_offset=fixed_offset, created_by=operator,
        )
    log_activity(
        operator, ActivityLog.Action.DEAL_CREATED,
        f'Set up a {house_stake_pct}% stake deal for {player.display_name}', player=player,
    )
    return arrangement


def deactivate_profit_split_arrangement(arrangement, operator):
    """Owner-only, ends an arrangement early — the per-period cap simply stops applying to future buy-ins."""
    if operator.role != StaffUser.Role.OWNER:
        raise AuthorizationError('Only the Owner can end a Profit Split arrangement.')
    arrangement.is_active = False
    arrangement.deactivated_at = timezone.now()
    arrangement.save(update_fields=['is_active', 'deactivated_at'])
    log_activity(
        operator, ActivityLog.Action.DEAL_ENDED, f'Ended the deal for {arrangement.player.display_name}',
        player=arrangement.player,
    )
    return arrangement


def initiate_payout(player, amount, operator, game_day=None):
    """
    Cashier initiates a cash-out transfer; it lands PENDING_APPROVAL unless
    it clears the auto-approval threshold (see the bottom of this function).

    Revised 2026-09-13: a payout is now always scoped to a game-day — it
    defaults to whichever one is currently open when the caller doesn't pass
    one — and is hard-capped at what the player has actually won *this*
    game-day (their positive player_game_day_balance), mirroring how
    chips_limit hard-blocks CHIPS_OUT rather than relying on Owner approval
    as the only guard. A pending payout already reduces this figure for any
    payout requested after it (balance selectors don't filter by status), so
    two payouts can't double-spend the same winnings.

    Revised 2026-09-17, two more upfront gates: a player can't cash out while
    still seated (leaving doesn't itself trigger a payout — the two stay
    independent — but a payout now requires it); and a payout can't even be
    requested without a default bank account on file, not just discovered
    later as TRANSFER_FAILED at approval time (that approval-time check in
    payments.services.initiate_payout_transfer stays too, as defense in
    depth — e.g. the account being removed between request and approval).

    Revised 2026-09-23: a payout at or below
    ClubSettings.payout_auto_approve_threshold (Owner-editable, default
    ₦500,000) skips PENDING_APPROVAL entirely and runs the same funds-check
    + real transfer approve_payout does — see _execute_payout_transfer,
    shared by both. `approved_by=None` on the resulting transaction is the
    marker for "auto-approved, nobody manually signed off" (vs a real
    Owner's id for a manual approval).

    Revised 2026-09-27 — automatic netting against a prior outstanding
    balance. The Cashier's own request is still validated against ONLY
    today's game-day winnings (`available` below) — they never see, and
    never get shown, a player's lifetime figure (CONCEPT.md's "Cashier
    player-history visibility"). But a player who ALSO owes the house from
    an earlier game-day (a debt the Cashier has no way to know about) could
    otherwise have their full requested amount transferred out in cash while
    that older debt just sits there uncollected — the ledger nets it
    mathematically (player_balance is one cumulative sum), but the real bank
    transfer wouldn't. So the amount that actually leaves the bank — what
    gets created here, what the auto-approval threshold is measured
    against — is capped a second time, at the player's LIFETIME balance
    (selectors.player_balance, which already reflects tonight's win netted
    against every prior game-day). If that's less than what was requested,
    the difference already went to closing out the old debt the instant
    tonight's win was recorded — nothing further needs to happen for that
    half; only the remainder becomes this Transaction, with the original
    ask preserved on requested_amount and spelled out in notes so it's
    visible on the ledger rather than silently substituted. If the netted
    amount is zero (this game-day's win doesn't even cover the old debt),
    a ₦0 payout is still recorded (revised 2026-09-27 — see the net_amount
    <= 0 branch below), settled immediately since there's nothing to
    actually transfer; the Cashier still isn't told the debt figure itself.

    Revised 2026-09-27 — ClubSettings.cashier_can_initiate_payout (Owner-
    only, default True): off rejects a Cashier's call to this outright,
    before any of the checks below run. Mirrored in the frontend (the
    Payout button hides/disables on ActiveGameDayView.vue), but enforced
    here too since this is reachable directly via the API regardless of
    what the UI shows. Doesn't affect initiate_direct_payout (the Owner's
    own, separate Players-page flow) at all.
    """
    if operator.role == StaffUser.Role.CASHIER and not ClubSettings.load().cashier_can_initiate_payout:
        raise AuthorizationError('A Cashier is not currently permitted to initiate a payout — ask the Owner.')

    game_day = game_day or selectors.active_game_day_for(operator)
    if game_day is None:
        raise InvalidStateError('A game-day must be open to initiate a payout.')
    _require_open_game_day(game_day)
    _require_cashier_on_game_day(operator, game_day)

    seat = GameDayPlayer.objects.filter(game_day=game_day, player=player).first()
    if seat is None or seat.left_at is None:
        raise InvalidStateError(
            f'{player.display_name} must leave the table before a payout can be requested.'
        )
    if not player.bank_accounts.filter(is_default=True).exists():
        raise InvalidStateError(
            f'{player.display_name} has no bank account on file — add one before requesting a payout.'
        )

    # The cap looks at the whole club night: winnings at another table count.
    available = max(selectors.player_night_balance(player, game_day), Decimal('0'))
    if amount > available:
        raise InvalidStateError(
            f"This exceeds what {player.display_name} has won this game-day "
            f'(available: ₦{available:,}).'
        )

    # Second, independent cap — see the netting note above. Computed AFTER
    # the game-day-scoped check above (never instead of it): that check is
    # what the Cashier's own request is validated and error-messaged
    # against; this one only ever silently reduces what actually pays out.
    # Guarded on `amount > 0` — a genuinely ₦0 request (a couple of existing
    # tests use one just to get a Transaction to act on) nets to 0 too, but
    # that's not "the old debt ate this payout," there was never anything
    # requested in the first place; only an actually-positive ask that nets
    # down to nothing is the special case this guard exists for.
    net_amount = min(amount, max(selectors.player_balance(player), Decimal('0')))

    _ensure_seated(game_day, player, operator)  # a payout never brings back a departed player

    # Revised 2026-09-27 — a prior debt LARGER than the request (net_amount
    # would be 0) used to raise here with NOTHING recorded at all: no
    # Transaction, no ledger line, nothing for the "Payout BBF" line (see
    # LedgerTable.vue) to attach to. Now it's still recorded — a ₦0 payout,
    # settled immediately (there is nothing to actually transfer, so this
    # never reaches a real Paystack call), with requested_amount preserved
    # exactly as normal. cleared (= amount - net_amount, used by the BBF
    # line's own display) is CAPPED at the requested amount here by the
    # exact same arithmetic as every other case — net_amount=0 makes
    # cleared == amount — never the full prior debt if that debt happens to
    # be larger than what was actually requested; only up to what was asked
    # for is ever shown as "brought forward," per explicit follow-up.
    if amount > 0 and net_amount <= 0:
        notes = (
            f'Cashier requested ₦{amount:,}. All of it applied to an outstanding balance '
            f'from a previous game-day; net ₦0 payable.'
        )
        txn = Transaction.objects.create(
            game_day=game_day, player=player, type=Transaction.Type.PAYOUT, amount=Decimal('0'),
            requested_amount=amount, channel=Transaction.Channel.CASHIER, recorded_by=operator,
            notes=notes, status=Transaction.Status.APPROVED, approved_by=None, approved_at=timezone.now(),
        )
        log_activity(
            operator, ActivityLog.Action.PAYOUT_REQUESTED, f'Requested a payout of ₦{amount:,} for {player.display_name}',
            player=player, game_day=game_day, transaction=txn,
        )
        return txn

    notes = ''
    if net_amount < amount:
        cleared = amount - net_amount
        # "Net" spelled out explicitly (not just "payable") — a first live
        # read of the old wording ("₦X applied...; ₦Y payable") was
        # misread as Y being a sub-amount rather than the actual net figure
        # the auto-approval threshold is compared against. Fixed 2026-09-27.
        notes = (
            f'Cashier requested ₦{amount:,}. ₦{cleared:,} applied to an outstanding balance '
            f'from a previous game-day; net ₦{net_amount:,} payable.'
        )
    transaction_obj = Transaction.objects.create(
        game_day=game_day, player=player, type=Transaction.Type.PAYOUT, amount=net_amount,
        requested_amount=amount if net_amount < amount else None,
        channel=Transaction.Channel.CASHIER, recorded_by=operator, notes=notes,
        status=Transaction.Status.PENDING_APPROVAL,
    )
    log_activity(
        operator, ActivityLog.Action.PAYOUT_REQUESTED, f'Requested a payout of ₦{amount:,} for {player.display_name}',
        player=player, game_day=game_day, transaction=transaction_obj,
    )
    if net_amount <= ClubSettings.load().payout_auto_approve_threshold:
        return _execute_payout_transfer(transaction_obj, approved_by=None)
    return transaction_obj


def initiate_direct_payout(player, amount, operator):
    """
    Owner-initiated payout from the Players page (2026-09-24) — pays out up
    to a player's LIFETIME outstanding balance (selectors.player_balance),
    with no game-day involved at all: game_day=None on the resulting
    Transaction, same "between-game-day" convention as any other Outstanding
    entry (it shows up there, not on any game-day's ledger).

    Distinct from initiate_payout, which is always Cashier-side, always
    scoped to a currently-open game-day, and capped at that game-day's own
    winnings — this is the back-office equivalent for a player who's owed
    money independent of tonight's table (e.g. from a Deal, or a balance
    carried over from a previous game-day). No "must have left the table"
    gate either — there's no table this is scoped to.

    Revised 2026-09-28: always executes immediately, regardless of amount —
    ClubSettings.payout_auto_approve_threshold never applies here.
    "Approval" exists to let the Owner sign off on a CASHIER's request; when
    the Owner initiates the payout themselves there's no one else to seek
    approval from, so gating this on a threshold (as it used to) meant an
    Owner's own large payout could sit PENDING_APPROVAL waiting on... the
    Owner, to approve their own action. approved_by=operator, not None —
    this is a real approval by a real person, not the threshold's "nobody
    signed off, it just cleared" marker (see _execute_payout_transfer).
    """
    available = max(selectors.player_balance(player), Decimal('0'))
    if amount <= 0:
        raise InvalidStateError('Enter an amount greater than zero.')
    if amount > available:
        raise InvalidStateError(
            f'This exceeds what {player.display_name} is owed (available: ₦{available:,}).'
        )
    if not player.bank_accounts.filter(is_default=True).exists():
        raise InvalidStateError(
            f'{player.display_name} has no bank account on file — add one before requesting a payout.'
        )

    transaction_obj = Transaction.objects.create(
        game_day=None, player=player, type=Transaction.Type.PAYOUT, amount=amount,
        channel=Transaction.Channel.CASHIER, recorded_by=operator,
        status=Transaction.Status.PENDING_APPROVAL,
    )
    result = _execute_payout_transfer(transaction_obj, approved_by=operator)
    outcome = 'but the transfer failed' if result.status == Transaction.Status.TRANSFER_FAILED else 'and it was transferred'
    log_activity(
        operator, ActivityLog.Action.PAYOUT_APPROVED, f'Paid out ₦{amount:,} to {player.display_name} ({outcome})',
        player=player, transaction=result,
    )
    return result


def _execute_payout_transfer(transaction_obj, approved_by):
    """
    Shared by approve_payout (Owner manually approves) and
    initiate_payout's auto-approval path (amount at/under
    ClubSettings.payout_auto_approve_threshold, approved_by=None) — the
    funds-guard, the real Paystack transfer, and the resulting status are
    identical either way; only who (if anyone) approved it differs.

    Guards against the club's Main Account balance itself going negative —
    checked first, before approved_by/approved_at are ever touched, so an
    insufficient-funds rejection leaves the transaction completely
    untouched and retryable once funds arrive (distinct from
    TRANSFER_FAILED, which means a transfer was actually attempted and
    failed). Runs inside one atomic, row-locked block: two concurrent
    approvals of the SAME transaction (double-click, two tabs) would
    otherwise have a bare TOCTOU race on the status check alone;
    select_for_update() serializes that plus the funds check. If the
    transfer can't be sent (no bank account on file, Paystack rejects
    it, ...), the payout lands TRANSFER_FAILED instead of APPROVED so it's
    visibly stuck rather than silently "approved" with nothing moving —
    retryable by calling approve_payout again once the underlying issue is
    fixed.
    """
    with db_transaction.atomic():
        transaction_obj = Transaction.objects.select_for_update().get(pk=transaction_obj.pk)
        if transaction_obj.status not in (Transaction.Status.PENDING_APPROVAL, Transaction.Status.TRANSFER_FAILED):
            raise InvalidStateError('Only a pending or previously failed payout can be approved.')
        # main_account_balance() already has THIS payout's own debit baked in
        # (it's status-agnostic, same as the player-side balance check — a
        # pending payout already reserves its amount) — so the right test is
        # "would honoring every currently-reserved obligation, including this
        # one, push the account negative," not amount-vs-balance directly.
        if selectors.main_account_balance() < 0:
            raise InvalidStateError('Insufficient Main Account balance to complete this payout.')

        # Deferred import: payments.services imports gaming.services (record_transaction)
        # at module level, so importing it back at module level here would be circular.
        from payments.services import PaystackAPIError, initiate_payout_transfer

        transaction_obj.approved_by = approved_by
        transaction_obj.approved_at = timezone.now()
        try:
            transfer_code = initiate_payout_transfer(transaction_obj)
        except PaystackAPIError as exc:
            transaction_obj.status = Transaction.Status.TRANSFER_FAILED
            transaction_obj.notes = f'{transaction_obj.notes}\nTransfer failed: {exc}'.strip()
            transaction_obj.save(update_fields=['status', 'notes', 'approved_by', 'approved_at'])
            return transaction_obj

        transaction_obj.status = Transaction.Status.APPROVED
        transaction_obj.external_reference = transfer_code
        transaction_obj.save(update_fields=['status', 'approved_by', 'approved_at', 'external_reference'])
        return transaction_obj


def approve_payout(transaction_obj, operator):
    """
    Owner manually approves a still-pending (or previously TRANSFER_FAILED)
    payout — the auto-approval path (see initiate_payout) handles anything
    at or under the club's threshold on its own; this is for the rest.
    See _execute_payout_transfer for what approval actually does.
    """
    if operator.role != StaffUser.Role.OWNER:
        raise AuthorizationError('Only the Owner can approve a payout.')
    if transaction_obj.type != Transaction.Type.PAYOUT:
        raise ValueError('Not a payout transaction.')
    result = _execute_payout_transfer(transaction_obj, approved_by=operator)
    outcome = 'but the transfer failed' if result.status == Transaction.Status.TRANSFER_FAILED else 'and it was transferred'
    log_activity(
        operator, ActivityLog.Action.PAYOUT_APPROVED,
        f'Approved a payout of ₦{result.amount:,} for {result.player.display_name} ({outcome})',
        player=result.player, game_day=result.game_day, transaction=result,
    )
    return result


def reject_payout(transaction_obj, operator, reason):
    """
    Owner declines a pending (or previously failed) payout — added
    2026-09-15. Reuses void_transaction's own fields (is_voided, voided_by,
    voided_at, void_reason) rather than a parallel set of "rejected_*"
    fields: a rejected payout must drop out of every balance sum exactly the
    way a voided one already does (every balance/aggregate selector filters
    only is_voided=False, never by status — so without this, a "rejected"
    payout would keep silently debiting the player forever, since it was
    already counted the moment it went PENDING_APPROVAL). status=REJECTED is
    kept as the more specific, user-facing state on top of that.
    """
    if operator.role != StaffUser.Role.OWNER:
        raise AuthorizationError('Only the Owner can reject a payout.')
    if transaction_obj.type != Transaction.Type.PAYOUT:
        raise ValueError('Not a payout transaction.')
    if transaction_obj.status not in (Transaction.Status.PENDING_APPROVAL, Transaction.Status.TRANSFER_FAILED):
        raise InvalidStateError('Only a pending or previously failed payout can be rejected.')

    transaction_obj.status = Transaction.Status.REJECTED
    transaction_obj.is_voided = True
    transaction_obj.voided_by = operator
    transaction_obj.voided_at = timezone.now()
    transaction_obj.void_reason = reason
    transaction_obj.save(update_fields=['status', 'is_voided', 'voided_by', 'voided_at', 'void_reason'])
    log_activity(
        operator, ActivityLog.Action.PAYOUT_REJECTED,
        f'Rejected a payout of ₦{transaction_obj.amount:,} for {transaction_obj.player.display_name}',
        player=transaction_obj.player, game_day=transaction_obj.game_day, transaction=transaction_obj,
        details={'reason': reason},
    )
    return transaction_obj
