from decimal import Decimal

from rest_framework import serializers

from accounts.models import Player, StaffMember
from accounts.serializers import PlayerBankAccountSerializer

from . import selectors
from .models import ClubBankAccount, ClubSettings, ConversionRate, Game, GameDay, GameDaySummary, ProfitSplitArrangement, Table, Transaction


def services_label(game_day):
    from .services import game_day_label
    return game_day_label(game_day)


class GameSerializer(serializers.ModelSerializer):
    class Meta:
        model = Game
        fields = ['id', 'name', 'is_active', 'max_players', 'kind', 'chip_set']
        # kind/chip_set are the Owner-editable bits (PATCH, see GameViewSet); the rest stays seeded.
        read_only_fields = ['id', 'name', 'is_active', 'max_players']


class TableSerializer(serializers.ModelSerializer):
    """
    id/game/name/is_active stay locked (row identity — see TableViewSet's
    own comment); everything else here is the Owner/Floor-Manager-editable
    "Settings" screen fields added 2026-09-23 — see Table's own docstring.
    """

    class Meta:
        model = Table
        fields = [
            'id', 'game', 'name', 'default_buy_in', 'is_active',
            'rake_percentage', 'small_blind', 'big_blind', 'max_players', 'max_chips_issuable',
        ]
        read_only_fields = ['id', 'game', 'name', 'is_active']


class ClubSettingsSerializer(serializers.ModelSerializer):
    def validate_session_live_minutes(self, value):
        if not 2 <= value <= 120:
            raise serializers.ValidationError('Enter whole minutes between 2 and 120.')
        return value

    class Meta:
        model = ClubSettings
        fields = [
            'require_approval_open_game_day', 'require_approval_close_game_day', 'require_approval_issue_chips',
            'require_approval_return_chips', 'require_approval_add_tip', 'require_approval_add_rake',
            'payout_auto_approve_threshold', 'owner_dashboard_game_day_enabled',
            'cashier_can_initiate_payout', 'idle_lock_minutes', 'one_cashier_per_game', 'session_live_minutes',
            'observe_min_player_time', 'min_player_time_minutes',
            'track_away_from_table', 'away_max_minutes',
            'auto_issue_buy_in_on_seating', 'deals_list_scope',
        ]

    # 30-minute floor, 30-minute increments — see ClubSettings' own
    # docstring. Only enforced when the field is actually being written
    # (partial PATCHes are the norm here — see ClubSettingsView), and only
    # meaningfully matters once observe_min_player_time is on, but validated
    # unconditionally so a stored value can never drift out of the shape the
    # frontend's stepped input promises.
    def validate_min_player_time_minutes(self, value):
        if value < 30 or value % 30 != 0:
            raise serializers.ValidationError('Must be at least 30 minutes, in 30-minute increments.')
        return value


class GameDaySummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = GameDaySummary
        fields = [
            'num_players', 'chips_out_total', 'chips_in_total', 'rake_total', 'tips_total',
            'chips_variance', 'total_payments', 'game_balance', 'chip_discrepancy_reason', 'created_at',
        ]


class ChipDiscrepancySerializer(serializers.Serializer):
    """gaming.services.game_day_chip_discrepancy's return shape — None
    (omitted) once chips reconcile. Added 2026-09-22."""

    chips_out_total = serializers.DecimalField(max_digits=14, decimal_places=0)
    chips_in_total = serializers.DecimalField(max_digits=14, decimal_places=0)
    rake_total = serializers.DecimalField(max_digits=14, decimal_places=0)
    tips_total = serializers.DecimalField(max_digits=14, decimal_places=0)
    amount = serializers.DecimalField(max_digits=14, decimal_places=0)
    direction = serializers.ChoiceField(choices=['short', 'excess'])


