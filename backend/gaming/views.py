from decimal import Decimal

from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import Player, StaffUser
from tenants.features import RequiresFeature, club_features, feature_enabled
from accounts.permissions import IsCashierOrOwner, IsFloorManagerOrOwner, IsOwner, IsOwnerOrAccountant

from . import selectors, services
from .activity import log_activity
from .exceptions import TableFullError
from .models import ActivityLog, ClubBankAccount, ClubSettings, ConversionRate, Game, GameDay, ProfitSplitArrangement, Table, Transaction
from .serializers import (
    ClubBankAccountSerializer,
    ClubSettingsSerializer,
    CloseGameDaySerializer,
    ConversionRateSerializer,
    CreateProfitSplitArrangementSerializer,
    DealsLedgerDetailRowSerializer,
    DealsLedgerSummaryRowSerializer,
    DealTransferSerializer,
    GameDayChipsTotalsSerializer,
    GameDaySeatedPlayerSerializer,
    GameDaySerializer,
    GameDaySummaryPreviewSerializer,
    GameSerializer,
    InitiateDirectPayoutSerializer,
    InitiatePayoutSerializer,
    LedgerEntrySerializer,
    OpenGameDaySerializer,
    ProfitSplitArrangementSerializer,
    ProfitSplitStatusSerializer,
    RecordTransactionSerializer,
    SeatPlayerSerializer,
    SetConversionRateSerializer,
    TableSerializer,
    TransactionSerializer,
    VoidTransactionSerializer,
)

# Only the Owner can create these — a Deal/write-off is the Owner's own decision.
OWNER_ONLY_TRANSACTION_TYPES = {Transaction.Type.PAYMENT_DEAL, Transaction.Type.WRITE_OFF}


class GameDayViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = GameDay.objects.all().order_by('-number')
    serializer_class = GameDaySerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        # Added 2026-09-24 for the Players page's "View ledger" modal — only
        # game-days a given player actually played in (GameDayPlayer rows —
        # see that model's own docstring on why this, not a Transaction
        # scan, is the right source: a player can be seated with no
        # Transaction yet). ?player=<id>, otherwise unfiltered as before.
        qs = GameDay.objects.all().order_by('-number')
        player_id = self.request.query_params.get('player')
        if player_id:
            qs = qs.filter(seated_players__player_id=player_id).distinct()
        # ?status=OPEN added 2026-09-26 for the Owner Dashboard's "live
        # tables" summary — nothing stops more than one game-day being OPEN
        # at once (one per Table; see Table/open_game_day's own docstrings,
        # no uniqueness constraint), only the single-active-table Cashier
        # screen and GameDay.current ever assumed there'd be just one.
        gd_status = self.request.query_params.get('status')
        if gd_status:
            qs = qs.filter(status=gd_status)
        return qs

    def get_object(self):
        # A game-day can now be deleted outright (discard_empty_game_day),
        # so another device may still be showing one that's gone.
        try:
            return super().get_object()
        except Http404:
            raise NotFound('This game-day no longer exists — it may have been discarded on another device. Refresh to continue.')

    @action(detail=False, methods=['get'])
    def current(self, request):
        """The currently open game-day, or null — added 2026-09-14 so the frontend
        doesn't have to fetch the whole history just to find today's."""
        # A Cashier gets the game they picked (or the only open one); everyone
        # else the most recently opened — what single-table clubs always had.
        game_day = selectors.active_game_day_for(request.user)
        return Response(GameDaySerializer(game_day).data if game_day else None)

    @action(detail=False, methods=['get'], url_path='open-games')
    def open_games(self, request):
        """Every open game-day — the Cashier's "Choose your game" list and the Owner's switcher (2026-12-12)."""
        mine = selectors.assigned_game_day(request.user) if request.user.role == StaffUser.Role.CASHIER else None
        return Response({
            'results': GameDaySerializer(selectors.open_game_days(), many=True).data,
            'assigned': mine.pk if mine else None,
        })

    @action(detail=True, methods=['post'], url_path='work-here')
    def work_here(self, request, pk=None):
        """A Cashier picks the game they are working (one at a time)."""
        if request.user.role != StaffUser.Role.CASHIER:
            return Response({'detail': 'Only a Cashier picks a game.'}, status=status.HTTP_403_FORBIDDEN)
        game_day = services.assign_cashier_to_game_day(request.user, self.get_object())
        return Response(GameDaySerializer(game_day).data)

    @action(detail=True, methods=['post'], url_path='release-cashier')
    def release_cashier(self, request, pk=None):
        """Owner / Floor Manager frees a Cashier's hold on this game; the Cashier lands on "Choose your game"."""
        services.release_cashier_from_game_day(self.get_object(), request.data.get('cashier'), request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'])
    def move(self, request, pk=None):
        """Move a player's chips from this game to another open game (same chips only)."""
        source = self.get_object()
        player = get_object_or_404(Player, pk=request.data.get('player'))
        destination = get_object_or_404(GameDay, pk=request.data.get('destination'))
        try:
            amount = Decimal(str(request.data.get('amount')))
        except Exception:
            return Response({'detail': 'Enter the amount of chips moved.'}, status=status.HTTP_400_BAD_REQUEST)
        out_txn, in_txn = services.move_between_tables(
            source, destination, player, amount, request.user, notes=request.data.get('notes', '') or '',
        )
        return Response({'out': TransactionSerializer(out_txn).data, 'in': TransactionSerializer(in_txn).data},
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='accept-arrival')
    def accept_arrival(self, request, pk=None):
        game_day = self.get_object()
        txn = get_object_or_404(Transaction, pk=request.data.get('transaction'), game_day=game_day)
        return Response(TransactionSerializer(services.accept_arrival(txn, request.user)).data)

    @action(detail=True, methods=['post'], url_path='send-back')
    def send_back(self, request, pk=None):
        game_day = self.get_object()
        txn = get_object_or_404(Transaction, pk=request.data.get('transaction'), game_day=game_day)
        return Response(TransactionSerializer(
            services.send_back_arrival(txn, request.user, request.data.get('reason', ''))
        ).data)

    @action(detail=False, methods=['post'])
    def open(self, request):
        """
        Owner or a Floor Manager PIN required — see gaming.services.open_game_day.
        Added 2026-09-21: optional game_id/table_id/buy_in_amount for the
        "Start game-day" flow (Game → Table → Buy-in).
        """
        serializer = OpenGameDaySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        game_day = services.open_game_day(
            number=data['number'],
            started_at=data.get('started_at') or timezone.now(),
            operator=request.user,
            floor_manager_id=data.get('floor_manager_id'),
            floor_manager_pin=data.get('floor_manager_pin'),
            owner_id=data.get('owner_id'),
            owner_pin=data.get('owner_pin'),
            game=data.get('game'),
            table=data.get('table'),
            buy_in_amount=data.get('buy_in_amount'),
        )
        if request.user.role == StaffUser.Role.CASHIER:
            # The Cashier who opens a game works it — and leaves any other (one game at a time).
            services.assign_cashier_to_game_day(request.user, game_day)
        return Response(GameDaySerializer(game_day).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'], url_path='chips-totals')
    def chips_totals(self, request, pk=None):
        """
        Live chips out/in/rake/tip totals — see selectors.game_day_chips_totals
        and GameDayChipsTotalsSerializer's own comment on why the Cashier's
        chips-caption needs this dedicated endpoint rather than deriving
        rake/tips from `ledger`/`activity` (added 2026-09-23, fixing a bug
        where the caption never picked up rake/tips at all).
        """
        game_day = self.get_object()
        data = selectors.game_day_chips_totals(game_day)
        return Response(GameDayChipsTotalsSerializer(data).data)

    @action(detail=True, methods=['get'], url_path='close-preview')
    def close_preview(self, request, pk=None):
        """
        What close() would write to GameDaySummary, computed live (read-only —
        game_day_summary_data has no side effects) so the Cashier's close
        confirmation can show real numbers before committing. Added 2026-09-14.
        """
        game_day = self.get_object()
        data = selectors.game_day_summary_data(game_day)
        data['num_players_seated'] = selectors.game_day_players(game_day).count()
        data['outstanding_chips_after_close'] = selectors.outstanding_chips_total() + data['chips_variance']
        data['active_players_count'] = selectors.active_game_day_players_count(game_day)
        data['close_blocked_reason'] = services.close_blocked_reason(game_day)
        data['chip_discrepancy'] = services.game_day_chip_discrepancy(game_day)
        data['can_discard'] = selectors.game_day_is_discardable(game_day)
        return Response(GameDaySummaryPreviewSerializer(data).data)

    @action(detail=True, methods=['post'])
    def discard(self, request, pk=None):
        """Deletes an open game-day with nothing to reconcile, no sign-off
        needed — see gaming.services.discard_empty_game_day."""
        game_day = self.get_object()
        number = game_day.number
        services.discard_empty_game_day(game_day, operator=request.user)
        return Response({'discarded': True, 'number': number})

    @action(detail=True, methods=['post'])
    def close(self, request, pk=None):
        """Floor-Manager-PIN-only on an ordinary close; a chip discrepancy
        widens this to Owner-or-Floor-Manager with a required reason — see
        gaming.services.close_game_day."""
        game_day = self.get_object()
        serializer = CloseGameDaySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        game_day = services.close_game_day(
            game_day, operator=request.user,
            floor_manager_id=data.get('floor_manager_id'),
            floor_manager_pin=data.get('floor_manager_pin'),
            owner_id=data.get('owner_id'),
            owner_pin=data.get('owner_pin'),
            discrepancy_reason=data.get('discrepancy_reason', ''),
        )
        return Response(GameDaySerializer(game_day).data)

    @action(detail=True, methods=['get'])
    def ledger(self, request, pk=None):
        """The club-wide Game-Day Ledger (CONCEPT.md's spec'd worked example) —
        one cumulative running_balance across every player's interleaved
        transactions. NOT any individual player's balance — see `activity`."""
        game_day = self.get_object()
        rows = selectors.game_day_ledger(game_day)
        return Response(LedgerEntrySerializer(rows, many=True).data)

    @action(detail=True, methods=['get'])
    def activity(self, request, pk=None):
        """
        The Cashier's live 'today's activity' feed on the Active Game-Day
        working screen — same rows as `ledger`, but running_balance is scoped
        per-player (see gaming.selectors.game_day_activity_feed). Added
        2026-09-14 after `ledger`'s club-wide total was found displayed next
        to individual players' names, reading as their own balance when it
        wasn't.
        """
        game_day = self.get_object()
        rows = selectors.game_day_activity_feed(game_day)
        return Response(LedgerEntrySerializer(rows, many=True).data)

    @action(detail=True, methods=['get'], url_path=r'players/(?P<player_pk>\d+)/ledger')
    def player_ledger(self, request, pk=None, player_pk=None):
        game_day = self.get_object()
        player = get_object_or_404(Player, pk=player_pk)
        rows = selectors.player_game_day_ledger(game_day, player)
        return Response(LedgerEntrySerializer(rows, many=True).data)

    @action(detail=True, methods=['get', 'post'], url_path='players')
    def players(self, request, pk=None):
        """
        GET: players seated at this game-day (see GameDayPlayer) — the
        Cashier-facing Players list, scoped to the current game-day only.
        POST: seat a player for this game-day — either an existing player
        (player_id) or a brand-new one (display_name only — their
        account_code is auto-assigned, see services._assign_next_account_code),
        per CONCEPT.md's Buy-in flow. Cashier or Owner only, same as PlayerViewSet.
        """
        game_day = self.get_object()
        if request.method == 'GET':
            rows = selectors.game_day_players(game_day)
            return Response(GameDaySeatedPlayerSerializer(rows, many=True).data)

        if not IsCashierOrOwner().has_permission(request, self):
            return Response({'detail': 'Only a Cashier or the Owner can add a player.'}, status=403)
        serializer = SeatPlayerSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            player = services.seat_player(
                game_day, request.user, player=data.get('player'),
                player_fields=({'display_name': data['display_name']} if 'player' not in data else None),
                seat_number=data.get('seat_number'),
                creation_key=request.headers.get('Idempotency-Key'),
            )
        except TableFullError as exc:
            # Caught here (not left to the global handler) so the response can
            # carry registered_not_seated/player_id — the frontend needs to
            # tell "seat capacity full" apart from any other 400 without
            # string-matching the message. The Player row (if newly created)
            # is NOT rolled back — see seat_player's own docstring.
            return Response(
                {'detail': str(exc), 'registered_not_seated': True, 'player_id': exc.player.id}, status=400,
            )
        seat = selectors.game_day_players(game_day).get(player=player)
        return Response(GameDaySeatedPlayerSerializer(seat).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'], url_path=r'players/(?P<player_pk>\d+)')
    def player_detail(self, request, pk=None, player_pk=None):
        """
        One seated player, game-day-scoped — backs PlayerDetailView. 404 if
        that player isn't seated at this game-day (they're never auto-added
        just by looking them up).
        """
        game_day = self.get_object()
        seat = get_object_or_404(selectors.game_day_players(game_day), player_id=player_pk)
        return Response(GameDaySeatedPlayerSerializer(seat).data)

    @action(detail=True, methods=['post'], url_path=r'players/(?P<player_pk>\d+)/leave')
    def player_leave(self, request, pk=None, player_pk=None):
        """
        Marks a seated player as having left tonight's table — see
        gaming.services.leave_table. Cashier or Owner only, same as seating
        them. Not a physical count or financial action on its own —
        returning chips is its own separate, PIN-witnessed CHIPS_IN entry,
        recorded before this is called.
        """
        if not IsCashierOrOwner().has_permission(request, self):
            return Response({'detail': 'Only a Cashier or the Owner can do this.'}, status=403)
        game_day = self.get_object()
        player = get_object_or_404(Player, pk=player_pk)
        seat = services.leave_table(game_day, player, operator=request.user)
        return Response(GameDaySeatedPlayerSerializer(seat).data)

    @action(detail=True, methods=['post'], url_path=r'players/(?P<player_pk>\d+)/move-seat')
    def player_move_seat(self, request, pk=None, player_pk=None):
        """
        Relocates a still-seated player to a different numbered seat —
        either into a free one, or swapping with whoever's currently there
        (gaming.services.move_seat handles both). Cashier or Owner only,
        same as seating/leaving — not a physical count or financial action.
        Added 2026-09-17.
        """
        if not IsCashierOrOwner().has_permission(request, self):
            return Response({'detail': 'Only a Cashier or the Owner can do this.'}, status=403)
        game_day = self.get_object()
        player = get_object_or_404(Player, pk=player_pk)
        try:
            seat_number = int(request.data.get('seat_number'))
        except (TypeError, ValueError):
            return Response({'detail': 'seat_number is required.'}, status=400)
        seat = services.move_seat(game_day, player, seat_number, operator=request.user)
        return Response(GameDaySeatedPlayerSerializer(seat).data)

    @action(detail=True, methods=['post'], url_path=r'players/(?P<player_pk>\d+)/rejoin')
    def player_rejoin(self, request, pk=None, player_pk=None):
        """
        Brings a departed player back to the table at an explicitly chosen
        seat — gaming.services.rejoin_at_seat. Cashier or Owner only, same
        as every other seating action. Added 2026-09-22: Issue Chips no
        longer silently revives a departed player (see
        services._ensure_seated's block_departed) — this is the only way
        back now, seat first.
        """
        if not IsCashierOrOwner().has_permission(request, self):
            return Response({'detail': 'Only a Cashier or the Owner can do this.'}, status=403)
        game_day = self.get_object()
        player = get_object_or_404(Player, pk=player_pk)
        try:
            seat_number = int(request.data.get('seat_number'))
        except (TypeError, ValueError):
            return Response({'detail': 'seat_number is required.'}, status=400)
        seat = services.rejoin_at_seat(game_day, player, seat_number, operator=request.user)
        return Response(GameDaySeatedPlayerSerializer(seat).data)


class GameViewSet(mixins.UpdateModelMixin, viewsets.ReadOnlyModelViewSet):
    """
    Read-only — step one of the "Start game-day" flow (added 2026-09-21).
    Owner-managed CRUD is explicitly parked for later; rows are seeded via
    a data migration for now — see PLAN.md's entry.
    """

    queryset = Game.objects.filter(is_active=True).order_by('name')
    serializer_class = GameSerializer
    http_method_names = ['get', 'patch', 'head', 'options']  # PATCH: kind / chip_set only (Owner)

    def get_permissions(self):
        return [IsAuthenticated()] if self.request.method in ('GET', 'HEAD', 'OPTIONS') else [IsOwner()]


class TableViewSet(viewsets.ModelViewSet):
    """
    Reading is step two of the "Start game-day" flow, open to anyone
    logged in. Writing (added 2026-09-23, the "Settings" screen's Tables
    section) is Owner-or-Floor-Manager only, same split as
    StaffMemberViewSet/FloorManagerViewSet — name/game/is_active stay
    locked via TableSerializer's own read_only_fields; every other field
    is the actual editable settings surface. Filterable by ?game=<id>.
    """

    serializer_class = TableSerializer

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [IsAuthenticated()]
        return [IsFloorManagerOrOwner()]

    def get_queryset(self):
        qs = Table.objects.filter(is_active=True).order_by('name')
        game_id = self.request.query_params.get('game')
        if game_id:
            qs = qs.filter(game_id=game_id)
        return qs

    def perform_update(self, serializer):
        table = serializer.save()
        log_activity(
            self.request.user, ActivityLog.Action.TABLE_CHANGED, f'Changed table {table.name}',
            details=dict(self.request.data),
        )


def _settings_payload(settings_obj):
    """Club settings plus the platform's `features` map (read-only; set from the portal)."""
    from django.db import connection

    data = dict(ClubSettingsSerializer(settings_obj).data)
    data['features'] = club_features(connection.tenant) if hasattr(connection.tenant, 'plan') else {}
    return data


class ClubSettingsView(APIView):
    """
    Singleton settings resource (see ClubSettings.load()) — added
    2026-09-23 for the Owner's half of the "Settings" screen (the 5
    require_approval_* toggles + the payout auto-approval threshold).
    Reading is open to every role: the frontend needs these flags to
    decide whether to show the PIN sheet or a plain confirm for each
    gated action, regardless of who's using it. Writing was Owner-only
    until 2026-09-27, when the minimum-player-time/track-away-from-table
    pairs became the first fields on this model a Floor Manager can also
    write — see FLOOR_MANAGER_EDITABLE_FIELDS below; every other field
    (the require_approval_* toggles, payout threshold,
    cashier_can_initiate_payout, ...) stays Owner-only.
    """

    # The only fields a Floor Manager may PATCH — everything else on
    # ClubSettings stays Owner-only. Checked explicitly in patch() below
    # rather than via a second endpoint, matching how TableViewSet already
    # lets a Floor Manager write a subset of Table's own fields.
    FLOOR_MANAGER_EDITABLE_FIELDS = {
        'observe_min_player_time', 'min_player_time_minutes',
        'track_away_from_table', 'away_max_minutes',
    }

    def get_permissions(self):
        if self.request.method == 'GET':
            return [IsAuthenticated()]
        return [IsFloorManagerOrOwner()]

    def get(self, request):
        return Response(_settings_payload(ClubSettings.load()))

    def patch(self, request):
        if request.user.role != StaffUser.Role.OWNER:
            disallowed = set(request.data.keys()) - self.FLOOR_MANAGER_EDITABLE_FIELDS
            if disallowed:
                return Response(
                    {'detail': f'A Floor Manager can only change: {", ".join(sorted(self.FLOOR_MANAGER_EDITABLE_FIELDS))}.'},
                    status=status.HTTP_403_FORBIDDEN,
                )
        serializer = ClubSettingsSerializer(ClubSettings.load(), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        log_activity(
            request.user, ActivityLog.Action.SETTINGS_CHANGED,
            f'Changed club settings: {", ".join(sorted(request.data.keys()))}',
            details=dict(request.data),
        )
        return Response(_settings_payload(serializer.instance))


class ClubBankAccountViewSet(viewsets.ModelViewSet):
    """
    The club's own receiving bank accounts (added 2026-12-12). Read: any
    signed-in staff (the Cashier picks one when recording a Transfer/POS
    payment; inactive ones are hidden from non-Owners). Write: Owner only —
    the web/mobile form resolves the account name through Paystack first,
    same as a player's bank account. Never hard-deleted once used: deleting
    an account that has payments recorded against it deactivates it instead.
    """

    serializer_class = ClubBankAccountSerializer

    def get_queryset(self):
        qs = ClubBankAccount.objects.all()
        if getattr(self.request.user, 'role', None) != StaffUser.Role.OWNER:
            qs = qs.filter(is_active=True)
        return qs

    def get_permissions(self):
        if self.action in ('list', 'retrieve'):
            return [IsAuthenticated(), RequiresFeature('club_banks')()]
        return [IsOwner(), RequiresFeature('club_banks')()]

    def _log(self, verb, account):
        log_activity(
            self.request.user, ActivityLog.Action.CLUB_BANK_ACCOUNT_CHANGED,
            f'{verb} club bank account {account.bank_name} {account.account_number}',
        )

    def perform_create(self, serializer):
        self._log('Added', serializer.save())

    def perform_update(self, serializer):
        self._log('Updated', serializer.save())

    def perform_destroy(self, instance):
        if instance.payments.exists():
            instance.is_active = False
            instance.save(update_fields=['is_active'])
            self._log('Deactivated', instance)
        else:
            self._log('Removed', instance)
            instance.delete()


class ConversionRateViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ConversionRate.objects.all().order_by('-created_at')
    serializer_class = ConversionRateSerializer
    permission_classes = [IsAuthenticated]

    @action(detail=False, methods=['post'])
    def set_rate(self, request):
        """Owner or a Floor Manager PIN — Cashier/Accountant cannot set this alone."""
        serializer = SetConversionRateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        rate = services.set_conversion_rate(
            currency=data['currency'], rate_to_naira=data['rate_to_naira'], operator=request.user,
            game_day=data.get('game_day'), floor_manager_id=data.get('floor_manager_id'),
            floor_manager_pin=data.get('floor_manager_pin'),
            owner_id=data.get('owner_id'), owner_pin=data.get('owner_pin'),
        )
        return Response(ConversionRateSerializer(rate).data, status=status.HTTP_201_CREATED)


class TransactionViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """
    Transactions are never edited directly — only recorded, voided, or (for a
    payout) approved. See gaming.services for the authorization rules each
    action below delegates to.
    """

    # select_related('recorded_by') — recorded_by_name (the "Auto-<Cashier
    # Name>" badge, added 2026-09-25) would otherwise be an N+1 query per row.
    queryset = Transaction.objects.all().select_related('recorded_by').order_by('-created_at')
    serializer_class = TransactionSerializer
    permission_classes = [IsAuthenticated]

    def create(self, request, *args, **kwargs):
        serializer = RecordTransactionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        txn_type = data['type']

        if txn_type == Transaction.Type.PAYOUT:
            return Response(
                {'detail': 'Use the payout action to initiate a payout.'}, status=status.HTTP_400_BAD_REQUEST,
            )
        if txn_type in OWNER_ONLY_TRANSACTION_TYPES and request.user.role != StaffUser.Role.OWNER:
            return Response(
                {'detail': 'Only the Owner can record this transaction type.'}, status=status.HTTP_403_FORBIDDEN,
            )

        if (
            data.get('game_day') is None
            and txn_type in (
                Transaction.Type.PAYMENT_CASH, Transaction.Type.PAYMENT_TRANSFER, Transaction.Type.PAYMENT_POS,
            )
            and request.user.role != StaffUser.Role.OWNER
        ):
            return Response(
                {'detail': 'Only the Owner can record a payment outside a game-day.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        txn = services.record_transaction(
            type=txn_type, amount=data['amount'], recorded_by=request.user,
            game_day=data.get('game_day'), player=data.get('player'), notes=data.get('notes', ''),
            currency=data.get('currency', 'NGN'), conversion_rate=data.get('conversion_rate'),
            floor_manager_id=data.get('floor_manager_id'), floor_manager_pin=data.get('floor_manager_pin'),
            tip_category=data.get('tip_category'), masseuse=data.get('masseuse'),
            received_into=data.get('received_into'),
        )
        return Response(TransactionSerializer(txn).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def void(self, request, pk=None):
        """Cashier can void their own same-day entry; Owner can void anything."""
        txn = self.get_object()
        serializer = VoidTransactionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        txn = services.void_transaction(txn, request.user, serializer.validated_data['reason'])
        return Response(TransactionSerializer(txn).data)

    @action(detail=False, methods=['post'])
    def payout(self, request):
        """
        Cashier initiates. Lands PENDING_APPROVAL until the Owner approves it,
        UNLESS the amount actually payable — after both the game-day-winnings
        cap and netting against any prior outstanding balance — clears
        ClubSettings.payout_auto_approve_threshold, in which case it's
        already APPROVED (or TRANSFER_FAILED) by the time this returns. See
        services.initiate_payout.
        """
        serializer = InitiatePayoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        txn = services.initiate_payout(
            data['player'], data['amount'], request.user, game_day=data.get('game_day'),
        )
        return Response(TransactionSerializer(txn).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'], url_path='direct-payout')
    def direct_payout(self, request):
        """
        Owner-only: pay out (up to) a player's lifetime outstanding balance
        from the Players page, with no game-day involved — see
        services.initiate_direct_payout. Same manual-role-check style as
        create()'s OWNER_ONLY_TRANSACTION_TYPES gate above, not a separate
        permission class, since this ViewSet mixes per-action permissions.
        """
        if request.user.role != StaffUser.Role.OWNER:
            return Response({'detail': 'Only the Owner can initiate a payout this way.'}, status=status.HTTP_403_FORBIDDEN)
        serializer = InitiateDirectPayoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        txn = services.initiate_direct_payout(data['player'], data['amount'], request.user)
        return Response(TransactionSerializer(txn).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        """Every payout requires Owner approval, no threshold exemption."""
        txn = self.get_object()
        txn = services.approve_payout(txn, request.user)
        return Response(TransactionSerializer(txn).data)

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        """Owner declines a pending/failed payout — see services.reject_payout."""
        txn = self.get_object()
        serializer = VoidTransactionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        txn = services.reject_payout(txn, request.user, serializer.validated_data['reason'])
        return Response(TransactionSerializer(txn).data)

    @action(detail=False, methods=['get'], url_path='pending-payouts-count')
    def pending_payouts_count(self, request):
        """
        Owner-only — feeds the "Payout requests" sidebar tab's superscript
        badge (AppShell.vue, added 2026-09-25). Same PENDING_APPROVAL/
        TRANSFER_FAILED pair PayoutsView.vue's own `pending` computed
        already treats as "needs the Owner's attention."
        """
        if request.user.role != StaffUser.Role.OWNER:
            return Response({'detail': 'Owner only.'}, status=status.HTTP_403_FORBIDDEN)
        count = Transaction.objects.filter(
            type=Transaction.Type.PAYOUT,
            status__in=[Transaction.Status.PENDING_APPROVAL, Transaction.Status.TRANSFER_FAILED],
        ).count()
        return Response({'count': count})

    @action(detail=False, methods=['get'], url_path='deal-history')
    def deal_history(self, request):
        """
        DealTypePickerView.vue's per-player "Deal history" section — see
        selectors.player_deal_history. Owner-only, same as every other Deal
        action (DealFixedView/DealTransferView/DealProfitSplitView).
        """
        if request.user.role != StaffUser.Role.OWNER:
            return Response({'detail': 'Owner only.'}, status=status.HTTP_403_FORBIDDEN)
        player_id = request.query_params.get('player')
        if not player_id:
            return Response({'detail': 'player is required.'}, status=status.HTTP_400_BAD_REQUEST)
        player = get_object_or_404(Player, pk=player_id)
        rows = selectors.player_deal_history(player)
        return Response(LedgerEntrySerializer(rows, many=True).data)


class OutstandingLedgerView(APIView):
    """
    Owner/Accountant only (as of 2026-09-13) — spans past game-days, and a
    Cashier sees no cross-game-day history at all. See CONCEPT.md's "Cashier
    player-history visibility."
    """

    permission_classes = [IsOwnerOrAccountant]

    def get(self, request):
        player_id = request.query_params.get('player')
        player = get_object_or_404(Player, pk=player_id) if player_id else None
        rows = selectors.outstanding_ledger(player=player)
        return Response(LedgerEntrySerializer(rows, many=True).data)


class MainAccountLedgerView(APIView):
    """Owner-only — Accountant does not get Main account visibility (see CONCEPT.md)."""

    permission_classes = [IsOwner]

    def get(self, request):
        rows = selectors.main_account_ledger()
        return Response(LedgerEntrySerializer(rows, many=True).data)


class DealTransferView(APIView):
    """
    "Deals" Transfer — Owner-only, added 2026-09-20. See
    gaming.services.record_deal_transfer for the validation and the
    linked-pair Transaction rows this creates.
    """

    permission_classes = [IsOwner, RequiresFeature('deals')]

    def post(self, request):
        serializer = DealTransferSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        out_txn, in_txn = services.record_deal_transfer(
            data['source_player'], data['destination_player'], data['amount'], data['reason'], request.user,
        )
        return Response(
            {'out': TransactionSerializer(out_txn).data, 'in': TransactionSerializer(in_txn).data},
            status=status.HTTP_201_CREATED,
        )


class ActiveProfitSplitArrangementsView(APIView):
    """
    Every currently-active arrangement, club-wide — added 2026-09-23 for the
    (since-retired) standalone Deals player list's "Stake/Profit split
    active" badge, now the Players table's own "Deal" icon column
    (RosterListView.vue, 2026-09-25). Mirrors the mobile app's own
    getActiveProfitSplitPlayerIds, computed there from its local deal log
    instead. One query instead of an N+1 PlayerProfitSplitStatusView call
    per player in the roster.

    Read-only, so Owner-or-Accountant (broadened from Owner-only
    2026-09-25) — the Players page is shared, and this is purely
    informational there, not the Deal action itself (still Owner-only).
    """

    permission_classes = [IsOwnerOrAccountant, RequiresFeature('deals')]

    def get(self, request):
        arrangements = list(ProfitSplitArrangement.objects.filter(is_active=True))
        data = ProfitSplitArrangementSerializer(arrangements, many=True).data
        # Each deal's result (stake covered vs payout cuts taken), for the mobile Deals list's
        # profit indicator, in one grouped query. What it counts is the Owner's choice
        # (ClubSettings.deals_list_scope): the present deal only (default), or every deal the
        # player has ever had.
        if ClubSettings.load().deals_list_scope == ClubSettings.DealsListScope.LIFETIME:
            by_player = selectors.profit_split_results_by_player([a.player_id for a in arrangements])
            return Response([{**row, **by_player[row['player']]} for row in data])
        results = selectors.profit_split_results([a.id for a in arrangements])
        return Response([{**row, **results[row['id']]} for row in data])


class ProfitSplitArrangementView(APIView):
    """
    "Deals" Profit Split — Owner-only, added 2026-09-20. Creating one
    automatically deactivates any previous active arrangement for that
    player — see gaming.services.create_profit_split_arrangement.
    """

    permission_classes = [IsOwner, RequiresFeature('deals')]

    def post(self, request):
        serializer = CreateProfitSplitArrangementSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        arrangement = services.create_profit_split_arrangement(operator=request.user, **serializer.validated_data)
        return Response(ProfitSplitArrangementSerializer(arrangement).data, status=status.HTTP_201_CREATED)


class PlayerProfitSplitStatusView(APIView):
    """The player's current active arrangement plus its live cumulative figures — Owner-only."""

    permission_classes = [IsOwner, RequiresFeature('deals')]

    def get(self, request, player_pk):
        player = get_object_or_404(Player, pk=player_pk)
        arrangement = (
            ProfitSplitArrangement.objects.filter(player=player, is_active=True).order_by('-created_at').first()
        )
        if arrangement is None:
            return Response(None)
        status_data = selectors.profit_split_status(arrangement)
        return Response(ProfitSplitStatusSerializer({'arrangement': arrangement, **status_data}).data)


class ProfitSplitArrangementStatusView(APIView):
    """
    Same figures as PlayerProfitSplitStatusView, keyed by the
    arrangement's own id rather than a player — works for a past
    (no-longer-active) arrangement too, which that view deliberately won't
    return (it only ever looks up a player's CURRENT active one). Added
    2026-10-02 for the Deals ledger page's "click Deal ID -> summary
    pop-up" (views/accountant/LedgersDealsView.vue) — a ledger row may
    reference an arrangement that's since been replaced or ended.
    """

    permission_classes = [IsOwner, RequiresFeature('deals')]

    def get(self, request, pk):
        arrangement = get_object_or_404(ProfitSplitArrangement, pk=pk)
        status_data = selectors.profit_split_status(arrangement)
        return Response(ProfitSplitStatusSerializer({'arrangement': arrangement, **status_data}).data)


class DeactivateProfitSplitArrangementView(APIView):
    """Owner-only — ends an arrangement early. See gaming.services.deactivate_profit_split_arrangement."""

    permission_classes = [IsOwner, RequiresFeature('deals')]

    def post(self, request, pk):
        arrangement = get_object_or_404(ProfitSplitArrangement, pk=pk)
        arrangement = services.deactivate_profit_split_arrangement(arrangement, request.user)
        return Response(ProfitSplitArrangementSerializer(arrangement).data)


class DealsLedgerView(APIView):
    """
    Owner-only Ledgers -> Deals page (added 2026-10-02) — the summary half,
    one row per game-day with any Profit Split activity. See
    gaming.selectors.deals_ledger_summary.
    """

    permission_classes = [IsOwner, RequiresFeature('deals')]

    def get(self, request):
        rows = selectors.deals_ledger_summary()
        return Response(DealsLedgerSummaryRowSerializer(rows, many=True).data)


class DealsLedgerDetailView(APIView):
    """
    The detail half of the page above — one row per player/arrangement for
    one game-day, shown when that game-day's summary row is clicked. See
    gaming.selectors.deals_ledger_detail.
    """

    permission_classes = [IsOwner, RequiresFeature('deals')]

    def get(self, request, game_day_id):
        game_day = get_object_or_404(GameDay, pk=game_day_id)
        rows = selectors.deals_ledger_detail(game_day)
        return Response(DealsLedgerDetailRowSerializer(rows, many=True).data)


class DashboardView(APIView):
    """
    Accountant and Owner only. main_account_balance and total_rake_this_month
    are Owner-only within it — the latter replaced outstanding_chips on the
    Owner Dashboard's stat grid (2026-09-23); Accountant's own dashboard still
    gets outstanding_chips, unchanged.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        if request.user.role not in {StaffUser.Role.ACCOUNTANT, StaffUser.Role.OWNER}:
            return Response({'detail': 'Not permitted.'}, status=status.HTTP_403_FORBIDDEN)
        total_debt, total_credit, debtor_count, creditor_count = selectors.dashboard_totals()
        data = {
            'total_outstanding_from_players': total_debt,
            'total_outstanding_to_players': total_credit,
            'debtor_count': debtor_count,
            'creditor_count': creditor_count,
        }
        if request.user.role == StaffUser.Role.OWNER:
            data['main_account_balance'] = selectors.main_account_balance()
            data['total_rake_this_month'] = selectors.total_rake_this_month()
            # Added 2026-10-02, replacing the "—" placeholder — this
            # calendar month's net SPA In minus SPA Out, club-wide. See
            # selectors.dashboard_deals_roi's own docstring for why this is
            # the opposite sign from the Deals ledger page's own Net column.
            data['deals_roi_this_month'] = selectors.dashboard_deals_roi()
        else:
            data['outstanding_chips'] = selectors.outstanding_chips_total()
        return Response(data)