class GameDayChipsTotalsSerializer(serializers.Serializer):
    """
    selectors.game_day_chips_totals' return shape, live (not the frozen
    close-time summary). Added 2026-09-23 for the Cashier's persistent
    chips-caption — it needs rake_total/tips_total too (the same figures
    record_transaction's CHIPS_IN ceiling nets out), which neither `ledger`
    nor `activity` can supply: both exclude RAKE/TIP rows entirely (see
    EXCLUDED_FROM_GAME_DAY_LEDGER — they're day-level entries, not scoped to
    any one player), so a caption built only from those two feeds could
    never reflect them however it filtered its own data client-side.
    """

    chips_out_total = serializers.DecimalField(max_digits=14, decimal_places=0)
    chips_in_total = serializers.DecimalField(max_digits=14, decimal_places=0)
    rake_total = serializers.DecimalField(max_digits=14, decimal_places=0)
    tips_total = serializers.DecimalField(max_digits=14, decimal_places=0)


class GameDaySerializer(serializers.ModelSerializer):
    # None until the game-day is closed — see gaming.services.close_game_day.
    summary = serializers.SerializerMethodField()
    # The active-seat cap for tonight's game (selectors.max_active_players —
    # Texas Hold'em 9, Omaha 8, ...) — exposed directly so the frontend can
    # size its seat grid without a second round-trip to /games/. Added
    # 2026-09-21 alongside Game.max_players.
    max_players = serializers.SerializerMethodField()
    # Added 2026-12-12 (several games at once): what the Cashier's "Choose your
    # game" screen and the chip-move picker need without extra round-trips.
    game_name = serializers.CharField(source='game.name', read_only=True, default=None)
    game_kind = serializers.SerializerMethodField()
    chip_set = serializers.SerializerMethodField()
    table_name = serializers.CharField(source='table.name', read_only=True, default=None)
    is_poker = serializers.BooleanField(read_only=True)
    pending_arrivals = serializers.SerializerMethodField()
    working_cashiers = serializers.SerializerMethodField()

    class Meta:
        model = GameDay
        fields = [
            'id', 'number', 'started_at', 'ended_at', 'status',
            'opened_by', 'opened_by_floor_manager', 'closed_by', 'closed_by_floor_manager', 'summary',
            # Added 2026-09-21 — see Game/Table/GameDay.buy_in_amount.
            'game', 'table', 'buy_in_amount', 'max_players',
            'night', 'game_name', 'game_kind', 'chip_set', 'table_name', 'is_poker', 'pending_arrivals', 'working_cashiers',
        ]
        read_only_fields = fields

    def get_game_kind(self, obj):
        return obj.game.kind if obj.game_id else 'POKER'

    def get_chip_set(self, obj):
        return obj.game.chip_set if obj.game_id else 'standard'

    def get_pending_arrivals(self, obj):
        # Chip moves waiting for this game's Cashier to accept (open game-days only).
        if obj.status != GameDay.Status.OPEN:
            return []
        rows = Transaction.objects.filter(
            game_day=obj, type=Transaction.Type.TABLE_MOVE_IN, is_voided=False, arrival_confirmed_at__isnull=True,
        ).select_related('player', 'linked_transaction__game_day__table')
        return [
            {
                'id': t.id, 'player': t.player_id, 'player_name': t.player.display_name, 'amount': t.amount,
                'from_label': services_label(t.linked_transaction.game_day) if t.linked_transaction_id else '',
            }
            for t in rows
        ]

    def get_summary(self, obj):
        try:
            return GameDaySummarySerializer(obj.summary).data
        except GameDaySummary.DoesNotExist:
            return None

    def get_max_players(self, obj):
        return selectors.max_active_players(obj)

    def get_working_cashiers(self, obj):
        # Who is on this game right now (a live session) — the chooser shows it and greys the game out
        # when the club allows one Cashier per game. Names only; no balances.
        return [{'id': a.user_id, 'name': a.user.get_full_name() or a.user.username}
                for a in selectors.live_cashier_assignments(obj)]


class GameDaySummaryPreviewSerializer(serializers.Serializer):
    """
    What close() would write to GameDaySummary, computed live — see
    gaming.selectors.game_day_summary_data. A plain Serializer (not
    ModelSerializer) since there's no model instance yet to serialize, only
    a dict; DRF's field/attribute resolution works the same way for both.
    Mirrors GameDaySummarySerializer's DecimalField string-coercion so a
    preview and the eventual real summary look identical over the wire.
    """

    num_players = serializers.IntegerField()
    num_players_seated = serializers.IntegerField()
    # True when the game-day can be discarded instead of closed — see
    # gaming.selectors.game_day_is_discardable.
    can_discard = serializers.BooleanField()
    chips_out_total = serializers.DecimalField(max_digits=14, decimal_places=0)
    chips_in_total = serializers.DecimalField(max_digits=14, decimal_places=0)
    rake_total = serializers.DecimalField(max_digits=14, decimal_places=0)
    tips_total = serializers.DecimalField(max_digits=14, decimal_places=0)
    chips_variance = serializers.DecimalField(max_digits=14, decimal_places=0)
    total_payments = serializers.DecimalField(max_digits=14, decimal_places=0)
    game_balance = serializers.DecimalField(max_digits=14, decimal_places=0)
    outstanding_chips_after_close = serializers.DecimalField(max_digits=14, decimal_places=0)
    # Added 2026-09-22 alongside services.close_game_day's new close-time
    # rules — lets the Cashier see these up front, in the same words the
    # service itself would use, rather than only discovering them after
    # entering a PIN. close_blocked_reason is the HARD block (active
    # players still seated — not overridable); chip_discrepancy is the
    # ACKNOWLEDGE-and-sign-off condition (see gaming.services for both).
    active_players_count = serializers.IntegerField()
    close_blocked_reason = serializers.CharField(allow_null=True)
    chip_discrepancy = ChipDiscrepancySerializer(allow_null=True)


class OpenGameDaySerializer(serializers.Serializer):
    number = serializers.IntegerField()
    started_at = serializers.DateTimeField(required=False)
    floor_manager_id = serializers.IntegerField(required=False, allow_null=True)
    floor_manager_pin = serializers.CharField(required=False, allow_blank=True)
    owner_id = serializers.IntegerField(required=False, allow_null=True)
    owner_pin = serializers.CharField(required=False, allow_blank=True)
    # Added 2026-09-21 — the "Start game-day" flow's three steps. All
    # optional so a game-day can still be opened without them, same as
    # before this change. buy_in_amount defaults server-side to
    # table.default_buy_in when a table is given but no amount is set —
    # see gaming.services.open_game_day.
    game_id = serializers.PrimaryKeyRelatedField(
        source='game', queryset=Game.objects.all(), required=False, allow_null=True,
    )
    table_id = serializers.PrimaryKeyRelatedField(
        source='table', queryset=Table.objects.all(), required=False, allow_null=True,
    )
    buy_in_amount = serializers.DecimalField(max_digits=14, decimal_places=0, required=False, allow_null=True)


class CloseGameDaySerializer(serializers.Serializer):
    floor_manager_id = serializers.IntegerField(required=False, allow_null=True)
    floor_manager_pin = serializers.CharField(required=False, allow_blank=True)
    # owner_id/owner_pin only come into play when there's a chip
    # discrepancy to acknowledge — an ordinary close stays Floor-Manager-
    # PIN-only. discrepancy_reason is required server-side (see
    # services.close_game_day) exactly when a discrepancy exists, not
    # unconditionally here — this serializer just needs to accept it.
    owner_id = serializers.IntegerField(required=False, allow_null=True)
    owner_pin = serializers.CharField(required=False, allow_blank=True)
    discrepancy_reason = serializers.CharField(required=False, allow_blank=True, default='')


class ConversionRateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ConversionRate
        fields = ['id', 'currency', 'rate_to_naira', 'game_day', 'set_by', 'set_by_floor_manager', 'created_at']
        read_only_fields = fields


class SetConversionRateSerializer(serializers.Serializer):
    currency = serializers.ChoiceField(choices=ConversionRate.Currency.choices)
    rate_to_naira = serializers.DecimalField(max_digits=12, decimal_places=4)
    game_day = serializers.PrimaryKeyRelatedField(queryset=GameDay.objects.all(), required=False, allow_null=True)
    floor_manager_id = serializers.IntegerField(required=False, allow_null=True)
    floor_manager_pin = serializers.CharField(required=False, allow_blank=True)
    owner_id = serializers.IntegerField(required=False, allow_null=True)
    owner_pin = serializers.CharField(required=False, allow_blank=True)


class TransactionSerializer(serializers.ModelSerializer):
    # Added 2026-09-25 so a ledger row can show WHO auto-approved a payout
    # stood in for — "Auto-<Cashier Name>" replaces the old generic
    # "Auto-approved" badge (see LedgerTable.vue/PayoutsView.vue). Only ever
    # meaningful for status=APPROVED + approved_by=None (the auto-approval
    # marker, see services._execute_payout_transfer), but resolved for every
    # row since who recorded any entry is generally useful, not payout-only.
    recorded_by_name = serializers.SerializerMethodField()

    class Meta:
        model = Transaction
        fields = [
            'id', 'game_day', 'player', 'type', 'amount', 'requested_amount', 'currency', 'conversion_rate',
            'channel', 'notes', 'recorded_by', 'recorded_by_name', 'floor_manager', 'confirmed_at', 'status',
            'approved_by', 'approved_at', 'is_voided', 'voided_by', 'voided_at', 'void_reason',
            'external_reference', 'created_at', 'tip_category', 'masseuse',
            'linked_transaction', 'profit_split_arrangement', 'received_into',
        ]
        read_only_fields = [f for f in fields if f not in ('game_day', 'player', 'type', 'amount', 'notes')]

    def get_recorded_by_name(self, obj):
        if obj.recorded_by_id is None:
            return None
        return obj.recorded_by.get_full_name() or obj.recorded_by.username


class LedgerEntrySerializer(TransactionSerializer):
    """A Transaction row annotated with the computed signed amount and running balance."""

    signed_amount = serializers.DecimalField(max_digits=14, decimal_places=0)
    running_balance = serializers.DecimalField(max_digits=14, decimal_places=0)

    class Meta(TransactionSerializer.Meta):
        fields = TransactionSerializer.Meta.fields + ['signed_amount', 'running_balance']


class RecordTransactionSerializer(serializers.Serializer):
    game_day = serializers.PrimaryKeyRelatedField(queryset=GameDay.objects.all(), required=False, allow_null=True)
    player = serializers.PrimaryKeyRelatedField(queryset=Player.objects.all(), required=False, allow_null=True)
    type = serializers.ChoiceField(choices=Transaction.Type.choices)
    amount = serializers.DecimalField(max_digits=14, decimal_places=0)
    currency = serializers.CharField(required=False, default='NGN')
    conversion_rate = serializers.DecimalField(
        max_digits=12, decimal_places=4, required=False, allow_null=True,
    )
    notes = serializers.CharField(required=False, allow_blank=True, default='')
    floor_manager_id = serializers.IntegerField(required=False, allow_null=True)
    floor_manager_pin = serializers.CharField(required=False, allow_blank=True)
    # Meaningful only for type=TIP — see Transaction.TipCategory. Further
    # cross-field validation (required for a TIP, MASSEUSE needs an active
    # masseuse, SERVICE_STAFF must not have one) happens in
    # gaming.services.record_transaction, not here — same pattern as this
    # serializer's other type-conditional fields.
    tip_category = serializers.ChoiceField(choices=Transaction.TipCategory.choices, required=False, allow_null=True)
    masseuse = serializers.PrimaryKeyRelatedField(
        queryset=StaffMember.objects.filter(role=StaffMember.Role.MASSEUSE), required=False, allow_null=True,
    )
    received_into = serializers.PrimaryKeyRelatedField(
        queryset=ClubBankAccount.objects.all(), required=False, allow_null=True,
    )


class ClubBankAccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = ClubBankAccount
        fields = ['id', 'bank_name', 'bank_code', 'account_number', 'account_name', 'for_transfer', 'for_pos', 'is_active']
        read_only_fields = ['id']

    def validate(self, attrs):
        for_transfer = attrs.get('for_transfer', getattr(self.instance, 'for_transfer', True))
        for_pos = attrs.get('for_pos', getattr(self.instance, 'for_pos', False))
        if not (for_transfer or for_pos):
            raise serializers.ValidationError('Choose Transfer, POS or both.')
        return attrs


class VoidTransactionSerializer(serializers.Serializer):
    reason = serializers.CharField()


class InitiatePayoutSerializer(serializers.Serializer):
    player = serializers.PrimaryKeyRelatedField(queryset=Player.objects.all())
    amount = serializers.DecimalField(max_digits=14, decimal_places=0)
    game_day = serializers.PrimaryKeyRelatedField(queryset=GameDay.objects.all(), required=False, allow_null=True)


class InitiateDirectPayoutSerializer(serializers.Serializer):
    """
    Input for the Owner's direct-payout action (2026-09-24) — see
    gaming.services.initiate_direct_payout. No game_day: this pays out a
    player's lifetime outstanding balance, not a specific game-day's
    winnings.
    """

    player = serializers.PrimaryKeyRelatedField(queryset=Player.objects.all())
    amount = serializers.DecimalField(max_digits=14, decimal_places=0)


class DealTransferSerializer(serializers.Serializer):
    """Input for the "Deals" Transfer action — see gaming.services.record_deal_transfer."""

    source_player = serializers.PrimaryKeyRelatedField(queryset=Player.objects.all())
    destination_player = serializers.PrimaryKeyRelatedField(queryset=Player.objects.all())
    amount = serializers.DecimalField(max_digits=14, decimal_places=0)
    reason = serializers.CharField()


class ProfitSplitArrangementSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProfitSplitArrangement
        fields = [
            'id', 'player', 'house_stake_pct', 'cap_amount', 'reset_cadence', 'ends_at',
            'max_resets', 'max_cumulative_value', 'payout_basis', 'payout_split_method',
            'custom_ratio_pct', 'fixed_amount', 'fixed_offset', 'is_active',
            'created_by', 'created_at', 'deactivated_at',
        ]
        read_only_fields = ['id', 'player', 'is_active', 'created_by', 'created_at', 'deactivated_at']


class CreateProfitSplitArrangementSerializer(serializers.Serializer):
    """Input for setting up a "Deals" Profit Split — see gaming.services.create_profit_split_arrangement."""

    player = serializers.PrimaryKeyRelatedField(queryset=Player.objects.all())
    house_stake_pct = serializers.DecimalField(max_digits=5, decimal_places=2)
    cap_amount = serializers.DecimalField(max_digits=14, decimal_places=0)
    reset_cadence = serializers.ChoiceField(
        choices=ProfitSplitArrangement.ResetCadence.choices,
        required=False, default=ProfitSplitArrangement.ResetCadence.ONE_OFF,
    )
    ends_at = serializers.DateTimeField(required=False, allow_null=True)
    max_resets = serializers.IntegerField(required=False, allow_null=True)
    max_cumulative_value = serializers.DecimalField(
        max_digits=14, decimal_places=0, required=False, allow_null=True,
    )
    payout_basis = serializers.ChoiceField(
        choices=ProfitSplitArrangement.PayoutBasis.choices,
        required=False, default=ProfitSplitArrangement.PayoutBasis.AFTER_BUYIN,
    )
    payout_split_method = serializers.ChoiceField(
        choices=ProfitSplitArrangement.PayoutSplitMethod.choices,
        required=False, default=ProfitSplitArrangement.PayoutSplitMethod.STAKE_RATIO,
    )
    custom_ratio_pct = serializers.DecimalField(max_digits=5, decimal_places=2, required=False, allow_null=True)
    fixed_amount = serializers.DecimalField(max_digits=14, decimal_places=0, required=False, allow_null=True)
    fixed_offset = serializers.DecimalField(max_digits=14, decimal_places=0, required=False, allow_null=True)


class ProfitSplitStatusSerializer(serializers.Serializer):
    """What gaming.selectors.profit_split_status computes, plus the arrangement itself."""

    arrangement = ProfitSplitArrangementSerializer()
    period_start = serializers.DateTimeField()
    periods_elapsed = serializers.IntegerField()
    covered_this_period = serializers.DecimalField(max_digits=14, decimal_places=0)
    cumulative_covered = serializers.DecimalField(max_digits=14, decimal_places=0)
    cumulative_returned = serializers.DecimalField(max_digits=14, decimal_places=0)
    net_result = serializers.DecimalField(max_digits=14, decimal_places=0)
    at_risk = serializers.DecimalField(max_digits=14, decimal_places=0)
    is_exhausted = serializers.BooleanField()
    exhausted_reason = serializers.CharField(allow_null=True)
    available_stake_this_period = serializers.DecimalField(max_digits=14, decimal_places=0)


class DealsLedgerSummaryRowSerializer(serializers.Serializer):
    """One row of gaming.selectors.deals_ledger_summary — see that function's own docstring."""

    game_day_id = serializers.IntegerField()
    number = serializers.IntegerField()
    date = serializers.DateTimeField()
    stake_total = serializers.DecimalField(max_digits=14, decimal_places=0)
    roi_total = serializers.DecimalField(max_digits=14, decimal_places=0)
    net = serializers.DecimalField(max_digits=14, decimal_places=0)


class DealsLedgerDetailRowSerializer(serializers.Serializer):
    """One row of gaming.selectors.deals_ledger_detail — see that function's own docstring."""

    player_id = serializers.IntegerField()
    player_name = serializers.CharField()
    chips = serializers.DecimalField(max_digits=14, decimal_places=0)
    arrangement_id = serializers.IntegerField()
    house_stake_pct = serializers.DecimalField(max_digits=5, decimal_places=2)
    payout_split_method = serializers.ChoiceField(choices=ProfitSplitArrangement.PayoutSplitMethod.choices)
    custom_ratio_pct = serializers.DecimalField(max_digits=5, decimal_places=2, allow_null=True)
    fixed_amount = serializers.DecimalField(max_digits=14, decimal_places=0, allow_null=True)
    spa = serializers.DecimalField(max_digits=14, decimal_places=0)
    cash_out = serializers.DecimalField(max_digits=14, decimal_places=0)
    roi = serializers.DecimalField(max_digits=14, decimal_places=0)


class GameDaySeatedPlayerSerializer(serializers.Serializer):
    """
    One row of gaming.selectors.game_day_players(game_day) — a GameDayPlayer
    (see that model) flattened with the Cashier-visible balance (see
    selectors.cashier_visible_balance): this game-day's own activity, plus
    any credit carried forward from a previous game-day that the house
    still owes this player — never a debt carried forward. Added
    2026-09-13 for the Cashier's "current game-day players only" list, see
    CONCEPT.md's "Cashier player-history visibility"; the carried-credit
    exception added 2026-09-25.
    """

    id = serializers.IntegerField(source='player.id')
    account_code = serializers.CharField(source='player.account_code')
    display_name = serializers.CharField(source='player.display_name')
    chips_limit = serializers.DecimalField(
        source='player.chips_limit', max_digits=14, decimal_places=0, allow_null=True,
    )
    bank_accounts = PlayerBankAccountSerializer(source='player.bank_accounts', many=True)
    balance = serializers.SerializerMethodField()
    chips_used_today = serializers.SerializerMethodField()
    # Live "how much more can be issued right now" — see
    # selectors.chips_room_remaining. Added 2026-09-28 specifically so a
    # Profit-Split stake deal doesn't make the plain chips_limit badge
    # misleading (a Cashier comparing chips_used_today to the real
    # chips_limit would think less room is left than a stake deal actually
    # allows). None whenever chips_limit itself is None (no limit set).
    chips_room_remaining = serializers.SerializerMethodField()
    gaming_account = serializers.SerializerMethodField()
    added_at = serializers.DateTimeField()
    # Null = still active at the table; set = "left the table" — see
    # gaming.services.leave_table. Added 2026-09-14.
    left_at = serializers.DateTimeField(allow_null=True)
    # Null = seated but not assigned a specific numbered seat yet — see
    # gaming.services.seat_player/move_seat. Added 2026-09-17.
    seat_number = serializers.IntegerField(allow_null=True)
    # True while this player has a payout stuck at TRANSFER_FAILED tonight
    # — see selectors.player_has_failed_payout's own comment. Added
    # 2026-09-23 so the Cashier isn't the last to know a payout they
    # initiated didn't actually go through.
    payout_failed = serializers.SerializerMethodField()

    def get_payout_failed(self, obj):
        from . import selectors
        return selectors.player_has_failed_payout(obj.player, obj.game_day)

    def get_balance(self, obj):
        # cashier_visible_balance, not the raw game-day balance: a debt
        # carried over from a previous game-day stays hidden as before, but
        # a credit (the house owes this player) is folded in and shown —
        # see that selector's docstring and CONCEPT.md's "Cashier
        # player-history visibility".
        from . import selectors
        return selectors.cashier_visible_balance(obj.player, obj.game_day)

    def get_chips_used_today(self, obj):
        # Credit limits apply to live poker only (2026-12-12).
        if obj.player.chips_limit is None or not obj.game_day.is_poker:
            return None
        balance = self.get_balance(obj)
        return -balance if balance < 0 else Decimal('0')

    def get_chips_room_remaining(self, obj):
        from . import selectors
        if not obj.game_day.is_poker:
            return None
        return selectors.chips_room_remaining(obj.player, obj.game_day)

    def get_gaming_account(self, obj):
        # None until provisioned — mirrors accounts.PlayerSerializer.get_gaming_account.
        from payments.models import PaystackAccount
        from payments.serializers import PaystackAccountSerializer

        try:
            account = obj.player.gaming_account
        except PaystackAccount.DoesNotExist:
            return None
        return PaystackAccountSerializer(account).data


class SeatPlayerSerializer(serializers.Serializer):
    """
    Input for "add a player for tonight" — either `player_id` (seat an
    existing club player) or `display_name` (create a new one and seat it
    in the same call). See CONCEPT.md's Buy-in flow.

    `account_code` was dropped from this input 2026-09-25 — a new player's
    code is now auto-assigned from the AccountCode pool (see
    gaming.services._assign_next_account_code), not typed in by hand.
    """

    player_id = serializers.PrimaryKeyRelatedField(source='player', queryset=Player.objects.all(), required=False)
    display_name = serializers.CharField(required=False)
    # Optional — the specific seat tapped on the Cashier's screen. Omitted
    # (e.g. the bulk "+ Add Player" flow) leaves the player unassigned.
    seat_number = serializers.IntegerField(required=False, allow_null=True)

    def validate(self, data):
        has_existing = 'player' in data
        has_new_fields = 'display_name' in data
        if not has_existing and not has_new_fields:
            raise serializers.ValidationError(
                'Provide either player_id (existing player) or display_name (new player).'
            )
        if has_existing and has_new_fields:
            raise serializers.ValidationError('Provide player_id OR display_name, not both.')
        return data
