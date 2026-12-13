from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.utils import timezone
from rest_framework import status

from lpc_backend.testing import APITestCase, TestCase

from accounts.models import AccountCode, FloorManager, Player, PlayerBankAccount, StaffMember, StaffUser

from . import selectors, services
from .activity import log_activity
from .exceptions import AuthorizationError, InvalidStateError, TableFullError
from .models import (
    ClubBankAccount,
    ActivityLog,
    ClubSettings,
    ConversionRate,
    Game,
    GameDay,
    GameDayPlayer,
    ProfitSplitArrangement,
    Table,
    Transaction,
)


def _disable_payout_auto_approval():
    """
    A negative threshold `amount <= threshold` can never satisfy (even a
    ₦0 payout) — used by tests written before ClubSettings.
    payout_auto_approve_threshold existed (default ₦500,000), whose own
    intent is "stays PENDING_APPROVAL until an Owner acts," not the new
    threshold feature itself (see PayoutAutoApprovalThresholdTests for that).
    """
    obj = ClubSettings.load()
    obj.payout_auto_approve_threshold = Decimal('-1')
    obj.save(update_fields=['payout_auto_approve_threshold'])


def _open_and_assign(cashier, *args, **kwargs):
    """Open a game-day and put the cashier on it (older fixtures leave earlier game-days open while the cashier moves on)."""
    previous = selectors.assigned_game_day(cashier)
    if previous is not None:  # the cashier moved on; treat the earlier game as finished
        GameDay.objects.filter(pk=previous.pk).update(status=GameDay.Status.CLOSED, ended_at=timezone.now())
    game_day = services.open_game_day(*args, **kwargs)
    services.assign_cashier_to_game_day(cashier, game_day)
    return game_day


class LedgerMathTests(TestCase):
    """Replays the worked example from CONCEPT.md's Game-day ledger table and
    checks the computed running balance matches it line for line."""

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier', password='x', role=StaffUser.Role.CASHIER)
        self.game_day = GameDay.objects.create(number=12, started_at=timezone.now(), opened_by=self.owner)
        self.marco = Player.objects.create(account_code='WWI 7', display_name='Marco')
        self.moses = Player.objects.create(account_code='WWI 12', display_name='Moses')
        self.mary = Player.objects.create(account_code='WWI 6', display_name='Mary')
        self.martin = Player.objects.create(account_code='WWI 9', display_name='Martin')
        self.mama = Player.objects.create(account_code='WWI 27', display_name='Mama')
        self.musa = Player.objects.create(account_code='WWI 2', display_name='Musa')
        self.mike = Player.objects.create(account_code='WWI 5', display_name='Mike')
        self._seq = 0
        self._base = timezone.now()

    def _txn(self, player, type_, amount, channel):
        # Force strictly increasing created_at so ordering is deterministic in the test,
        # independent of real wall-clock resolution.
        self._seq += 1
        txn = Transaction.objects.create(
            game_day=self.game_day, player=player, type=type_, amount=Decimal(amount),
            channel=channel, recorded_by=self.cashier,
        )
        Transaction.objects.filter(pk=txn.pk).update(created_at=self._base + timedelta(seconds=self._seq))
        return txn

    def test_game_day_ledger_matches_worked_example(self):
        T, C = Transaction.Type, Transaction.Channel
        self._txn(self.marco, T.CHIPS_OUT, 500000, C.CASHIER)
        self._txn(self.moses, T.CHIPS_OUT, 1000000, C.CASHIER)
        self._txn(self.mary, T.CHIPS_OUT, 500000, C.CASHIER)
        self._txn(self.martin, T.CHIPS_OUT, 500000, C.CASHIER)
        self._txn(self.mama, T.CHIPS_OUT, 500000, C.CASHIER)
        self._txn(self.musa, T.CHIPS_OUT, 1500000, C.CASHIER)
        self._txn(self.marco, T.PAYMENT_TRANSFER, 700000, C.TRANSFER_DVA)
        self._txn(self.marco, T.CHIPS_OUT, 2000000, C.CASHIER)
        self._txn(self.marco, T.CHIPS_IN, 500000, C.CHIPS)
        self._txn(self.marco, T.PAYMENT_CASH, 100000, C.CASH)
        self._txn(self.musa, T.PAYMENT_CASH, 1000000, C.CASH)
        self._txn(self.mike, T.CHIPS_OUT, 1500000, C.CASHIER)
        self._txn(self.mike, T.PAYMENT_TRANSFER, 1500000, C.TRANSFER_DVA)
        self._txn(self.mary, T.CHIPS_IN, 700000, C.CHIPS)
        self._txn(self.martin, T.PAYMENT_TRANSFER, 500000, C.TRANSFER_DVA)
        self._txn(self.marco, T.PAYMENT_DEAL, 1000000, C.DEAL)

        # Note: the source table in CONCEPT.md has a typo on its last row (-2,900,000
        # where -3,000,000 + 1,000,000 = -2,000,000). Corrected here; see CONCEPT.md.
        expected_balances = [
            -500000, -1500000, -2000000, -2500000, -3000000, -4500000,
            -3800000, -5800000, -5300000, -5200000, -4200000, -5700000,
            -4200000, -3500000, -3000000, -2000000,
        ]
        ledger = list(selectors.game_day_ledger(self.game_day))
        self.assertEqual(len(ledger), len(expected_balances))
        for row, expected in zip(ledger, expected_balances):
            self.assertEqual(row.running_balance, Decimal(expected))

    def test_rake_and_tips_excluded_from_game_day_ledger(self):
        self._txn(self.marco, Transaction.Type.CHIPS_OUT, 500000, Transaction.Channel.CASHIER)
        Transaction.objects.create(
            game_day=self.game_day, player=None, type=Transaction.Type.RAKE, amount=Decimal(1000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        ledger = list(selectors.game_day_ledger(self.game_day))
        self.assertEqual(len(ledger), 1)

    def test_voided_row_stays_in_the_ledger_but_not_the_running_balance(self):
        """
        Found live 2026-09-14: a voided row was silently dropped from every
        ledger listing, contradicting HiFiVoidEntry.dc.html's own text
        ("stays visible in the ledger... for audit — it isn't deleted") and
        HiFiGameDayLedger.dc.html's own mockup (a voided row shown inline,
        struck through). Fixed via _with_running_balance's `contribution`
        annotation — voided rows list, but contribute nothing to the sum.
        """
        self._txn(self.marco, Transaction.Type.CHIPS_OUT, 500000, Transaction.Channel.CASHIER)
        second = self._txn(self.marco, Transaction.Type.PAYMENT_CASH, 100000, Transaction.Channel.CASH)
        second.is_voided = True
        second.save(update_fields=['is_voided'])
        self._txn(self.marco, Transaction.Type.PAYMENT_CASH, 200000, Transaction.Channel.CASH)

        ledger = list(selectors.game_day_ledger(self.game_day))
        self.assertEqual(len(ledger), 3)  # the voided row is still a row

        voided_row = next(row for row in ledger if row.id == second.id)
        self.assertEqual(voided_row.signed_amount, Decimal(100000))  # true amount, for display
        self.assertEqual(voided_row.running_balance, Decimal(-500000))  # unchanged by the voided row

        last_row = ledger[-1]
        self.assertEqual(last_row.running_balance, Decimal(-300000))  # -500000 + 0 (voided) + 200000

    def test_player_balance_is_lifetime_across_game_days(self):
        self._txn(self.marco, Transaction.Type.CHIPS_OUT, 500000, Transaction.Channel.CASHIER)
        Transaction.objects.create(
            game_day=None, player=self.marco, type=Transaction.Type.PAYMENT_CASH, amount=Decimal(200000),
            channel=Transaction.Channel.CASH, recorded_by=self.cashier,
        )
        self.assertEqual(selectors.player_balance(self.marco), Decimal(-300000))

    def test_outstanding_ledger_partitions_by_player(self):
        Transaction.objects.create(
            game_day=None, player=self.moses, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(500000),
            channel=Transaction.Channel.TRANSFER_DVA, recorded_by=self.cashier,
        )
        Transaction.objects.create(
            game_day=None, player=self.mary, type=Transaction.Type.PAYMENT_DEAL, amount=Decimal(200000),
            channel=Transaction.Channel.DEAL, recorded_by=self.owner,
        )
        moses_rows = list(selectors.outstanding_ledger(player=self.moses))
        self.assertEqual(len(moses_rows), 1)
        self.assertEqual(moses_rows[0].running_balance, Decimal(500000))

    def test_activity_feed_partitions_running_balance_by_player_unlike_ledger(self):
        """
        Found live 2026-09-14: the Cashier's 'today's activity' feed showed
        game_day_ledger's CLUB-WIDE running_balance next to an individual
        player's name — reading as their own balance when it wasn't (two
        players' interleaved transactions bleed into each other's total).
        game_day_activity_feed fixes this by partitioning the same window
        function per player, same rows game_day_ledger would return.
        """
        T, C = Transaction.Type, Transaction.Channel
        self._txn(self.marco, T.CHIPS_OUT, 400000, C.CASHIER)
        self._txn(self.moses, T.CHIPS_OUT, 100000, C.CASHIER)
        self._txn(self.marco, T.PAYMENT_CASH, 100000, C.CASH)

        ledger_balances = [row.running_balance for row in selectors.game_day_ledger(self.game_day)]
        # Club-wide cumulative: Moses's chips-out bleeds into what looks like Marco's total.
        self.assertEqual(ledger_balances, [Decimal(-400000), Decimal(-500000), Decimal(-400000)])

        activity = list(selectors.game_day_activity_feed(self.game_day))
        by_player = {(row.player_id, row.type): row.running_balance for row in activity}
        self.assertEqual(by_player[(self.marco.id, T.CHIPS_OUT)], Decimal(-400000))
        self.assertEqual(by_player[(self.moses.id, T.CHIPS_OUT)], Decimal(-100000))  # unaffected by Marco's rows
        self.assertEqual(by_player[(self.marco.id, T.PAYMENT_CASH)], Decimal(-300000))  # Marco's own balance only

    def test_chips_variance_is_positive_when_chips_are_unreturned(self):
        """More chips issued than accounted for by returns/rake/tips this
        game-day — a deficit, taken off-site or simply not yet cashed back in."""
        T, C = Transaction.Type, Transaction.Channel
        self._txn(self.marco, T.CHIPS_OUT, 500000, C.CASHIER)
        self._txn(self.marco, T.CHIPS_IN, 200000, C.CHIPS)
        Transaction.objects.create(
            game_day=self.game_day, player=None, type=T.RAKE, amount=Decimal(50000),
            channel=C.CASHIER, recorded_by=self.cashier,
        )
        data = selectors.game_day_summary_data(self.game_day)
        # 500,000 out - 200,000 in - 50,000 rake - 0 tips = 250,000 unreturned.
        self.assertEqual(data['chips_variance'], Decimal(250000))

    def test_chips_variance_is_negative_when_excess_chips_are_returned(self):
        """More chips returned than were issued this game-day — chips that
        went off-site on an earlier day coming back into play tonight."""
        T, C = Transaction.Type, Transaction.Channel
        self._txn(self.marco, T.CHIPS_OUT, 200000, C.CASHIER)
        self._txn(self.marco, T.CHIPS_IN, 500000, C.CHIPS)
        data = selectors.game_day_summary_data(self.game_day)
        # 200,000 out - 500,000 in = -300,000 — excess, not a deficit.
        self.assertEqual(data['chips_variance'], Decimal(-300000))


class AuthorizationTests(TestCase):
    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier', password='x', role=StaffUser.Role.CASHIER)
        self.cashier2 = StaffUser.objects.create_user(username='cashier2', password='x', role=StaffUser.Role.CASHIER)
        self.accountant = StaffUser.objects.create_user(username='acct', password='x', role=StaffUser.Role.ACCOUNTANT)
        self.fm = FloorManager(name='Floor Boss', created_by=self.owner)
        self.fm.set_pin('4321')
        self.fm.save()

    def _seat_and_leave(self, gd, player):
        """A payout now requires the player to have left the table (2026-09-17) —
        shared setup for every payout test below that isn't specifically testing
        that gate itself."""
        services.seat_player(gd, self.owner, player=player)
        services.leave_table(gd, player, operator=self.cashier)

    # --- game-day open/close ---

    def test_cashier_cannot_open_game_day_alone(self):
        with self.assertRaises(AuthorizationError):
            services.open_game_day(1, timezone.now(), self.cashier)

    def test_owner_can_open_game_day(self):
        gd = services.open_game_day(1, timezone.now(), self.owner)
        self.assertIsNone(gd.opened_by_floor_manager)

    def test_floor_manager_pin_can_open_game_day(self):
        gd = services.open_game_day(
            2, timezone.now(), self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        self.assertEqual(gd.opened_by_floor_manager, self.fm)

    def test_wrong_pin_rejected(self):
        with self.assertRaises(AuthorizationError):
            services.open_game_day(
                3, timezone.now(), self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='0000',
            )

    def test_cashier_alone_cannot_close_game_day(self):
        """Revised 2026-09-22: closing now always requires a Floor Manager
        PIN — the night's final physical reconciliation, witnessed
        independently, same as any other physical-count entry. No more
        Cashier/Owner-alone bypass."""
        gd = services.open_game_day(4, timezone.now(), self.owner)
        with self.assertRaises(AuthorizationError):
            services.close_game_day(gd, self.cashier)

    def test_owner_alone_cannot_close_game_day_either(self):
        """No Owner-login bypass, unlike open_game_day/set_conversion_rate —
        deliberately: an Owner closing solo defeats the point of an
        independent signature."""
        gd = services.open_game_day(41, timezone.now(), self.owner)
        with self.assertRaises(AuthorizationError):
            services.close_game_day(gd, self.owner)

    def test_floor_manager_pin_can_close_game_day(self):
        gd = services.open_game_day(42, timezone.now(), self.owner)
        closed = services.close_game_day(
            gd, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        self.assertEqual(closed.status, GameDay.Status.CLOSED)
        self.assertEqual(closed.closed_by_floor_manager, self.fm)

    def test_accountant_cannot_close_game_day(self):
        gd = services.open_game_day(5, timezone.now(), self.owner)
        with self.assertRaises(AuthorizationError):
            services.close_game_day(gd, self.accountant)

    # --- FX rate ---

    def test_accountant_cannot_set_fx_rate(self):
        with self.assertRaises(AuthorizationError):
            services.set_conversion_rate(ConversionRate.Currency.USD, Decimal('1500'), self.accountant)

    def test_floor_manager_can_set_fx_rate(self):
        rate = services.set_conversion_rate(
            ConversionRate.Currency.USD, Decimal('1500'), self.cashier,
            floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        self.assertEqual(rate.set_by_floor_manager, self.fm)

    # --- void/correction rules ---

    def test_cashier_can_void_own_open_game_day_entry(self):
        gd = services.open_game_day(6, timezone.now(), self.owner)
        player = Player.objects.create(account_code='WWI 1', display_name='Test')
        txn = Transaction.objects.create(
            game_day=gd, player=player, type=Transaction.Type.CHIPS_OUT, amount=Decimal(1000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        services.void_transaction(txn, self.cashier, 'miscount')
        txn.refresh_from_db()
        self.assertTrue(txn.is_voided)

    def test_other_cashier_cannot_void_someone_elses_entry(self):
        gd = services.open_game_day(7, timezone.now(), self.owner)
        player = Player.objects.create(account_code='WWI 2', display_name='Test2')
        txn = Transaction.objects.create(
            game_day=gd, player=player, type=Transaction.Type.CHIPS_OUT, amount=Decimal(1000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        with self.assertRaises(AuthorizationError):
            services.void_transaction(txn, self.cashier2, 'not mine')

    def test_only_owner_can_void_after_close(self):
        gd = services.open_game_day(8, timezone.now(), self.owner)
        player = Player.objects.create(account_code='WWI 3', display_name='Test3')
        txn = Transaction.objects.create(
            game_day=gd, player=player, type=Transaction.Type.CHIPS_OUT, amount=Decimal(1000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        # A matching (raw, same as the CHIPS_OUT above) CHIPS_IN — this test
        # is about void authorization after close, not chip reconciliation,
        # so it needs the close-time gate satisfied, not exercised.
        Transaction.objects.create(
            game_day=gd, player=player, type=Transaction.Type.CHIPS_IN, amount=Decimal(1000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        services.close_game_day(gd, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='4321')
        with self.assertRaises(AuthorizationError):
            services.void_transaction(txn, self.cashier, 'too late')
        services.void_transaction(txn, self.owner, 'owner override')  # should not raise

    # --- closed game-day guard (server-side, independent of any frontend) ---

    def test_cannot_record_transaction_against_closed_game_day(self):
        gd = services.open_game_day(9, timezone.now(), self.owner)
        services.close_game_day(gd, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='4321')
        player = Player.objects.create(account_code='WWI 5', display_name='Test5')
        with self.assertRaises(InvalidStateError):
            services.record_transaction(
                type=Transaction.Type.CHIPS_OUT, amount=Decimal(1000), recorded_by=self.cashier,
                game_day=gd, player=player, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
            )

    def test_cannot_initiate_payout_against_closed_game_day(self):
        gd = services.open_game_day(10, timezone.now(), self.owner)
        services.close_game_day(gd, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='4321')
        player = Player.objects.create(account_code='WWI 6', display_name='Test6')
        with self.assertRaises(InvalidStateError):
            services.initiate_payout(player, Decimal(1000), self.cashier, game_day=gd)

    # --- payout approval ---

    @patch('payments.paystack_client.initiate_transfer', return_value={'transfer_code': 'TRF_test'})
    @patch('payments.paystack_client.create_transfer_recipient', return_value={'recipient_code': 'RCP_test'})
    def test_payout_requires_owner_approval(self, mock_create_recipient, mock_initiate_transfer):
        # Below the default auto-approval threshold — force it off (see
        # PayoutAutoApprovalThresholdTests for that feature's own tests) so
        # this keeps testing manual approval, undisturbed by it.
        _disable_payout_auto_approval()
        gd = services.open_game_day(20, timezone.now(), self.owner)
        player = Player.objects.create(account_code='WWI 4', display_name='Test4')
        PlayerBankAccount.objects.create(
            player=player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Test4', is_default=True,
        )
        self._seat_and_leave(gd, player)
        # Gives the player 50,000 in winnings this game-day — a payout is now
        # capped at what's actually been won tonight, not unlimited.
        Transaction.objects.create(
            game_day=gd, player=player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(50000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        payout = services.initiate_payout(player, Decimal(50000), self.cashier, game_day=gd)
        self.assertEqual(payout.status, Transaction.Status.PENDING_APPROVAL)
        with self.assertRaises(AuthorizationError):
            services.approve_payout(payout, self.cashier)
        services.approve_payout(payout, self.owner)
        payout.refresh_from_db()
        self.assertEqual(payout.status, Transaction.Status.APPROVED)
        self.assertEqual(payout.external_reference, 'TRF_test')

    def test_payout_approval_blocked_by_insufficient_main_account_balance(self):
        """The club's own bank balance can't go negative on a payout — checked
        at approval time (Owner-only visibility), leaves the transaction fully
        untouched (still PENDING_APPROVAL, not TRANSFER_FAILED) so it can be
        retried once funds arrive."""
        _disable_payout_auto_approval()
        gd = services.open_game_day(30, timezone.now(), self.owner)
        player = Player.objects.create(account_code='WWI 16', display_name='Test16')
        PlayerBankAccount.objects.create(
            player=player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Test16', is_default=True,
        )
        self._seat_and_leave(gd, player)
        # The player has won 50,000 (satisfies the player-side cap), but
        # nothing has ever actually deposited into the Main Account — it's
        # still at 0, so a 50,000 payout can't be sent regardless of what
        # the player personally won tonight.
        Transaction.objects.create(
            game_day=gd, player=player, type=Transaction.Type.PAYMENT_DEAL, amount=Decimal(50000),
        )
        payout = services.initiate_payout(player, Decimal(50000), self.cashier, game_day=gd)
        with self.assertRaises(InvalidStateError):
            services.approve_payout(payout, self.owner)
        payout.refresh_from_db()
        self.assertEqual(payout.status, Transaction.Status.PENDING_APPROVAL)
        self.assertIsNone(payout.approved_by)

        # Once real funds land in the Main Account, the same payout approves normally.
        Transaction.objects.create(
            game_day=gd, player=player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(50000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        with patch('payments.paystack_client.create_transfer_recipient', return_value={'recipient_code': 'RCP_x'}), \
             patch('payments.paystack_client.initiate_transfer', return_value={'transfer_code': 'TRF_x'}):
            services.approve_payout(payout, self.owner)
        payout.refresh_from_db()
        self.assertEqual(payout.status, Transaction.Status.APPROVED)

    def test_payout_blocked_while_still_seated(self):
        """Revised 2026-09-17: a player can't cash out while still seated —
        leaving and paying out are independent, but a payout now requires it."""
        gd = services.open_game_day(21, timezone.now(), self.owner)
        player = Player.objects.create(account_code='WWI 8', display_name='Test8')
        PlayerBankAccount.objects.create(
            player=player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Test8', is_default=True,
        )
        services.seat_player(gd, self.owner, player=player)  # seated, but never left
        Transaction.objects.create(
            game_day=gd, player=player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(50000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        with self.assertRaises(InvalidStateError):
            services.initiate_payout(player, Decimal(50000), self.cashier, game_day=gd)

    def test_payout_request_blocked_without_bank_account(self):
        """Revised 2026-09-17: the bank-account gate is now enforced at
        REQUEST time, not just discovered later at approval as TRANSFER_FAILED."""
        gd = services.open_game_day(28, timezone.now(), self.owner)
        player = Player.objects.create(account_code='WWI 14', display_name='Test14')
        self._seat_and_leave(gd, player)  # left the table, but still no bank account on file
        Transaction.objects.create(
            game_day=gd, player=player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(50000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        with self.assertRaises(InvalidStateError):
            services.initiate_payout(player, Decimal(50000), self.cashier, game_day=gd)

    def test_payout_approval_fails_if_bank_account_removed_after_request(self):
        """The approval-time check stays too, as defense in depth — e.g. the
        bank account is removed between request and approval."""
        gd = services.open_game_day(29, timezone.now(), self.owner)
        player = Player.objects.create(account_code='WWI 15', display_name='Test15')
        bank = PlayerBankAccount.objects.create(
            player=player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Test15', is_default=True,
        )
        self._seat_and_leave(gd, player)
        Transaction.objects.create(
            game_day=gd, player=player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(50000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        payout = services.initiate_payout(player, Decimal(50000), self.cashier, game_day=gd)
        bank.delete()
        services.approve_payout(payout, self.owner)
        payout.refresh_from_db()
        self.assertEqual(payout.status, Transaction.Status.TRANSFER_FAILED)

    def test_payout_capped_at_game_day_winnings(self):
        """A payout can't exceed what the player has actually won this game-day."""
        gd = services.open_game_day(22, timezone.now(), self.owner)
        player = Player.objects.create(account_code='WWI 9', display_name='Test9')
        PlayerBankAccount.objects.create(
            player=player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Test9', is_default=True,
        )
        self._seat_and_leave(gd, player)
        Transaction.objects.create(
            game_day=gd, player=player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(10000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        with self.assertRaises(InvalidStateError):
            services.initiate_payout(player, Decimal(10001), self.cashier, game_day=gd)

    def test_payout_requires_an_open_game_day(self):
        player = Player.objects.create(account_code='WWI 10', display_name='Test10')
        with self.assertRaises(InvalidStateError):
            services.initiate_payout(player, Decimal(1000), self.cashier)

    # --- payout rejection ---

    def test_owner_can_reject_a_pending_payout(self):
        gd = services.open_game_day(24, timezone.now(), self.owner)
        player = Player.objects.create(account_code='WWI 11', display_name='Test11')
        PlayerBankAccount.objects.create(
            player=player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Test11', is_default=True,
        )
        self._seat_and_leave(gd, player)
        Transaction.objects.create(
            game_day=gd, player=player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(50000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        payout = services.initiate_payout(player, Decimal(50000), self.cashier, game_day=gd)
        # A pending payout already counts against the player's balance.
        self.assertEqual(selectors.player_game_day_balance(player, gd), Decimal(0))
        rejected = services.reject_payout(payout, self.owner, 'Player never actually requested this.')
        self.assertEqual(rejected.status, Transaction.Status.REJECTED)
        self.assertTrue(rejected.is_voided)
        self.assertEqual(rejected.void_reason, 'Player never actually requested this.')
        # Rejecting must drop it back out of the player's balance — it never happened.
        self.assertEqual(selectors.player_game_day_balance(player, gd), Decimal(50000))

    def test_cashier_cannot_reject_a_payout(self):
        gd = services.open_game_day(25, timezone.now(), self.owner)
        player = Player.objects.create(account_code='WWI 12', display_name='Test12')
        PlayerBankAccount.objects.create(
            player=player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Test12', is_default=True,
        )
        self._seat_and_leave(gd, player)
        payout = services.initiate_payout(player, Decimal(0), self.cashier, game_day=gd)
        with self.assertRaises(AuthorizationError):
            services.reject_payout(payout, self.cashier, 'No.')

    def test_cannot_reject_an_already_approved_payout(self):
        gd = services.open_game_day(26, timezone.now(), self.owner)
        player = Player.objects.create(account_code='WWI 13', display_name='Test13')
        PlayerBankAccount.objects.create(
            player=player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Test13', is_default=True,
        )
        self._seat_and_leave(gd, player)
        payout = services.initiate_payout(player, Decimal(0), self.cashier, game_day=gd)
        payout.status = Transaction.Status.APPROVED
        payout.save(update_fields=['status'])
        with self.assertRaises(InvalidStateError):
            services.reject_payout(payout, self.owner, 'Too late.')


class GameDayAndTransactionAPITests(APITestCase):
    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier', password='x', role=StaffUser.Role.CASHIER)
        self.accountant = StaffUser.objects.create_user(
            username='accountant', password='x', role=StaffUser.Role.ACCOUNTANT,
        )
        self.fm = FloorManager(name='Floor Boss', created_by=self.owner)
        self.fm.set_pin('4321')
        self.fm.save()
        self.player = Player.objects.create(account_code='WWI 1', display_name='Test Player')

    def test_cashier_cannot_open_game_day_via_api(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/game-days/open/', {'number': 1})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_owner_can_open_but_cashier_alone_cannot_close_via_api(self):
        """Revised 2026-09-22: closing always requires a Floor Manager PIN
        now — see services.close_game_day."""
        self.client.force_authenticate(self.owner)
        open_response = self.client.post('/api/game-days/open/', {'number': 2})
        self.assertEqual(open_response.status_code, status.HTTP_201_CREATED)
        game_day_id = open_response.data['id']

        self.client.force_authenticate(self.cashier)
        close_response = self.client.post(f'/api/game-days/{game_day_id}/close/', {})
        self.assertEqual(close_response.status_code, status.HTTP_403_FORBIDDEN)

        close_response = self.client.post(f'/api/game-days/{game_day_id}/close/', {
            'floor_manager_id': self.fm.pk, 'floor_manager_pin': '4321',
        })
        self.assertEqual(close_response.status_code, status.HTTP_200_OK)
        self.assertEqual(close_response.data['status'], GameDay.Status.CLOSED)

    def test_close_preview_does_not_close_and_matches_the_real_close(self):
        gd = services.open_game_day(41, timezone.now(), self.owner)
        Transaction.objects.create(
            game_day=gd, player=self.player, type=Transaction.Type.CHIPS_OUT, amount=Decimal(200000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        # Matching CHIPS_IN — this test is about the preview/close data
        # matching each other, not chip reconciliation; needs the close-time
        # gate satisfied rather than exercised. See close_blocked_reason.
        Transaction.objects.create(
            game_day=gd, player=self.player, type=Transaction.Type.CHIPS_IN, amount=Decimal(200000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        self.client.force_authenticate(self.cashier)

        preview = self.client.get(f'/api/game-days/{gd.id}/close-preview/')
        self.assertEqual(preview.status_code, status.HTTP_200_OK)
        self.assertEqual(Decimal(str(preview.data['chips_out_total'])), Decimal(200000))
        self.assertIn('num_players_seated', preview.data)
        self.assertIn('outstanding_chips_after_close', preview.data)
        self.assertEqual(preview.data['active_players_count'], 0)
        self.assertIsNone(preview.data['close_blocked_reason'])

        gd.refresh_from_db()
        self.assertEqual(gd.status, GameDay.Status.OPEN)  # preview must not close it
        self.assertFalse(hasattr(gd, 'summary'))

        close_response = self.client.post(f'/api/game-days/{gd.id}/close/', {
            'floor_manager_id': self.fm.pk, 'floor_manager_pin': '4321',
        })
        self.assertEqual(close_response.data['summary']['chips_out_total'], preview.data['chips_out_total'])

    def test_cannot_close_while_a_player_is_still_active(self):
        gd = services.open_game_day(43, timezone.now(), self.owner)
        services.seat_player(gd, self.owner, player=self.player)
        self.assertIn('still at the table', services.close_blocked_reason(gd))
        with self.assertRaises(InvalidStateError):
            services.close_game_day(gd, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='4321')

    def test_chips_shortfall_does_not_hard_block_but_requires_a_reason(self):
        """Revised 2026-09-22: a chip discrepancy doesn't block closing
        outright any more (a player may genuinely have walked off with
        chips) — it must be ACKNOWLEDGED instead. close_blocked_reason
        (the hard block) stays None; game_day_chip_discrepancy reports the
        gap; closing without a reason still raises."""
        gd = services.open_game_day(44, timezone.now(), self.owner)
        services.seat_player(gd, self.owner, player=self.player)
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(500000), recorded_by=self.cashier,
            game_day=gd, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        services.leave_table(gd, self.player, operator=self.cashier)  # left owing chips
        self.assertIsNone(services.close_blocked_reason(gd))  # not a hard block
        discrepancy = services.game_day_chip_discrepancy(gd)
        self.assertEqual(discrepancy['direction'], 'short')
        self.assertEqual(discrepancy['amount'], Decimal(500000))
        with self.assertRaises(InvalidStateError):
            services.close_game_day(
                gd, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
            )  # no discrepancy_reason

    def test_chips_shortfall_closes_with_a_reason_and_fm_signoff(self):
        gd = services.open_game_day(47, timezone.now(), self.owner)
        services.seat_player(gd, self.owner, player=self.player)
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(500000), recorded_by=self.cashier,
            game_day=gd, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        services.leave_table(gd, self.player, operator=self.cashier)
        closed = services.close_game_day(
            gd, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
            discrepancy_reason='Player left with chips, refused to return them.',
        )
        self.assertEqual(closed.status, GameDay.Status.CLOSED)
        self.assertEqual(
            closed.summary.chip_discrepancy_reason, 'Player left with chips, refused to return them.',
        )

    def test_chips_shortfall_closes_with_a_reason_and_owner_signoff_no_fm(self):
        """The sign-off is Owner-OR-Floor-Manager for a discrepancy
        specifically — wider than the Floor-Manager-only baseline."""
        gd = services.open_game_day(48, timezone.now(), self.owner)
        services.seat_player(gd, self.owner, player=self.player)
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(500000), recorded_by=self.cashier,
            game_day=gd, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        services.leave_table(gd, self.player, operator=self.cashier)
        closed = services.close_game_day(
            gd, self.owner, discrepancy_reason='Owner personally witnessed the count.',
        )
        self.assertEqual(closed.status, GameDay.Status.CLOSED)

    def test_chips_excess_also_requires_acknowledgement(self):
        """The other direction — more came back than makes sense once
        rake/tips are accounted for (see game_day_chip_discrepancy) — same
        acknowledge-and-sign-off path, not a separate mechanism."""
        gd = services.open_game_day(49, timezone.now(), self.owner)
        winner = Player.objects.create(account_code='WWI 64', display_name='Excess Winner')
        services.seat_player(gd, self.owner, player=winner)
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(100000), recorded_by=self.cashier,
            game_day=gd, player=winner, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        # A void of the CHIPS_OUT after a matching CHIPS_IN already posted —
        # one realistic way an excess shows up in practice (the earlier
        # per-transaction CHIPS_IN check in record_transaction blocks
        # over-returning at RECORD time, but can't see a later void).
        services.record_transaction(
            type=Transaction.Type.CHIPS_IN, amount=Decimal(100000), recorded_by=self.cashier,
            game_day=gd, player=winner, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        chips_out_txn = Transaction.objects.get(game_day=gd, player=winner, type=Transaction.Type.CHIPS_OUT)
        services.void_transaction(chips_out_txn, self.owner, 'test-induced excess')
        services.leave_table(gd, winner, operator=self.cashier)

        discrepancy = services.game_day_chip_discrepancy(gd)
        self.assertEqual(discrepancy['direction'], 'excess')
        with self.assertRaises(InvalidStateError):
            services.close_game_day(gd, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='4321')
        closed = services.close_game_day(
            gd, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
            discrepancy_reason='Voided a chips-out after the return already posted.',
        )
        self.assertEqual(closed.status, GameDay.Status.CLOSED)

    def test_rake_and_tips_are_not_a_discrepancy(self):
        """Rake/tips are chips that legitimately never come back as a
        CHIPS_IN — game_day_chip_discrepancy must not flag a perfectly
        normal night just because rake was taken."""
        gd = services.open_game_day(51, timezone.now(), self.owner)
        services.seat_player(gd, self.owner, player=self.player)
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(500000), recorded_by=self.cashier,
            game_day=gd, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        services.record_transaction(
            type=Transaction.Type.CHIPS_IN, amount=Decimal(480000), recorded_by=self.cashier,
            game_day=gd, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        services.record_transaction(
            type=Transaction.Type.RAKE, amount=Decimal(20000), recorded_by=self.cashier,
            game_day=gd, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        services.leave_table(gd, self.player, operator=self.cashier)
        self.assertIsNone(services.game_day_chip_discrepancy(gd))  # 500,000 - 480,000 - 20,000 rake = 0
        closed = services.close_game_day(gd, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='4321')
        self.assertEqual(closed.status, GameDay.Status.CLOSED)

    def test_can_close_once_everyone_has_left_and_chips_reconcile(self):
        gd = services.open_game_day(45, timezone.now(), self.owner)
        services.seat_player(gd, self.owner, player=self.player)
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(500000), recorded_by=self.cashier,
            game_day=gd, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        services.record_transaction(
            type=Transaction.Type.CHIPS_IN, amount=Decimal(500000), recorded_by=self.cashier,
            game_day=gd, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        services.leave_table(gd, self.player, operator=self.cashier)
        self.assertIsNone(services.close_blocked_reason(gd))
        closed = services.close_game_day(gd, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='4321')
        self.assertEqual(closed.status, GameDay.Status.CLOSED)

    def test_a_player_owing_money_but_having_returned_chips_does_not_block_close(self):
        """The gate is about the PHYSICAL chip count game-day-wide, not
        money owed by any one player — someone who lost chips at the table
        to another player returns everything they still HAVE (which is
        less than they took out) and still owes the club cash, carried to
        the Outstanding ledger; the club's total chip count still
        reconciles because the winner returns correspondingly more."""
        gd = services.open_game_day(46, timezone.now(), self.owner)
        winner = Player.objects.create(account_code='WWI 62', display_name='Winner')
        services.seat_player(gd, self.owner, player=self.player)
        services.seat_player(gd, self.owner, player=winner)
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(500000), recorded_by=self.cashier,
            game_day=gd, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(100000), recorded_by=self.cashier,
            game_day=gd, player=winner, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        # self.player only has 300,000 left to hand back (lost 200,000 at
        # the table) — that's their FULL physical return, not a partial one.
        services.record_transaction(
            type=Transaction.Type.CHIPS_IN, amount=Decimal(300000), recorded_by=self.cashier,
            game_day=gd, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        # winner cashes out with their winnings — the club's total still
        # reconciles (600,000 out, 600,000 in) even though self.player
        # personally still owes 200,000.
        services.record_transaction(
            type=Transaction.Type.CHIPS_IN, amount=Decimal(300000), recorded_by=self.cashier,
            game_day=gd, player=winner, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        services.leave_table(gd, self.player, operator=self.cashier)
        services.leave_table(gd, winner, operator=self.cashier)
        self.assertEqual(selectors.player_game_day_balance(self.player, gd), Decimal(-200000))
        self.assertIsNone(services.close_blocked_reason(gd))

    def test_current_game_day_endpoint(self):
        self.client.force_authenticate(self.cashier)
        self.assertIsNone(self.client.get('/api/game-days/current/').data)

        self.client.force_authenticate(self.owner)
        opened = self.client.post('/api/game-days/open/', {'number': 40}).data

        # A Cashier picks their game, even when it is the only one open (2026-12-13).
        self.client.force_authenticate(self.cashier)
        self.assertIsNone(self.client.get('/api/game-days/current/').data)
        self.client.post(f"/api/game-days/{opened['id']}/work-here/")
        current = self.client.get('/api/game-days/current/').data
        self.assertEqual(current['id'], opened['id'])

    def test_activity_endpoint_returns_per_player_running_balance(self):
        """GET /activity/ (not /ledger/) is what the Cashier's live feed uses —
        see the 2026-09-14 fix in gaming.selectors.game_day_activity_feed."""
        game_day = services.open_game_day(50, timezone.now(), self.owner)
        other_player = Player.objects.create(account_code='WWI 2', display_name='Other Player')
        self.client.force_authenticate(self.cashier)
        self.client.post('/api/transactions/', {
            'game_day': game_day.id, 'player': self.player.id, 'type': Transaction.Type.CHIPS_OUT,
            'amount': '400000', 'floor_manager_id': self.fm.pk, 'floor_manager_pin': '4321',
        })
        self.client.post('/api/transactions/', {
            'game_day': game_day.id, 'player': other_player.id, 'type': Transaction.Type.CHIPS_OUT,
            'amount': '100000', 'floor_manager_id': self.fm.pk, 'floor_manager_pin': '4321',
        })
        self.client.post('/api/transactions/', {
            'game_day': game_day.id, 'player': self.player.id, 'type': Transaction.Type.PAYMENT_CASH,
            'amount': '100000', 'floor_manager_id': self.fm.pk, 'floor_manager_pin': '4321',
        })

        response = self.client.get(f'/api/game-days/{game_day.id}/activity/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        rows_by_type = {(row['player'], row['type']): row for row in response.data}
        self.assertEqual(
            Decimal(rows_by_type[(other_player.id, 'CHIPS_OUT')]['running_balance']), Decimal(-100000),
        )
        self.assertEqual(
            Decimal(rows_by_type[(self.player.id, 'PAYMENT_CASH')]['running_balance']), Decimal(-300000),
        )

    def test_recording_chips_out_requires_floor_manager_pin(self):
        game_day = services.open_game_day(3, timezone.now(), self.owner)
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/transactions/', {
            'game_day': game_day.id, 'player': self.player.id, 'type': Transaction.Type.CHIPS_OUT,
            'amount': '500000',
        })
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        response = self.client.post('/api/transactions/', {
            'game_day': game_day.id, 'player': self.player.id, 'type': Transaction.Type.CHIPS_OUT,
            'amount': '500000', 'floor_manager_id': self.fm.pk, 'floor_manager_pin': '4321',
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['channel'], Transaction.Channel.CASHIER)

    def test_recording_against_closed_game_day_returns_400(self):
        game_day = services.open_game_day(4, timezone.now(), self.owner)
        services.close_game_day(game_day, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='4321')
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/transactions/', {
            'game_day': game_day.id, 'player': self.player.id, 'type': Transaction.Type.CHIPS_OUT,
            'amount': '500000', 'floor_manager_id': self.fm.pk, 'floor_manager_pin': '4321',
        })
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_cashier_cannot_record_write_off(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/transactions/', {
            'player': self.player.id, 'type': Transaction.Type.WRITE_OFF, 'amount': '100000',
        })
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_owner_can_record_write_off(self):
        Transaction.objects.create(
            player=self.player, type=Transaction.Type.CHIPS_OUT, amount=Decimal(150000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/transactions/', {
            'player': self.player.id, 'type': Transaction.Type.WRITE_OFF, 'amount': '100000',
            'notes': 'Settled amicably',
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_write_off_without_a_reason_is_rejected(self):
        Transaction.objects.create(
            player=self.player, type=Transaction.Type.CHIPS_OUT, amount=Decimal(150000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/transactions/', {
            'player': self.player.id, 'type': Transaction.Type.WRITE_OFF, 'amount': '100000',
        })
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_write_off_cannot_exceed_outstanding_balance(self):
        Transaction.objects.create(
            player=self.player, type=Transaction.Type.CHIPS_OUT, amount=Decimal(50000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/transactions/', {
            'player': self.player.id, 'type': Transaction.Type.WRITE_OFF, 'amount': '100000',
            'notes': 'Trying to over-forgive',
        })
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_write_off_cannot_push_a_debt_free_player_positive(self):
        # self.player has no transactions at all yet — balance is 0, not negative.
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/transactions/', {
            'player': self.player.id, 'type': Transaction.Type.WRITE_OFF, 'amount': '1',
            'notes': 'No debt to forgive',
        })
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_write_off_can_clear_the_full_outstanding_balance_exactly(self):
        Transaction.objects.create(
            player=self.player, type=Transaction.Type.CHIPS_OUT, amount=Decimal(75000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/transactions/', {
            'player': self.player.id, 'type': Transaction.Type.WRITE_OFF, 'amount': '75000',
            'notes': 'Clearing it all',
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(selectors.player_balance(self.player), Decimal('0'))

    @patch('payments.paystack_client.initiate_transfer', return_value={'transfer_code': 'TRF_test'})
    @patch('payments.paystack_client.create_transfer_recipient', return_value={'recipient_code': 'RCP_test'})
    def test_payout_flow_requires_owner_approval_via_api(self, mock_create_recipient, mock_initiate_transfer):
        _disable_payout_auto_approval()
        PlayerBankAccount.objects.create(
            player=self.player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Test Player', is_default=True,
        )
        gd = services.open_game_day(23, timezone.now(), self.owner)
        services.assign_cashier_to_game_day(self.cashier, gd)  # the Cashier picks this game
        services.seat_player(gd, self.owner, player=self.player)
        services.leave_table(gd, self.player, operator=self.cashier)  # a payout now requires this
        Transaction.objects.create(
            game_day=gd, player=self.player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(50000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        self.client.force_authenticate(self.cashier)
        # game_day omitted deliberately — initiate_payout defaults to whichever is currently open.
        response = self.client.post('/api/transactions/payout/', {'player': self.player.id, 'amount': '50000'})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['status'], Transaction.Status.PENDING_APPROVAL)
        txn_id = response.data['id']

        approve_response = self.client.post(f'/api/transactions/{txn_id}/approve/')
        self.assertEqual(approve_response.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(self.owner)
        approve_response = self.client.post(f'/api/transactions/{txn_id}/approve/')
        self.assertEqual(approve_response.status_code, status.HTTP_200_OK)
        self.assertEqual(approve_response.data['status'], Transaction.Status.APPROVED)

    def test_payout_reject_flow_via_api(self):
        gd = services.open_game_day(27, timezone.now(), self.owner)
        services.assign_cashier_to_game_day(self.cashier, gd)  # the Cashier picks this game
        PlayerBankAccount.objects.create(
            player=self.player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Test Player', is_default=True,
        )
        services.seat_player(gd, self.owner, player=self.player)
        services.leave_table(gd, self.player, operator=self.cashier)  # a payout now requires this
        Transaction.objects.create(
            game_day=gd, player=self.player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(50000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/transactions/payout/', {'player': self.player.id, 'amount': '50000'})
        txn_id = response.data['id']

        reject_response = self.client.post(f'/api/transactions/{txn_id}/reject/', {'reason': 'Mistaken request.'})
        self.assertEqual(reject_response.status_code, status.HTTP_403_FORBIDDEN)  # Cashier can't reject

        self.client.force_authenticate(self.owner)
        reject_response = self.client.post(f'/api/transactions/{txn_id}/reject/', {})
        self.assertEqual(reject_response.status_code, status.HTTP_400_BAD_REQUEST)  # reason required

        reject_response = self.client.post(f'/api/transactions/{txn_id}/reject/', {'reason': 'Mistaken request.'})
        self.assertEqual(reject_response.status_code, status.HTTP_200_OK)
        self.assertEqual(reject_response.data['status'], Transaction.Status.REJECTED)
        self.assertTrue(reject_response.data['is_voided'])


class DashboardAndMainAccountAPITests(APITestCase):
    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier', password='x', role=StaffUser.Role.CASHIER)
        self.accountant = StaffUser.objects.create_user(
            username='accountant', password='x', role=StaffUser.Role.ACCOUNTANT,
        )

    def test_cashier_cannot_view_dashboard(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/dashboard/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_accountant_dashboard_excludes_main_account_balance(self):
        self.client.force_authenticate(self.accountant)
        response = self.client.get('/api/dashboard/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotIn('main_account_balance', response.data)

    def test_owner_dashboard_includes_main_account_balance(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/dashboard/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('main_account_balance', response.data)

    # total_rake_this_month replaced outstanding_chips on the Owner
    # Dashboard's stat grid (2026-09-23) — Accountant's own dashboard is
    # unaffected, still outstanding_chips only. See selectors.total_rake_this_month.
    def test_owner_dashboard_includes_total_rake_this_month_not_outstanding_chips(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/dashboard/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('total_rake_this_month', response.data)
        self.assertNotIn('outstanding_chips', response.data)

    def test_accountant_dashboard_includes_outstanding_chips_not_total_rake(self):
        self.client.force_authenticate(self.accountant)
        response = self.client.get('/api/dashboard/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('outstanding_chips', response.data)
        self.assertNotIn('total_rake_this_month', response.data)

    # creditor_count (2026-09-23) — the "Owed to players" stat card's own
    # player count was hardcoded "7 players" in DashboardView.vue until now;
    # this checks the real number actually comes back and is correct.
    def test_dashboard_creditor_count_is_computed_not_hardcoded(self):
        debtor = Player.objects.create(account_code='WWI 90', display_name='Owes Money')
        creditor_a = Player.objects.create(account_code='WWI 91', display_name='Is Owed A')
        creditor_b = Player.objects.create(account_code='WWI 92', display_name='Is Owed B')
        Transaction.objects.create(
            player=debtor, type=Transaction.Type.CHIPS_OUT, amount=Decimal(50000),
            channel=Transaction.Channel.CHIPS, recorded_by=self.owner,
        )
        Transaction.objects.create(
            player=creditor_a, type=Transaction.Type.WRITE_OFF, amount=Decimal(20000),
            channel=Transaction.Channel.WRITE_OFF, recorded_by=self.owner,
        )
        Transaction.objects.create(
            player=creditor_b, type=Transaction.Type.WRITE_OFF, amount=Decimal(15000),
            channel=Transaction.Channel.WRITE_OFF, recorded_by=self.owner,
        )

        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/dashboard/')
        self.assertEqual(response.data['debtor_count'], 1)
        self.assertEqual(response.data['creditor_count'], 2)

    def test_total_rake_this_month_only_counts_this_calendar_month(self):
        now = timezone.localtime(timezone.now())
        this_month_start = now.replace(day=1, hour=12, minute=0, second=0, microsecond=0)
        last_month_start = (this_month_start - timedelta(days=1)).replace(
            day=1, hour=12, minute=0, second=0, microsecond=0,
        )

        this_month_game_day = GameDay.objects.create(
            number=88, started_at=this_month_start, opened_by=self.owner,
        )
        in_month_txn = Transaction.objects.create(
            game_day=this_month_game_day, type=Transaction.Type.RAKE, amount=Decimal(5000),
            channel=Transaction.Channel.CHIPS, recorded_by=self.owner,
        )
        Transaction.objects.filter(pk=in_month_txn.pk).update(created_at=now)

        # A game-day that STARTED last month but ran a rake entry just now
        # (crossing midnight into this month) — that rake still belongs to
        # last month, the month the whole night started in, not to this
        # month just because its own created_at timestamp lands here.
        crossing_game_day = GameDay.objects.create(
            number=89, started_at=last_month_start, opened_by=self.owner,
        )
        crossing_txn = Transaction.objects.create(
            game_day=crossing_game_day, type=Transaction.Type.RAKE, amount=Decimal(9000),
            channel=Transaction.Channel.CHIPS, recorded_by=self.owner,
        )
        Transaction.objects.filter(pk=crossing_txn.pk).update(created_at=now)

        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/dashboard/')
        self.assertEqual(Decimal(response.data['total_rake_this_month']), Decimal(5000))

    def test_accountant_cannot_view_main_account_ledger(self):
        self.client.force_authenticate(self.accountant)
        response = self.client.get('/api/main-account/ledger/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_owner_can_view_main_account_ledger(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/main-account/ledger/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)


class GameDaySeatingTests(APITestCase):
    """
    GameDayPlayer — "seated at tonight's table," independent of any
    Transaction. See gaming.services.seat_player/_ensure_seated and
    CONCEPT.md's Buy-in flow.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier', password='x', role=StaffUser.Role.CASHIER)
        self.fm = FloorManager(name='Floor Boss', created_by=self.owner)
        self.fm.set_pin('4321')
        self.fm.save()
        self.game_day = services.open_game_day(30, timezone.now(), self.owner)

    def _seat_and_leave(self, gd, player):
        """A payout requires the player to have left the table — same
        fixture as AuthorizationTests' own helper of the same name."""
        services.seat_player(gd, self.owner, player=player)
        services.leave_table(gd, player, operator=self.cashier)

    def test_seating_new_player_creates_and_seats(self):
        AccountCode.objects.create(code='WWI 30', account_number='9000000030', account_name='WWI 30 DVA')
        player = services.seat_player(
            self.game_day, self.owner, player_fields={'display_name': 'New Guy'},
        )
        self.assertEqual(Player.objects.filter(account_code='WWI 30').count(), 1)
        self.assertTrue(GameDayPlayer.objects.filter(game_day=self.game_day, player=player).exists())

    def test_seating_is_idempotent(self):
        player = Player.objects.create(account_code='WWI 31', display_name='Existing')
        services.seat_player(self.game_day, self.owner, player=player)
        services.seat_player(self.game_day, self.owner, player=player)  # should not raise / duplicate
        self.assertEqual(GameDayPlayer.objects.filter(game_day=self.game_day, player=player).count(), 1)

    def test_seating_an_already_seated_unassigned_player_with_a_seat_number_assigns_it(self):
        """
        AddPlayerModal.vue's Existing-player list (revised 2026-10-02) now
        offers a seated-but-unassigned player so they can be seated — this
        is that: seat_player on an already-seated player, this time with a
        seat_number, moves them into it rather than being a no-op.
        """
        player = Player.objects.create(account_code='WWI 39', display_name='Was Unassigned')
        services.seat_player(self.game_day, self.owner, player=player)
        seat = GameDayPlayer.objects.get(game_day=self.game_day, player=player)
        self.assertIsNone(seat.seat_number)
        services.seat_player(self.game_day, self.owner, player=player, seat_number=4)
        seat.refresh_from_db()
        self.assertEqual(seat.seat_number, 4)

    def test_recording_a_transaction_auto_seats(self):
        """A player with real activity tonight shows up seated even without the explicit add-player step."""
        player = Player.objects.create(account_code='WWI 32', display_name='Auto Seated')
        self.assertFalse(GameDayPlayer.objects.filter(game_day=self.game_day, player=player).exists())
        services.record_transaction(
            type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(1000), recorded_by=self.cashier,
            game_day=self.game_day, player=player,
        )
        self.assertTrue(GameDayPlayer.objects.filter(game_day=self.game_day, player=player).exists())

    def test_cannot_seat_a_player_against_a_closed_game_day(self):
        services.close_game_day(self.game_day, self.owner, floor_manager_id=self.fm.pk, floor_manager_pin='4321')
        player = Player.objects.create(account_code='WWI 33', display_name='Too Late')
        with self.assertRaises(InvalidStateError):
            services.seat_player(self.game_day, self.owner, player=player)

    def test_seated_players_endpoint_scopes_to_that_game_day(self):
        seated = Player.objects.create(account_code='WWI 34', display_name='Seated')
        not_seated = Player.objects.create(account_code='WWI 35', display_name='Not Seated')
        services.seat_player(self.game_day, self.owner, player=seated)

        self.client.force_authenticate(self.cashier)
        response = self.client.get(f'/api/game-days/{self.game_day.id}/players/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        codes = [row['account_code'] for row in response.data]
        self.assertIn('WWI 34', codes)
        self.assertNotIn('WWI 35', codes)

    def test_balance_on_seated_endpoint_is_game_day_scoped_not_lifetime(self):
        player = Player.objects.create(account_code='WWI 36', display_name='Scoped Balance')
        winner = Player.objects.create(account_code='WWI 63', display_name='Old GD Winner')
        # A closed, older game-day debt that must NOT leak into today's figure.
        old_gd = services.open_game_day(31, timezone.now(), self.owner)
        GameDay.objects.filter(pk=old_gd.pk).update(night=old_gd.night - timedelta(days=1))
        old_gd.refresh_from_db()
        Transaction.objects.create(
            game_day=old_gd, player=player, type=Transaction.Type.CHIPS_OUT, amount=Decimal(200000),
            channel=Transaction.Channel.CASHIER,
        )
        # `player` never returns anything (lost it all at the table) and
        # still owes 200,000 — the debt this test is actually about. `winner`
        # returning the matching amount is just what satisfies the
        # close-time chip-reconciliation gate (game-day-wide, not
        # per-player — see close_blocked_reason), not a plot point here.
        Transaction.objects.create(
            game_day=old_gd, player=winner, type=Transaction.Type.CHIPS_IN, amount=Decimal(200000),
            channel=Transaction.Channel.CASHIER,
        )
        services.close_game_day(old_gd, self.owner, floor_manager_id=self.fm.pk, floor_manager_pin='4321')
        self.assertEqual(selectors.player_game_day_balance(player, old_gd), Decimal(-200000))
        services.seat_player(self.game_day, self.owner, player=player)

        self.client.force_authenticate(self.cashier)
        response = self.client.get(f'/api/game-days/{self.game_day.id}/players/')
        row = next(r for r in response.data if r['account_code'] == 'WWI 36')
        self.assertEqual(Decimal(str(row['balance'])), Decimal('0'))  # nothing tonight, old debt hidden

    def test_cashier_can_seat_existing_player_via_api(self):
        player = Player.objects.create(account_code='WWI 37', display_name='Seat Me')
        self.client.force_authenticate(self.cashier)
        response = self.client.post(f'/api/game-days/{self.game_day.id}/players/', {'player_id': player.id})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['account_code'], 'WWI 37')

    def test_cashier_can_seat_new_player_via_api(self):
        AccountCode.objects.create(code='WWI 38', account_number='9000000038', account_name='WWI 38 DVA')
        self.client.force_authenticate(self.cashier)
        response = self.client.post(
            f'/api/game-days/{self.game_day.id}/players/',
            {'display_name': 'Brand New'},
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(Player.objects.filter(account_code='WWI 38').exists())

    def test_seating_new_player_fails_without_an_available_account_code(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.post(
            f'/api/game-days/{self.game_day.id}/players/', {'display_name': 'No Code Left'},
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('No available account codes', response.data['detail'])

    def test_accountant_cannot_seat_a_player(self):
        accountant = StaffUser.objects.create_user(username='acct2', password='x', role=StaffUser.Role.ACCOUNTANT)
        self.client.force_authenticate(accountant)
        response = self.client.post(
            f'/api/game-days/{self.game_day.id}/players/', {'display_name': 'Blocked'},
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_payout_failed_badge_surfaces_on_the_seated_players_endpoint(self):
        """A payout stuck at TRANSFER_FAILED shows up as payout_failed on the
        Cashier's own player panel — see selectors.player_has_failed_payout.
        Not otherwise visible to a Cashier (only the Owner's Payouts view
        showed TRANSFER_FAILED before this)."""
        player = Player.objects.create(account_code='WWI 42', display_name='Stuck Payout')
        bank = PlayerBankAccount.objects.create(
            player=player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Stuck Payout', is_default=True,
        )
        self._seat_and_leave(self.game_day, player)
        Transaction.objects.create(
            game_day=self.game_day, player=player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(50000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        payout = services.initiate_payout(player, Decimal(50000), self.cashier, game_day=self.game_day)
        bank.delete()
        services.approve_payout(payout, self.owner)
        payout.refresh_from_db()
        self.assertEqual(payout.status, Transaction.Status.TRANSFER_FAILED)
        self.assertTrue(selectors.player_has_failed_payout(player, self.game_day))

        self.client.force_authenticate(self.cashier)
        response = self.client.get(f'/api/game-days/{self.game_day.id}/players/{player.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['payout_failed'])

    def test_payout_failed_badge_clears_once_the_owner_retries_successfully(self):
        player = Player.objects.create(account_code='WWI 43', display_name='Retried Payout')
        bank = PlayerBankAccount.objects.create(
            player=player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Retried Payout', is_default=True,
        )
        self._seat_and_leave(self.game_day, player)
        Transaction.objects.create(
            game_day=self.game_day, player=player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(50000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        payout = services.initiate_payout(player, Decimal(50000), self.cashier, game_day=self.game_day)
        bank.delete()
        services.approve_payout(payout, self.owner)
        self.assertTrue(selectors.player_has_failed_payout(player, self.game_day))

        PlayerBankAccount.objects.create(
            player=player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Retried Payout', is_default=True,
        )
        with patch('payments.services.initiate_payout_transfer', return_value='TRF_ok'):
            services.approve_payout(payout, self.owner)
        self.assertFalse(selectors.player_has_failed_payout(player, self.game_day))

    def test_single_seated_player_detail_endpoint(self):
        player = Player.objects.create(account_code='WWI 40', display_name='Detail Test')
        services.seat_player(self.game_day, self.owner, player=player)
        self.client.force_authenticate(self.cashier)
        response = self.client.get(f'/api/game-days/{self.game_day.id}/players/{player.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['account_code'], 'WWI 40')
        self.assertIsNone(response.data['gaming_account'])  # not provisioned

    def test_player_detail_404_when_not_seated(self):
        player = Player.objects.create(account_code='WWI 41', display_name='Not Seated')
        self.client.force_authenticate(self.cashier)
        response = self.client.get(f'/api/game-days/{self.game_day.id}/players/{player.id}/')
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def _fill_table(self, count):
        players = [Player.objects.create(account_code=f'WWI FULL{i}', display_name=f'Filler {i}') for i in range(count)]
        for p in players:
            services.seat_player(self.game_day, self.owner, player=p)
        return players

    def test_active_seat_cap_blocks_the_tenth_active_player(self):
        self._fill_table(services.MAX_ACTIVE_PLAYERS_PER_GAME_DAY)
        overflow = Player.objects.create(account_code='WWI OVER', display_name='Overflow')
        with self.assertRaises(TableFullError) as ctx:
            services.seat_player(self.game_day, self.owner, player=overflow)
        self.assertEqual(ctx.exception.player, overflow)
        self.assertFalse(GameDayPlayer.objects.filter(game_day=self.game_day, player=overflow).exists())

    def test_reseating_an_already_active_player_is_unaffected_by_the_cap(self):
        players = self._fill_table(services.MAX_ACTIVE_PLAYERS_PER_GAME_DAY)
        services.seat_player(self.game_day, self.owner, player=players[0])  # should not raise
        self.assertEqual(
            GameDayPlayer.objects.filter(game_day=self.game_day, player=players[0]).count(), 1,
        )

    def test_new_player_registration_succeeds_even_when_table_is_full(self):
        AccountCode.objects.create(code='WWI NEWFULL', account_number='9000000039', account_name='WWI NEWFULL DVA')
        self._fill_table(services.MAX_ACTIVE_PLAYERS_PER_GAME_DAY)
        with self.assertRaises(TableFullError):
            services.seat_player(
                self.game_day, self.owner, player_fields={'display_name': 'Hopeful'},
            )
        self.assertTrue(Player.objects.filter(account_code='WWI NEWFULL').exists())  # registered anyway
        self.assertFalse(
            GameDayPlayer.objects.filter(game_day=self.game_day, player__account_code='WWI NEWFULL').exists(),
        )

    def test_table_full_api_response_carries_registered_not_seated(self):
        AccountCode.objects.create(code='WWI APIFULL', account_number='9000000040', account_name='WWI APIFULL DVA')
        self._fill_table(services.MAX_ACTIVE_PLAYERS_PER_GAME_DAY)
        self.client.force_authenticate(self.cashier)
        response = self.client.post(
            f'/api/game-days/{self.game_day.id}/players/',
            {'display_name': 'Via API'},
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(response.data['registered_not_seated'])
        self.assertTrue(Player.objects.filter(account_code='WWI APIFULL').exists())
        self.assertEqual(response.data['player_id'], Player.objects.get(account_code='WWI APIFULL').id)


class SeatNumberTests(APITestCase):
    """
    Numbered seats on top of GameDayPlayer's plain presence-tracking (added
    2026-09-17) — see gaming.services.seat_player/move_seat and
    selectors.free_seat_numbers.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier', password='x', role=StaffUser.Role.CASHIER)
        self.game_day = services.open_game_day(31, timezone.now(), self.owner)
        self.a = Player.objects.create(account_code='WWI SEAT-A', display_name='Seat A')
        self.b = Player.objects.create(account_code='WWI SEAT-B', display_name='Seat B')

    def test_seat_number_out_of_range_rejected(self):
        with self.assertRaises(InvalidStateError):
            services.seat_player(self.game_day, self.owner, player=self.a, seat_number=10)
        with self.assertRaises(InvalidStateError):
            services.seat_player(self.game_day, self.owner, player=self.a, seat_number=0)

    def test_seat_number_already_taken_rejected(self):
        services.seat_player(self.game_day, self.owner, player=self.a, seat_number=3)
        with self.assertRaises(InvalidStateError):
            services.seat_player(self.game_day, self.owner, player=self.b, seat_number=3)

    def test_seat_number_is_optional(self):
        player = services.seat_player(self.game_day, self.owner, player=self.a)
        seat = GameDayPlayer.objects.get(game_day=self.game_day, player=player)
        self.assertIsNone(seat.seat_number)
        self.assertEqual(selectors.free_seat_numbers(self.game_day), list(range(1, 10)))

    def test_seat_number_freed_on_leave(self):
        services.seat_player(self.game_day, self.owner, player=self.a, seat_number=5)
        self.assertNotIn(5, selectors.free_seat_numbers(self.game_day))
        services.leave_table(self.game_day, self.a, operator=self.cashier)
        self.assertIn(5, selectors.free_seat_numbers(self.game_day))
        # And the freed number can immediately be taken by someone else.
        services.seat_player(self.game_day, self.owner, player=self.b, seat_number=5)
        self.assertEqual(
            GameDayPlayer.objects.get(game_day=self.game_day, player=self.b).seat_number, 5,
        )

    def test_move_seat_into_a_free_seat(self):
        services.seat_player(self.game_day, self.owner, player=self.a, seat_number=1)
        services.move_seat(self.game_day, self.a, 7, operator=self.cashier)
        seat = GameDayPlayer.objects.get(game_day=self.game_day, player=self.a)
        self.assertEqual(seat.seat_number, 7)
        self.assertIn(1, selectors.free_seat_numbers(self.game_day))

    def test_move_seat_swaps_two_occupied_seats(self):
        services.seat_player(self.game_day, self.owner, player=self.a, seat_number=1)
        services.seat_player(self.game_day, self.owner, player=self.b, seat_number=2)
        services.move_seat(self.game_day, self.a, 2, operator=self.cashier)
        self.assertEqual(GameDayPlayer.objects.get(game_day=self.game_day, player=self.a).seat_number, 2)
        self.assertEqual(GameDayPlayer.objects.get(game_day=self.game_day, player=self.b).seat_number, 1)

    def test_move_seat_requires_currently_seated(self):
        with self.assertRaises(InvalidStateError):
            services.move_seat(self.game_day, self.a, 4, operator=self.cashier)

    def test_move_seat_via_api(self):
        services.seat_player(self.game_day, self.owner, player=self.a, seat_number=1)
        self.client.force_authenticate(self.cashier)
        response = self.client.post(
            f'/api/game-days/{self.game_day.id}/players/{self.a.id}/move-seat/', {'seat_number': 9},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['seat_number'], 9)


class LeaveTableTests(APITestCase):
    """gaming.services.leave_table — see PLAN.md's "leave the table" entry."""

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier', password='x', role=StaffUser.Role.CASHIER)
        self.accountant = StaffUser.objects.create_user(
            username='acct3', password='x', role=StaffUser.Role.ACCOUNTANT,
        )
        self.game_day = services.open_game_day(50, timezone.now(), self.owner)
        self.player = Player.objects.create(account_code='WWI 50', display_name='Leaver')
        services.seat_player(self.game_day, self.owner, player=self.player)
        self.fm = FloorManager(name='Floor Boss', created_by=self.owner)
        self.fm.set_pin('4321')
        self.fm.save()

    def test_leave_table_sets_left_at_without_touching_history(self):
        services.record_transaction(
            type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(100000), recorded_by=self.cashier,
            game_day=self.game_day, player=self.player,
        )
        seat = services.leave_table(self.game_day, self.player, operator=self.cashier)
        self.assertIsNotNone(seat.left_at)
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(100000))

    def test_leaving_someone_never_seated_raises(self):
        stranger = Player.objects.create(account_code='WWI 51', display_name='Stranger')
        with self.assertRaises(InvalidStateError):
            services.leave_table(self.game_day, stranger, operator=self.cashier)

    def test_reseating_a_departed_player_via_seat_player_now_raises(self):
        """Revised 2026-09-15: "Return to Table" is gone — seat_player can no
        longer revive anyone, only issuing chips can. A departed player_id
        gets a clear, specific error instead of a silent re-seat."""
        services.leave_table(self.game_day, self.player, operator=self.cashier)
        with self.assertRaises(InvalidStateError):
            services.seat_player(self.game_day, self.owner, player=self.player)
        seat = GameDayPlayer.objects.get(game_day=self.game_day, player=self.player)
        self.assertIsNotNone(seat.left_at)  # untouched — still departed

    def test_issuing_chips_to_a_departed_player_raises(self):
        """Revised 2026-09-22: Issue Chips no longer silently revives a
        departed player (it used to put them back on whatever seat_number
        they still carried from before, which could since have been taken
        by someone else) — it now raises, directing to rejoin_at_seat
        (explicit seat pick) instead. See _ensure_seated's block_departed."""
        services.leave_table(self.game_day, self.player, operator=self.cashier)
        with self.assertRaises(InvalidStateError):
            services.record_transaction(
                type=Transaction.Type.CHIPS_OUT, amount=Decimal(50000), recorded_by=self.cashier,
                game_day=self.game_day, player=self.player,
                floor_manager_id=self.fm.pk, floor_manager_pin='4321',
            )
        seat = GameDayPlayer.objects.get(game_day=self.game_day, player=self.player)
        self.assertIsNotNone(seat.left_at)  # still departed — untouched

    def test_any_other_transaction_type_does_not_revive_a_departed_player(self):
        """Return Chips (CHIPS_IN), a payment, etc. record normally against
        a departed player without seating them again — unaffected by the
        CHIPS_OUT block above, and this is exactly the "correct a mistake
        after the fact" path Return Chips is for."""
        services.leave_table(self.game_day, self.player, operator=self.cashier)
        services.record_transaction(
            type=Transaction.Type.PAYMENT_POS, amount=Decimal(5000), recorded_by=self.cashier,
            game_day=self.game_day, player=self.player,
        )
        seat = GameDayPlayer.objects.get(game_day=self.game_day, player=self.player)
        self.assertIsNotNone(seat.left_at)  # still departed
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(5000))  # but recorded

    def test_rejoin_at_seat_happy_path(self):
        services.leave_table(self.game_day, self.player, operator=self.cashier)
        seat = services.rejoin_at_seat(self.game_day, self.player, 4, operator=self.cashier)
        self.assertIsNone(seat.left_at)
        self.assertEqual(seat.seat_number, 4)
        # Now active again — Issue Chips works exactly like any other player.
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(50000), recorded_by=self.cashier,
            game_day=self.game_day, player=self.player,
            floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )

    def test_rejoin_at_seat_onto_a_taken_seat_raises(self):
        services.leave_table(self.game_day, self.player, operator=self.cashier)
        occupant = Player.objects.create(account_code='WWI 52', display_name='Occupant')
        services.seat_player(self.game_day, self.owner, player=occupant, seat_number=4)
        with self.assertRaises(InvalidStateError):
            services.rejoin_at_seat(self.game_day, self.player, 4, operator=self.cashier)

    def test_rejoin_at_seat_on_a_still_active_player_raises(self):
        with self.assertRaises(InvalidStateError):
            services.rejoin_at_seat(self.game_day, self.player, 4, operator=self.cashier)

    def test_rejoin_at_seat_is_subject_to_the_active_cap(self):
        services.leave_table(self.game_day, self.player, operator=self.cashier)
        fillers = [Player.objects.create(account_code=f'WWI RET{i}', display_name=f'Filler {i}')
                   for i in range(services.MAX_ACTIVE_PLAYERS_PER_GAME_DAY)]
        for i, p in enumerate(fillers):
            services.seat_player(self.game_day, self.owner, player=p, seat_number=i + 1)
        with self.assertRaises(TableFullError):
            services.rejoin_at_seat(self.game_day, self.player, services.MAX_ACTIVE_PLAYERS_PER_GAME_DAY, operator=self.cashier)

    def test_cashier_can_rejoin_a_player_via_api(self):
        services.leave_table(self.game_day, self.player, operator=self.cashier)
        self.client.force_authenticate(self.cashier)
        response = self.client.post(
            f'/api/game-days/{self.game_day.id}/players/{self.player.id}/rejoin/', {'seat_number': 3},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsNone(response.data['left_at'])
        self.assertEqual(response.data['seat_number'], 3)

    def test_a_brand_new_players_first_transaction_is_subject_to_the_active_cap(self):
        """Closes a gap found alongside the above: record_transaction seating
        someone never seated tonight at all (not just reviving a departed
        one) must be capped too, regardless of transaction type. self.player
        (from setUp) already occupies one active seat, so one fewer filler
        is needed to reach the cap of MAX_ACTIVE_PLAYERS_PER_GAME_DAY."""
        fillers = [Player.objects.create(account_code=f'WWI NEW{i}', display_name=f'Filler {i}')
                   for i in range(services.MAX_ACTIVE_PLAYERS_PER_GAME_DAY - 1)]
        for p in fillers:
            services.seat_player(self.game_day, self.owner, player=p)
        stranger = Player.objects.create(account_code='WWI STRANGER', display_name='Stranger')
        with self.assertRaises(TableFullError):
            services.record_transaction(
                type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(1000), recorded_by=self.cashier,
                game_day=self.game_day, player=stranger,
            )

    def test_cashier_can_mark_a_player_as_left_via_api(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.post(f'/api/game-days/{self.game_day.id}/players/{self.player.id}/leave/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsNotNone(response.data['left_at'])

    def test_accountant_cannot_mark_a_player_as_left(self):
        self.client.force_authenticate(self.accountant)
        response = self.client.post(f'/api/game-days/{self.game_day.id}/players/{self.player.id}/leave/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class ChipsReturnedCannotExceedChipsOutTests(APITestCase):
    """
    gaming.services.record_transaction's CHIPS_IN branch — added 2026-09-22
    per an explicit request: chips returned on a game-day can never exceed
    what could still physically be on the table, checked before the entry
    posts (not just at close, where chips_variance would otherwise be the
    first place it surfaced). Deliberately game-day-wide, not per-player —
    see the check's own comment in services.py.

    Revised 2026-09-23: rake and tips are chips that legitimately never
    come back as a CHIPS_IN — netted out of the ceiling the same way
    chips_variance already nets them out at close, so this on-the-spot
    check can't be looser than that one.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner2', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier2', password='x', role=StaffUser.Role.CASHIER)
        self.game_day = services.open_game_day(60, timezone.now(), self.owner)
        self.fm = FloorManager(name='Floor Boss 2', created_by=self.owner)
        self.fm.set_pin('9999')
        self.fm.save()
        self.p1 = Player.objects.create(account_code='WWI 60', display_name='Player One')
        self.p2 = Player.objects.create(account_code='WWI 61', display_name='Player Two')
        services.seat_player(self.game_day, self.owner, player=self.p1)
        services.seat_player(self.game_day, self.owner, player=self.p2)

    def _chips_out(self, player, amount):
        return services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(amount), recorded_by=self.cashier,
            game_day=self.game_day, player=player, floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )

    def _chips_in(self, player, amount):
        return services.record_transaction(
            type=Transaction.Type.CHIPS_IN, amount=Decimal(amount), recorded_by=self.cashier,
            game_day=self.game_day, player=player, floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )

    def _rake(self, amount):
        return services.record_transaction(
            type=Transaction.Type.RAKE, amount=Decimal(amount), recorded_by=self.cashier,
            game_day=self.game_day, floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )

    def _tip(self, amount):
        return services.record_transaction(
            type=Transaction.Type.TIP, amount=Decimal(amount), recorded_by=self.cashier,
            game_day=self.game_day, tip_category=Transaction.TipCategory.SERVICE_STAFF,
            floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )

    def test_return_up_to_exactly_chips_out_is_allowed(self):
        self._chips_out(self.p1, 500000)
        self._chips_in(self.p1, 500000)  # exact match — the boundary, not an error

    def test_return_exceeding_chips_out_raises(self):
        self._chips_out(self.p1, 500000)
        with self.assertRaises(InvalidStateError):
            self._chips_in(self.p1, 500001)

    def test_check_is_game_day_wide_not_per_player(self):
        """A discrepancy is still a discrepancy even if it nets out across
        different players — one player's excess return is still an excess
        against the night's total chips in play."""
        self._chips_out(self.p1, 500000)
        self._chips_in(self.p1, 200000)
        # p2 never had any chips out — this alone doesn't exceed the
        # game-day total (500,000 out vs 200,000+250,000=450,000 in), so it
        # should succeed even though it's a different player than the one
        # who was issued chips.
        self._chips_in(self.p2, 250000)
        with self.assertRaises(InvalidStateError):
            self._chips_in(self.p2, 50001)  # now 450,000 + 50,001 > 500,000

    def test_a_voided_chips_out_no_longer_counts_toward_the_cap(self):
        txn = self._chips_out(self.p1, 500000)
        services.void_transaction(txn, self.owner, 'test voided')
        with self.assertRaises(InvalidStateError):
            self._chips_in(self.p1, 1)  # nothing left to return against

    def test_error_message_reports_the_amounts(self):
        self._chips_out(self.p1, 500000)
        with self.assertRaises(InvalidStateError) as ctx:
            self._chips_in(self.p1, 600000)
        message = str(ctx.exception)
        self.assertIn('600,000', message)
        self.assertIn('500,000', message)

    def test_api_surfaces_the_discrepancy_as_a_400(self):
        self._chips_out(self.p1, 500000)
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/transactions/', {
            'type': 'CHIPS_IN', 'amount': '600000', 'game_day': self.game_day.id, 'player': self.p1.id,
            'floor_manager_id': self.fm.pk, 'floor_manager_pin': '9999',
        })
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_rake_lowers_the_returnable_ceiling(self):
        """500,000 out, 50,000 raked — only 450,000 can still come back as
        a CHIPS_IN, even though that's less than chips_out_total itself."""
        self._chips_out(self.p1, 500000)
        self._rake(50000)
        self._chips_in(self.p1, 450000)  # exact new ceiling — allowed
        with self.assertRaises(InvalidStateError):
            self._chips_in(self.p2, 1)  # one more than what's left on the table

    def test_tips_also_lower_the_returnable_ceiling(self):
        self._chips_out(self.p1, 500000)
        self._tip(20000)
        self._chips_in(self.p1, 480000)  # exact new ceiling — allowed
        with self.assertRaises(InvalidStateError):
            self._chips_in(self.p2, 1)

    def test_rake_and_tips_stack_against_the_ceiling(self):
        self._chips_out(self.p1, 500000)
        self._rake(50000)
        self._tip(20000)
        with self.assertRaises(InvalidStateError):
            self._chips_in(self.p1, 430001)  # one above 500,000 - 50,000 - 20,000
        self._chips_in(self.p1, 430000)  # exact ceiling — allowed

    def test_error_message_reports_the_rake_and_tip_adjusted_ceiling(self):
        self._chips_out(self.p1, 500000)
        self._rake(50000)
        with self.assertRaises(InvalidStateError) as ctx:
            self._chips_in(self.p1, 460000)
        message = str(ctx.exception)
        self.assertIn('460,000', message)
        self.assertIn('450,000', message)  # the rake-adjusted ceiling, not raw chips_out

    def test_chips_totals_endpoint_includes_rake_and_tips(self):
        """
        Added 2026-09-23 fixing a live bug: the Cashier's chips-caption used
        to derive rake/tips from `ledger`/`activity`, which exclude those
        types entirely (they're day-level, not player-scoped) — so the
        caption could never reflect them no matter how much chip was raked
        or tipped. This dedicated endpoint is the fix.
        """
        self._chips_out(self.p1, 500000)
        self._chips_in(self.p1, 100000)
        self._rake(50000)
        self._tip(20000)
        self.client.force_authenticate(self.cashier)
        response = self.client.get(f'/api/game-days/{self.game_day.id}/chips-totals/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(Decimal(str(response.data['chips_out_total'])), Decimal(500000))
        self.assertEqual(Decimal(str(response.data['chips_in_total'])), Decimal(100000))
        self.assertEqual(Decimal(str(response.data['rake_total'])), Decimal(50000))
        self.assertEqual(Decimal(str(response.data['tips_total'])), Decimal(20000))


class RakeOrTipCannotPushChipsInOverTheCeilingTests(APITestCase):
    """
    record_transaction's RAKE/TIP branch — added 2026-09-28, the mirror image
    of ChipsReturnedCannotExceedChipsOutTests above. That check only catches
    an excess if CHIPS_IN is recorded AFTER the rake/tip that would conflict
    with it; if the chips are already back on the books first, a rake/tip
    added afterward needs its own check, since nothing before this saw it
    coming. Same underlying invariant either way: chips_in + rake + tips
    can never exceed chips_out.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner_rt', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier_rt', password='x', role=StaffUser.Role.CASHIER)
        self.game_day = _open_and_assign(self.cashier, 70, timezone.now(), self.owner)
        self.fm = FloorManager(name='Floor Boss RT', created_by=self.owner)
        self.fm.set_pin('9999')
        self.fm.save()
        self.p1 = Player.objects.create(account_code='WWI 70', display_name='RT Player One')
        services.seat_player(self.game_day, self.owner, player=self.p1)

    def _chips_out(self, amount):
        return services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(amount), recorded_by=self.cashier,
            game_day=self.game_day, player=self.p1, floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )

    def _chips_in(self, amount):
        return services.record_transaction(
            type=Transaction.Type.CHIPS_IN, amount=Decimal(amount), recorded_by=self.cashier,
            game_day=self.game_day, player=self.p1, floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )

    def _rake(self, amount):
        return services.record_transaction(
            type=Transaction.Type.RAKE, amount=Decimal(amount), recorded_by=self.cashier,
            game_day=self.game_day, floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )

    def _tip(self, amount):
        return services.record_transaction(
            type=Transaction.Type.TIP, amount=Decimal(amount), recorded_by=self.cashier,
            game_day=self.game_day, tip_category=Transaction.TipCategory.SERVICE_STAFF,
            floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )

    def test_rake_that_would_exceed_already_returned_chips_raises(self):
        self._chips_out(500000)
        self._chips_in(500000)  # everything already back
        with self.assertRaises(InvalidStateError):
            self._rake(1)  # nothing left on the table to rake

    def test_rake_up_to_the_exact_remaining_amount_is_allowed(self):
        self._chips_out(500000)
        self._chips_in(450000)  # 50,000 still legitimately on the table
        self._rake(50000)  # exact boundary — allowed

    def test_tip_that_would_exceed_already_returned_chips_raises(self):
        self._chips_out(500000)
        self._chips_in(500000)
        with self.assertRaises(InvalidStateError):
            self._tip(1)

    def test_rake_and_tip_stack_against_the_same_ceiling(self):
        self._chips_out(500000)
        self._chips_in(470000)  # 30,000 still on the table
        self._rake(20000)  # fine — 10,000 left
        with self.assertRaises(InvalidStateError):
            self._tip(10001)  # one more than what's left
        self._tip(10000)  # exact remaining boundary — allowed

    def test_a_voided_chips_in_no_longer_counts_against_the_ceiling(self):
        self._chips_out(500000)
        txn = self._chips_in(500000)
        services.void_transaction(txn, self.owner, 'test voided')
        self._rake(500000)  # the voided return no longer reserves any of it

    def test_error_message_reports_the_amounts(self):
        self._chips_out(500000)
        self._chips_in(500000)
        with self.assertRaises(InvalidStateError) as ctx:
            self._rake(1)
        message = str(ctx.exception)
        self.assertIn('500,000', message)

    def test_api_surfaces_the_discrepancy_as_a_400(self):
        self._chips_out(500000)
        self._chips_in(500000)
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/transactions/', {
            'type': 'RAKE', 'amount': '1', 'game_day': self.game_day.id,
            'floor_manager_id': self.fm.pk, 'floor_manager_pin': '9999',
        })
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class DealOnClosedGameDayTests(APITestCase):
    """
    Corrected 2026-09-15: a Deal/write-off is not manually pointed at any
    game-day the Owner picks from history — it automatically lands wherever
    is open right now, and the ONLY closed game-day it may ever target is
    the single most-recently-closed one (RosterDetailView.vue's "just
    ended" checkbox). See services._require_open_game_day/DEAL_TYPES.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner4', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier4', password='x', role=StaffUser.Role.CASHIER)
        self.fm = FloorManager(name='Floor Boss 4', created_by=self.owner)
        self.fm.set_pin('4321')
        self.fm.save()
        self.player = Player.objects.create(account_code='WWI 60', display_name='Deal Target')

        self.old_gd = services.open_game_day(60, timezone.now(), self.owner)
        services.close_game_day(self.old_gd, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='4321')
        self.last_closed_gd = services.open_game_day(61, timezone.now(), self.owner)
        services.close_game_day(
            self.last_closed_gd, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )
        self.open_gd = services.open_game_day(62, timezone.now(), self.owner)

    def test_deal_on_the_just_closed_game_day_is_accepted_and_lands_there(self):
        txn = services.record_transaction(
            type=Transaction.Type.PAYMENT_DEAL, amount=Decimal(1000), recorded_by=self.owner,
            game_day=self.last_closed_gd, player=self.player, notes='retroactive',
        )
        self.assertEqual(selectors.player_game_day_balance(self.player, self.last_closed_gd), Decimal(1000))
        self.assertEqual(selectors.outstanding_ledger(player=self.player).count(), 0)
        # A ledger entry on a closed night shouldn't resurrect/seat anyone into it.
        self.assertFalse(GameDayPlayer.objects.filter(game_day=self.last_closed_gd, player=self.player).exists())
        self.assertIsNotNone(txn.game_day_id)

    def test_write_off_on_the_just_closed_game_day_is_also_accepted(self):
        Transaction.objects.create(
            player=self.player, type=Transaction.Type.CHIPS_OUT, amount=Decimal(200),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        services.record_transaction(
            type=Transaction.Type.WRITE_OFF, amount=Decimal(200), recorded_by=self.owner,
            game_day=self.last_closed_gd, player=self.player, notes='retroactive write-off',
        )
        self.assertEqual(selectors.player_game_day_balance(self.player, self.last_closed_gd), Decimal(200))

    def test_deal_on_an_older_closed_game_day_is_rejected(self):
        with self.assertRaises(InvalidStateError):
            services.record_transaction(
                type=Transaction.Type.PAYMENT_DEAL, amount=Decimal(1000), recorded_by=self.owner,
                game_day=self.old_gd, player=self.player, notes='too old',
            )

    def test_non_deal_type_on_the_just_closed_game_day_is_still_rejected(self):
        with self.assertRaises(InvalidStateError):
            services.record_transaction(
                type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(1000), recorded_by=self.owner,
                game_day=self.last_closed_gd, player=self.player,
            )

    def test_deal_with_no_game_day_still_lands_in_outstanding_as_before(self):
        txn = services.record_transaction(
            type=Transaction.Type.PAYMENT_DEAL, amount=Decimal(300), recorded_by=self.owner,
            game_day=None, player=self.player, notes='no game-day',
        )
        self.assertEqual(selectors.outstanding_ledger(player=self.player).count(), 1)
        self.assertIsNone(txn.game_day_id)

    def test_deal_on_the_currently_open_game_day_still_works_and_seats_normally(self):
        services.record_transaction(
            type=Transaction.Type.PAYMENT_DEAL, amount=Decimal(400), recorded_by=self.owner,
            game_day=self.open_gd, player=self.player,
        )
        self.assertEqual(selectors.player_game_day_balance(self.player, self.open_gd), Decimal(400))
        self.assertTrue(GameDayPlayer.objects.filter(game_day=self.open_gd, player=self.player).exists())

    def test_deal_via_api_on_the_just_closed_game_day(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/transactions/', {
            'type': 'PAYMENT_DEAL', 'amount': '750', 'player': self.player.id,
            'notes': 'via api', 'game_day': self.last_closed_gd.id,
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(selectors.player_game_day_balance(self.player, self.last_closed_gd), Decimal(750))


class TipCategoryTests(APITestCase):
    """
    Service staff/Masseuse tip categorization (added 2026-09-17 as
    Dealer/Service, renamed 2026-09-23 — see Transaction.TipCategory's own
    comment) — Service staff stays anonymous/aggregate exactly as every Tip
    did before this; Masseuse requires a named, active Masseuse recipient.
    See PLAN.md's entry and gaming.services.record_transaction.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner5', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier5', password='x', role=StaffUser.Role.CASHIER)
        self.game_day = services.open_game_day(40, timezone.now(), self.owner)
        self.fm = FloorManager(name='Floor Boss 2', created_by=self.owner)
        self.fm.set_pin('4321')
        self.fm.save()
        self.person = StaffMember.objects.create(
            name='Blessing', role=StaffMember.Role.MASSEUSE, created_by=self.owner,
        )
        # Generous chips_out headroom (added 2026-09-28 alongside the new
        # rake/tip-can't-exceed-chips-issued check — see
        # RakeOrTipCannotPushChipsInOverTheCeilingTests) so these tips, which
        # are about category/recipient validation, not chip-count integrity,
        # don't trip over it.
        self.player = Player.objects.create(account_code='WWI 40', display_name='Tip Test Player')
        services.seat_player(self.game_day, self.owner, player=self.player)
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(1000000), recorded_by=self.cashier,
            game_day=self.game_day, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='4321',
        )

    def _tip(self, **kwargs):
        return services.record_transaction(
            type=Transaction.Type.TIP, amount=Decimal(1000), recorded_by=self.cashier,
            game_day=self.game_day, floor_manager_id=self.fm.pk, floor_manager_pin='4321', **kwargs,
        )

    def test_service_staff_tip_needs_no_recipient(self):
        txn = self._tip(tip_category=Transaction.TipCategory.SERVICE_STAFF)
        self.assertIsNone(txn.masseuse)
        self.assertEqual(txn.tip_category, Transaction.TipCategory.SERVICE_STAFF)

    def test_service_staff_tip_rejects_a_recipient(self):
        with self.assertRaises(InvalidStateError):
            self._tip(tip_category=Transaction.TipCategory.SERVICE_STAFF, masseuse=self.person)

    def test_masseuse_tip_requires_a_recipient(self):
        with self.assertRaises(InvalidStateError):
            self._tip(tip_category=Transaction.TipCategory.MASSEUSE)

    def test_masseuse_tip_with_a_recipient_succeeds(self):
        txn = self._tip(tip_category=Transaction.TipCategory.MASSEUSE, masseuse=self.person)
        self.assertEqual(txn.masseuse, self.person)

    def test_masseuse_tip_requires_an_active_recipient(self):
        self.person.is_active = False
        self.person.save()
        with self.assertRaises(InvalidStateError):
            self._tip(tip_category=Transaction.TipCategory.MASSEUSE, masseuse=self.person)

    def test_masseuse_tip_rejects_a_dealer_or_service_staffmember(self):
        """A StaffMember's `masseuse` FK must actually be role=MASSEUSE — a
        Dealer/Service record (added 2026-09-23, same roster, different
        role) is never a valid tip recipient."""
        dealer = StaffMember.objects.create(name='Femi', role=StaffMember.Role.DEALER, created_by=self.owner)
        with self.assertRaises(InvalidStateError):
            self._tip(tip_category=Transaction.TipCategory.MASSEUSE, masseuse=dealer)

    def test_tip_without_a_category_is_rejected(self):
        with self.assertRaises(InvalidStateError):
            self._tip()

    def test_tip_category_rejected_on_a_non_tip_type(self):
        with self.assertRaises(InvalidStateError):
            services.record_transaction(
                type=Transaction.Type.PAYMENT_CASH, amount=Decimal(1000), recorded_by=self.cashier,
                game_day=self.game_day, tip_category=Transaction.TipCategory.SERVICE_STAFF,
                floor_manager_id=self.fm.pk, floor_manager_pin='4321',
            )

    def test_masseuse_tip_via_api(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/transactions/', {
            'type': 'TIP', 'amount': '2000', 'game_day': self.game_day.id,
            'tip_category': 'MASSEUSE', 'masseuse': self.person.id,
            'floor_manager_id': self.fm.pk, 'floor_manager_pin': '4321',
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data['masseuse'], self.person.id)

    def test_service_staff_tip_via_api_without_recipient(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/transactions/', {
            'type': 'TIP', 'amount': '2000', 'game_day': self.game_day.id,
            'tip_category': 'SERVICE_STAFF',
            'floor_manager_id': self.fm.pk, 'floor_manager_pin': '4321',
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertIsNone(response.data['masseuse'])

    def test_others_tip_needs_a_note_and_no_recipient(self):
        with self.assertRaises(InvalidStateError):
            self._tip(tip_category=Transaction.TipCategory.OTHER)
        with self.assertRaises(InvalidStateError):
            self._tip(tip_category=Transaction.TipCategory.OTHER, notes='   ')
        with self.assertRaises(InvalidStateError):
            self._tip(tip_category=Transaction.TipCategory.OTHER, notes='Security', masseuse=self.person)
        txn = self._tip(tip_category=Transaction.TipCategory.OTHER, notes='Security guard')
        self.assertEqual(txn.tip_category, Transaction.TipCategory.OTHER)
        self.assertIsNone(txn.masseuse)


class OffDayPaymentReceivedTests(APITestCase):
    """"Payment received" (added 2026-12-12) — a manual payment recorded outside any game-day."""

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='offday_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='offday_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.player = Player.objects.create(account_code='WWI 900', display_name='Off Day Player')
        game_day = GameDay.objects.create(number=90, started_at=timezone.now(), opened_by=self.owner)
        Transaction.objects.create(
            game_day=game_day, player=self.player, type=Transaction.Type.CHIPS_OUT, amount=Decimal(50000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        game_day.status = GameDay.Status.CLOSED
        game_day.save(update_fields=['status'])

    def _post(self, type_='PAYMENT_CASH', amount='20000'):
        return self.client.post(
            '/api/transactions/', {'type': type_, 'amount': amount, 'player': self.player.id, 'game_day': None},
            format='json',
        )

    def test_owner_records_off_day_cash_without_a_floor_manager_pin(self):
        self.client.force_authenticate(self.owner)
        response = self._post()
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        txn = Transaction.objects.get(pk=response.data['id'])
        self.assertIsNone(txn.game_day_id)
        self.assertIsNone(txn.floor_manager_id)
        self.assertEqual(selectors.player_balance(self.player), Decimal(-30000))

    def test_owner_records_off_day_transfer_and_pos(self):
        self.client.force_authenticate(self.owner)
        self.assertEqual(self._post('PAYMENT_TRANSFER', '10000').status_code, status.HTTP_201_CREATED)
        self.assertEqual(self._post('PAYMENT_POS', '10000').status_code, status.HTTP_201_CREATED)

    def test_cashier_cannot_record_an_off_day_payment(self):
        self.client.force_authenticate(self.cashier)
        for type_ in ('PAYMENT_CASH', 'PAYMENT_TRANSFER', 'PAYMENT_POS'):
            self.assertEqual(self._post(type_).status_code, status.HTTP_403_FORBIDDEN, type_)


class ClubBankAccountTests(APITestCase):
    """Club receiving banks for Transfer/POS payments (added 2026-12-12)."""

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='cba_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cba_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.player = Player.objects.create(account_code='WWI 901', display_name='Bank Player')
        self.transfer_bank = ClubBankAccount.objects.create(
            bank_name='Access', bank_code='044', account_number='0123456789', account_name='LPC', for_transfer=True,
        )
        self.pos_bank = ClubBankAccount.objects.create(
            bank_name='Zenith', bank_code='057', account_number='2222222222', account_name='LPC', for_transfer=False, for_pos=True,
        )

    def _post(self, type_, bank=None):
        body = {'type': type_, 'amount': '5000', 'player': self.player.id, 'game_day': None}
        if bank is not None:
            body['received_into'] = bank.id
        return self.client.post('/api/transactions/', body, format='json')

    def test_bank_required_once_accounts_exist(self):
        self.client.force_authenticate(self.owner)
        self.assertEqual(self._post('PAYMENT_TRANSFER').status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self._post('PAYMENT_POS').status_code, status.HTTP_400_BAD_REQUEST)

    def test_records_with_matching_bank(self):
        self.client.force_authenticate(self.owner)
        response = self._post('PAYMENT_TRANSFER', self.transfer_bank)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data['received_into'], self.transfer_bank.id)
        self.assertEqual(self._post('PAYMENT_POS', self.pos_bank).status_code, status.HTTP_201_CREATED)

    def test_bank_must_match_method(self):
        self.client.force_authenticate(self.owner)
        self.assertEqual(self._post('PAYMENT_POS', self.transfer_bank).status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self._post('PAYMENT_TRANSFER', self.pos_bank).status_code, status.HTTP_400_BAD_REQUEST)

    def test_bank_rejected_on_cash(self):
        self.client.force_authenticate(self.owner)
        self.assertEqual(self._post('PAYMENT_CASH', self.transfer_bank).status_code, status.HTTP_400_BAD_REQUEST)

    def test_no_accounts_configured_keeps_old_behaviour(self):
        ClubBankAccount.objects.all().delete()
        self.client.force_authenticate(self.owner)
        self.assertEqual(self._post('PAYMENT_TRANSFER').status_code, status.HTTP_201_CREATED)

    def test_only_owner_manages_and_cashier_sees_active_only(self):
        self.client.force_authenticate(self.cashier)
        self.assertEqual(self.client.post('/api/club-bank-accounts/', {}, format='json').status_code, 403)
        self.pos_bank.is_active = False
        self.pos_bank.save()
        listing = self.client.get('/api/club-bank-accounts/')
        rows = listing.data['results'] if isinstance(listing.data, dict) else listing.data
        self.assertEqual([r['id'] for r in rows], [self.transfer_bank.id])

    def test_owner_creates_and_delete_deactivates_when_used(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/club-bank-accounts/', {
            'bank_name': 'GTB', 'bank_code': '058', 'account_number': '3333333333', 'account_name': 'LPC',
            'for_transfer': True, 'for_pos': True,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(self._post('PAYMENT_TRANSFER', self.transfer_bank).status_code, 201)
        self.assertEqual(self.client.delete(f'/api/club-bank-accounts/{self.transfer_bank.id}/').status_code, 204)
        self.transfer_bank.refresh_from_db()
        self.assertFalse(self.transfer_bank.is_active)
        self.assertEqual(self.client.delete(f'/api/club-bank-accounts/{response.data["id"]}/').status_code, 204)
        self.assertFalse(ClubBankAccount.objects.filter(pk=response.data['id']).exists())

    def test_must_pick_at_least_one_method(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/club-bank-accounts/', {
            'bank_name': 'GTB', 'bank_code': '058', 'account_number': '3333333333', 'account_name': 'LPC',
            'for_transfer': False, 'for_pos': False,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class DealTransferTests(APITestCase):
    """
    "Deals" Transfer (added 2026-09-20) — settles one player's debt using
    another's excess. See gaming.services.record_deal_transfer and
    PLAN.md's entry.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner6', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier6', password='x', role=StaffUser.Role.CASHIER)
        self.source = Player.objects.create(account_code='WWI T1', display_name='Source Player')
        self.dest = Player.objects.create(account_code='WWI T2', display_name='Dest Player')

    def _give_source_credit(self, amount):
        # A positive lifetime balance — e.g. chips returned exceeding what was
        # issued, or a straightforward CHIPS_IN credit for test purposes.
        Transaction.objects.create(
            player=self.source, type=Transaction.Type.CHIPS_IN, amount=Decimal(amount),
            channel=Transaction.Channel.CHIPS, recorded_by=self.cashier,
        )

    def test_transfer_creates_a_linked_debit_and_credit_pair(self):
        self._give_source_credit(50000)
        out_txn, in_txn = services.record_deal_transfer(self.source, self.dest, Decimal(20000), 'settling up', self.owner)
        self.assertEqual(out_txn.type, Transaction.Type.DEAL_TRANSFER_OUT)
        self.assertEqual(in_txn.type, Transaction.Type.DEAL_TRANSFER_IN)
        self.assertEqual(out_txn.linked_transaction_id, in_txn.pk)
        self.assertEqual(in_txn.linked_transaction_id, out_txn.pk)
        self.assertEqual(selectors.player_balance(self.source), Decimal(30000))
        self.assertEqual(selectors.player_balance(self.dest), Decimal(20000))

    def test_transfer_cannot_exceed_sources_positive_balance(self):
        self._give_source_credit(10000)
        with self.assertRaises(InvalidStateError):
            services.record_deal_transfer(self.source, self.dest, Decimal(20000), 'too much', self.owner)

    def test_transfer_rejected_when_source_has_no_positive_balance(self):
        # source has no transactions at all — balance is 0, not positive.
        with self.assertRaises(InvalidStateError):
            services.record_deal_transfer(self.source, self.dest, Decimal(1), 'nothing to give', self.owner)

    def test_transfer_rejected_when_source_is_in_debt(self):
        Transaction.objects.create(
            player=self.source, type=Transaction.Type.CHIPS_OUT, amount=Decimal(30000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        with self.assertRaises(InvalidStateError):
            services.record_deal_transfer(self.source, self.dest, Decimal(1000), 'from a debtor', self.owner)

    def test_transfer_can_push_destination_positive(self):
        # No cap on the destination side beyond the source's own positive balance.
        self._give_source_credit(50000)
        services.record_deal_transfer(self.source, self.dest, Decimal(50000), 'full transfer', self.owner)
        self.assertEqual(selectors.player_balance(self.dest), Decimal(50000))

    def test_transfer_requires_a_reason(self):
        self._give_source_credit(10000)
        with self.assertRaises(InvalidStateError):
            services.record_deal_transfer(self.source, self.dest, Decimal(1000), '', self.owner)

    def test_transfer_to_self_is_rejected(self):
        self._give_source_credit(10000)
        with self.assertRaises(InvalidStateError):
            services.record_deal_transfer(self.source, self.source, Decimal(1000), 'to myself', self.owner)

    def test_cashier_cannot_record_a_transfer(self):
        self._give_source_credit(10000)
        with self.assertRaises(AuthorizationError):
            services.record_deal_transfer(self.source, self.dest, Decimal(1000), 'nice try', self.cashier)

    def test_voiding_one_leg_voids_the_linked_leg_too(self):
        self._give_source_credit(50000)
        out_txn, in_txn = services.record_deal_transfer(self.source, self.dest, Decimal(20000), 'settling up', self.owner)
        services.void_transaction(out_txn, self.owner, 'mistaken transfer')
        in_txn.refresh_from_db()
        self.assertTrue(in_txn.is_voided)
        self.assertEqual(in_txn.void_reason, 'mistaken transfer')
        self.assertEqual(selectors.player_balance(self.source), Decimal(50000))
        self.assertEqual(selectors.player_balance(self.dest), Decimal(0))

    def test_cashier_cannot_use_the_transfer_endpoint(self):
        self._give_source_credit(10000)
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/deals/transfer/', {
            'source_player': self.source.id, 'destination_player': self.dest.id,
            'amount': '1000', 'reason': 'nice try',
        })
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_owner_can_transfer_via_api(self):
        self._give_source_credit(10000)
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/deals/transfer/', {
            'source_player': self.source.id, 'destination_player': self.dest.id,
            'amount': '4000', 'reason': 'via api',
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data['out']['type'], Transaction.Type.DEAL_TRANSFER_OUT)
        self.assertEqual(response.data['in']['type'], Transaction.Type.DEAL_TRANSFER_IN)
        self.assertEqual(selectors.player_balance(self.dest), Decimal(4000))


class PlayerDealHistoryTests(APITestCase):
    """
    GET /api/transactions/deal-history/?player=<id> (added 2026-09-28,
    selectors.player_deal_history) — replaces DealTypePickerView.vue's
    former GET /transactions/?player=<id> call, which the generic
    TransactionViewSet never actually filtered by player at all (silently
    ignored), fetching every deal transaction club-wide on every load and
    returning rows with no signed_amount/running_balance for LedgerTable to
    read (NaN Amount/Balance). This endpoint fixes both: real player + type
    filtering server-side, and LedgerEntrySerializer's annotated fields.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='pdh_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='pdh_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.source = Player.objects.create(account_code='PDH 1', display_name='PDH Source')
        self.dest = Player.objects.create(account_code='PDH 2', display_name='PDH Dest')
        Transaction.objects.create(
            player=self.source, type=Transaction.Type.CHIPS_IN, amount=Decimal(50000),
            channel=Transaction.Channel.CHIPS, recorded_by=self.cashier,
        )

    def test_only_this_players_deal_rows_come_back(self):
        services.record_deal_transfer(self.source, self.dest, Decimal(20000), 'settling up', self.owner)
        self.client.force_authenticate(self.owner)
        response = self.client.get(f'/api/transactions/deal-history/?player={self.source.id}')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]['type'], 'DEAL_TRANSFER_OUT')

        response = self.client.get(f'/api/transactions/deal-history/?player={self.dest.id}')
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]['type'], 'DEAL_TRANSFER_IN')

    def test_non_deal_transactions_are_excluded(self):
        # The CHIPS_IN from setUp funding the transfer must not itself appear.
        services.record_deal_transfer(self.source, self.dest, Decimal(20000), 'settling up', self.owner)
        self.client.force_authenticate(self.owner)
        response = self.client.get(f'/api/transactions/deal-history/?player={self.source.id}')
        types = {row['type'] for row in response.data}
        self.assertNotIn('CHIPS_IN', types)

    def test_rows_carry_signed_amount_and_running_balance(self):
        """The exact fields LedgerTable.vue needs — their absence is what showed as NaN."""
        services.record_deal_transfer(self.source, self.dest, Decimal(20000), 'settling up', self.owner)
        self.client.force_authenticate(self.owner)
        response = self.client.get(f'/api/transactions/deal-history/?player={self.source.id}')
        row = response.data[0]
        self.assertEqual(Decimal(str(row['signed_amount'])), Decimal(-20000))
        self.assertEqual(Decimal(str(row['running_balance'])), Decimal(-20000))

    def test_requires_a_player_param(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/transactions/deal-history/')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_non_owner_cannot_view_deal_history(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.get(f'/api/transactions/deal-history/?player={self.source.id}')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class ProfitSplitArrangementTests(APITestCase):
    """
    "Deals" Profit Split (added 2026-09-20) — only the stake side (buy-in
    funding) is actually enforced; the payout-split fields are configuration
    only for now. See ProfitSplitArrangement's docstring and PLAN.md's entry.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner7', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier7', password='x', role=StaffUser.Role.CASHIER)
        self.player = Player.objects.create(account_code='WWI PS1', display_name='Profit Split Player')
        self.game_day = services.open_game_day(70, timezone.now(), self.owner)
        self.fm = FloorManager(name='PS Floor Boss', created_by=self.owner)
        self.fm.set_pin('7777')
        self.fm.save()

    def _buy_in(self, amount):
        return services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(amount), recorded_by=self.cashier,
            game_day=self.game_day, player=self.player,
            floor_manager_id=self.fm.pk, floor_manager_pin='7777',
        )

    # --- creation / validation ---

    def test_cashier_cannot_create_an_arrangement(self):
        with self.assertRaises(AuthorizationError):
            services.create_profit_split_arrangement(
                self.player, self.cashier, house_stake_pct=Decimal(50), cap_amount=Decimal(100000),
            )

    def test_house_stake_pct_out_of_range_is_rejected(self):
        with self.assertRaises(InvalidStateError):
            services.create_profit_split_arrangement(
                self.player, self.owner, house_stake_pct=Decimal(150), cap_amount=Decimal(100000),
            )

    def test_negative_cap_is_rejected(self):
        with self.assertRaises(InvalidStateError):
            services.create_profit_split_arrangement(
                self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(-1),
            )

    def test_one_off_with_an_end_date_is_rejected(self):
        with self.assertRaises(InvalidStateError):
            services.create_profit_split_arrangement(
                self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(100000),
                reset_cadence=ProfitSplitArrangement.ResetCadence.ONE_OFF, ends_at=timezone.now(),
            )

    def test_stake_ratio_payout_method_requires_a_positive_stake(self):
        with self.assertRaises(InvalidStateError):
            services.create_profit_split_arrangement(
                self.player, self.owner, house_stake_pct=Decimal(0), cap_amount=Decimal(0),
                payout_split_method=ProfitSplitArrangement.PayoutSplitMethod.STAKE_RATIO,
            )

    def test_custom_ratio_payout_method_requires_a_percentage(self):
        with self.assertRaises(InvalidStateError):
            services.create_profit_split_arrangement(
                self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(100000),
                payout_split_method=ProfitSplitArrangement.PayoutSplitMethod.CUSTOM_RATIO,
            )

    def test_fixed_payout_method_requires_an_amount(self):
        with self.assertRaises(InvalidStateError):
            services.create_profit_split_arrangement(
                self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(100000),
                payout_split_method=ProfitSplitArrangement.PayoutSplitMethod.FIXED,
            )

    def test_a_new_arrangement_is_refused_while_one_is_active(self):
        # Revised 2026-12-03: the Owner must end the current deal first (it used to be
        # deactivated automatically when a new one was created).
        first = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(100000),
        )
        with self.assertRaises(InvalidStateError):
            services.create_profit_split_arrangement(
                self.player, self.owner, house_stake_pct=Decimal(30), cap_amount=Decimal(50000),
            )
        first.refresh_from_db()
        self.assertTrue(first.is_active)  # untouched
        self.assertEqual(ProfitSplitArrangement.objects.filter(player=self.player).count(), 1)

    def test_a_new_arrangement_is_allowed_once_the_previous_one_is_ended(self):
        first = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(100000),
        )
        services.deactivate_profit_split_arrangement(first, self.owner)
        second = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(30), cap_amount=Decimal(50000),
        )
        first.refresh_from_db()
        self.assertFalse(first.is_active)
        self.assertIsNotNone(first.deactivated_at)
        self.assertTrue(second.is_active)

    def test_the_api_refuses_a_second_active_deal_with_a_clear_message(self):
        self.client.force_authenticate(self.owner)
        body = {'player': self.player.id, 'house_stake_pct': '50', 'cap_amount': '100000'}
        self.assertEqual(self.client.post('/api/deals/profit-split/', body).status_code, status.HTTP_201_CREATED)
        response = self.client.post('/api/deals/profit-split/', body)
        self.assertGreaterEqual(response.status_code, 400)
        self.assertLess(response.status_code, 500)
        self.assertIn('already has an active deal', str(response.data))

    def test_owner_can_create_via_api(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/deals/profit-split/', {
            'player': self.player.id, 'house_stake_pct': '50', 'cap_amount': '100000',
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)

    def test_cashier_cannot_create_via_api(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/deals/profit-split/', {
            'player': self.player.id, 'house_stake_pct': '50', 'cap_amount': '100000',
        })
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    # --- buy-in stake application ---
    # Revised 2026-09-28: CHIPS_OUT.amount is now ALWAYS the full physical
    # amount (never player_portion — see record_transaction), and the
    # PROFIT_SPLIT_STAKE row is now a real credit (selectors.CREDIT_TYPES)
    # that brings the player's balance back down to what they actually
    # owe, instead of the discount being baked directly into the CHIPS_OUT
    # row. Every test below that used to assert txn.amount == the
    # discounted figure now asserts txn.amount == the full requested
    # amount, plus the resulting player_game_day_balance to prove the
    # discount still lands correctly via the stake credit.

    def test_buy_in_is_split_between_player_and_house(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(1000000),
        )
        txn = self._buy_in(100000)
        self.assertEqual(txn.amount, Decimal(100000))  # full physical amount, not the discount
        stake_txn = Transaction.objects.get(type=Transaction.Type.PROFIT_SPLIT_STAKE, player=self.player)
        self.assertEqual(stake_txn.amount, Decimal(50000))
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(-50000))

    def test_buy_in_split_is_capped(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(20000),
        )
        txn = self._buy_in(100000)
        self.assertEqual(txn.amount, Decimal(100000))  # full physical amount
        # 50% of 100000 = 50000, but capped at 20000.
        stake_txn = Transaction.objects.get(type=Transaction.Type.PROFIT_SPLIT_STAKE, player=self.player)
        self.assertEqual(stake_txn.amount, Decimal(20000))
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(-80000))

    def test_no_arrangement_means_no_split(self):
        txn = self._buy_in(100000)
        self.assertEqual(txn.amount, Decimal(100000))
        self.assertFalse(Transaction.objects.filter(type=Transaction.Type.PROFIT_SPLIT_STAKE).exists())

    def test_deactivated_arrangement_means_no_split(self):
        arrangement = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(1000000),
        )
        services.deactivate_profit_split_arrangement(arrangement, self.owner)
        txn = self._buy_in(100000)
        self.assertEqual(txn.amount, Decimal(100000))

    def test_stake_credit_offsets_the_players_balance(self):
        # Renamed 2026-09-28 (was test_profit_split_stake_never_touches_
        # player_balance_directly, asserting the exact opposite — that was
        # the old, informational-only design). Same 0 end result at 100%
        # stake, reached a completely different way now: a full -50000
        # CHIPS_OUT offset by a real +50000 stake credit, not a single
        # already-discounted CHIPS_OUT of 0.
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(100), cap_amount=Decimal(1000000),
        )
        txn = self._buy_in(50000)
        self.assertEqual(txn.amount, Decimal(50000))  # full amount, even at 100% house stake
        stake_txn = Transaction.objects.get(type=Transaction.Type.PROFIT_SPLIT_STAKE, player=self.player)
        self.assertEqual(stake_txn.amount, Decimal(50000))
        # Entirely house-covered — player's own debt still nets to 0.
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(0))

    def test_cumulative_cap_exhausts_the_arrangement(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(100), cap_amount=Decimal(1000000),
            reset_cadence=ProfitSplitArrangement.ResetCadence.PER_GAME, max_cumulative_value=Decimal(30000),
        )
        first = self._buy_in(20000)
        self.assertEqual(first.amount, Decimal(20000))  # full amount — fully house-covered via its stake credit
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(0))
        second = self._buy_in(20000)
        self.assertEqual(second.amount, Decimal(20000))
        # Only 10000 left of the 30000 cumulative cap; the rest (10000) is on the player.
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(-10000))
        third = self._buy_in(20000)
        self.assertEqual(third.amount, Decimal(20000))
        # Cumulative cap fully exhausted — entirely on the player now, no stake credit at all.
        self.assertFalse(Transaction.objects.filter(pk=third.pk, profit_split_arrangement__isnull=False).exists())
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(-30000))

    def test_per_game_reset_gives_a_fresh_cap_on_a_new_game_day(self):
        # Rewritten 2026-10-02 — the cap now refills per game-day actually
        # opened/played, not on a wall clock (see ResetCadence's comment).
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(100), cap_amount=Decimal(20000),
            reset_cadence=ProfitSplitArrangement.ResetCadence.PER_GAME,
        )
        first = self._buy_in(20000)
        self.assertEqual(first.amount, Decimal(20000))  # full amount
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(0))  # tonight's cap fully used
        # A second buy-in the SAME night gets nothing more from the cap —
        # it's already exhausted for tonight.
        second = self._buy_in(20000)
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(-20000))

        # A new game-day is a fresh period — the cap refills.
        next_game_day = _open_and_assign(self.cashier, 71, timezone.now(), self.owner)
        third = services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(20000), recorded_by=self.cashier,
            game_day=next_game_day, player=self.player,
            floor_manager_id=self.fm.pk, floor_manager_pin='7777',
        )
        self.assertEqual(third.amount, Decimal(20000))
        self.assertEqual(selectors.player_game_day_balance(self.player, next_game_day), Decimal(0))

    def test_max_resets_counts_games_played_not_calendar_periods(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(100), cap_amount=Decimal(20000),
            reset_cadence=ProfitSplitArrangement.ResetCadence.PER_GAME, max_resets=2,
        )
        # Game 1 (periods_elapsed=0 — the current game is never counted
        # against itself) and game 2 (periods_elapsed=1, one prior game
        # played) both still get the stake; a third game is exhausted.
        self._buy_in(20000)
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(0))

        gd2 = _open_and_assign(self.cashier, 72, timezone.now(), self.owner)
        txn2 = services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(20000), recorded_by=self.cashier,
            game_day=gd2, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='7777',
        )
        self.assertTrue(Transaction.objects.filter(pk=txn2.pk, profit_split_arrangement__isnull=False).exists())
        self.assertEqual(selectors.player_game_day_balance(self.player, gd2), Decimal(0))

        gd3 = _open_and_assign(self.cashier, 73, timezone.now(), self.owner)
        txn3 = services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(20000), recorded_by=self.cashier,
            game_day=gd3, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='7777',
        )
        # Third game — max_resets=2 games played (game 1, game 2) reached — exhausted.
        self.assertFalse(Transaction.objects.filter(pk=txn3.pk, profit_split_arrangement__isnull=False).exists())
        self.assertEqual(selectors.player_game_day_balance(self.player, gd3), Decimal(-20000))

    def test_a_night_with_no_stake_activity_does_not_count_as_a_game_played(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(100), cap_amount=Decimal(20000),
            reset_cadence=ProfitSplitArrangement.ResetCadence.PER_GAME, max_resets=1,
        )
        # An empty night (player never buys in) — no stake transaction, so
        # it must not consume a reset.
        _open_and_assign(self.cashier, 74, timezone.now(), self.owner)
        gd2 = _open_and_assign(self.cashier, 75, timezone.now(), self.owner)
        txn = services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(20000), recorded_by=self.cashier,
            game_day=gd2, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='7777',
        )
        self.assertTrue(Transaction.objects.filter(pk=txn.pk, profit_split_arrangement__isnull=False).exists())
        self.assertEqual(selectors.player_game_day_balance(self.player, gd2), Decimal(0))

    def test_end_condition_priority_is_value_then_date_then_resets(self):
        # 2026-10-02, per explicit instruction: total value, then end date,
        # then number of games — whichever is hit first is reported, even
        # when several are already satisfied at once. max_cumulative_value=0
        # is trivially satisfied (0 covered >= 0) without any buy-in, same
        # as ends_at already being in the past — both are true here, so
        # this only proves something if value really does win.
        arrangement = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(100), cap_amount=Decimal(1000000),
            reset_cadence=ProfitSplitArrangement.ResetCadence.PER_GAME,
            ends_at=timezone.now() - timedelta(days=1), max_resets=1, max_cumulative_value=Decimal(0),
        )
        status = selectors.profit_split_status(arrangement, game_day=self.game_day)
        self.assertEqual(status['exhausted_reason'], 'max cumulative value reached')

    def test_ended_arrangement_means_no_split(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(1000000),
            reset_cadence=ProfitSplitArrangement.ResetCadence.PER_GAME, ends_at=timezone.now() - timedelta(days=1),
        )
        txn = self._buy_in(100000)
        self.assertEqual(txn.amount, Decimal(100000))

    # --- linked_transaction pairing (added 2026-09-28) ---

    def test_chips_out_and_its_stake_credit_are_linked_both_ways(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(1000000),
        )
        txn = self._buy_in(100000)
        stake_txn = Transaction.objects.get(type=Transaction.Type.PROFIT_SPLIT_STAKE, player=self.player)
        txn.refresh_from_db()
        self.assertEqual(txn.linked_transaction_id, stake_txn.pk)
        self.assertEqual(stake_txn.linked_transaction_id, txn.pk)

    def test_voiding_the_chips_out_also_voids_its_stake_credit(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(1000000),
        )
        txn = self._buy_in(100000)
        stake_txn = Transaction.objects.get(type=Transaction.Type.PROFIT_SPLIT_STAKE, player=self.player)
        services.void_transaction(txn, self.owner, 'mistaken buy-in')
        stake_txn.refresh_from_db()
        self.assertTrue(stake_txn.is_voided)
        # Nothing left outstanding for this player.
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(0))

    def test_voiding_the_stake_credit_also_voids_its_chips_out(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(1000000),
        )
        txn = self._buy_in(100000)
        stake_txn = Transaction.objects.get(type=Transaction.Type.PROFIT_SPLIT_STAKE, player=self.player)
        services.void_transaction(stake_txn, self.owner, 'mistaken stake')
        txn.refresh_from_db()
        self.assertTrue(txn.is_voided)
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(0))

    def test_no_arrangement_means_no_linked_transaction(self):
        txn = self._buy_in(100000)
        self.assertIsNone(txn.linked_transaction_id)

    # --- chips_room_remaining (added 2026-09-28) ---

    def test_room_uses_stake_ratio_when_it_is_the_tighter_bound(self):
        self.player.chips_limit = Decimal(750000)
        self.player.save()
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(1000000),
        )
        # min(750000 / 0.5, 750000 + 1000000) = min(1500000, 1750000) = 1500000
        self.assertEqual(selectors.chips_room_remaining(self.player, self.game_day), Decimal(1500000))

    def test_room_uses_remaining_cap_when_it_is_the_tighter_bound(self):
        self.player.chips_limit = Decimal(2000000)
        self.player.save()
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(500000),
        )
        # min(2000000 / 0.5, 2000000 + 500000) = min(4000000, 2500000) = 2500000
        self.assertEqual(selectors.chips_room_remaining(self.player, self.game_day), Decimal(2500000))

    def test_room_stays_correct_across_multiple_buy_ins_then_reaches_exactly_zero(self):
        # Real buy-ins (not raw Transaction rows) — this proves the figure
        # this function predicts BEFORE each buy-in is exactly how much
        # more record_transaction's own chips_limit gate actually allows,
        # not just a formula that happens to match on paper. See
        # PLAN.md's dated entry for why an earlier version of this
        # (effective_chips_limit, since removed) got this wrong once any
        # buy-in had partially consumed the deal's cap.
        self.player.chips_limit = Decimal(750000)
        self.player.save()
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(1000000),
        )
        self._buy_in(600000)  # house covers 300000, player owes 300000
        # L'=750000-300000=450000, A'=1000000-300000=700000
        # room = min(450000/0.5, 450000+700000) = min(900000, 1150000) = 900000
        self.assertEqual(selectors.chips_room_remaining(self.player, self.game_day), Decimal(900000))

        # Taking exactly the predicted room lands the player EXACTLY at
        # their real limit — must succeed, not be blocked.
        self._buy_in(900000)  # house covers 450000, player owes 450000 more (total debt 750000)
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(-750000))
        # L'=750000-750000=0 — no more room at all, regardless of leftover cap.
        self.assertEqual(selectors.chips_room_remaining(self.player, self.game_day), Decimal(0))

    def test_room_is_plain_remaining_limit_without_an_arrangement(self):
        self.player.chips_limit = Decimal(750000)
        self.player.save()
        self.assertEqual(selectors.chips_room_remaining(self.player, self.game_day), Decimal(750000))
        self._buy_in(300000)
        self.assertEqual(selectors.chips_room_remaining(self.player, self.game_day), Decimal(450000))

    def test_room_rounds_down_never_up(self):
        # 1 / 0.6 = 1.67 — rounding to nearest would advertise ₦2, which a
        # real ₦2 buy-in would then push ₦1 over the limit.
        self.player.chips_limit = Decimal(1)
        self.player.save()
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(40), cap_amount=Decimal(1000000),
        )
        self.assertEqual(selectors.chips_room_remaining(self.player, self.game_day), Decimal(1))

    # --- 0026 backfill of pre-redesign stake pairs ---

    def _old_style_pair(self, arrangement, chips_out_amount, stake_amount):
        chips_out = Transaction.objects.create(
            game_day=self.game_day, player=self.player, type=Transaction.Type.CHIPS_OUT,
            amount=Decimal(chips_out_amount), channel=Transaction.Channel.CASHIER,
            recorded_by=self.cashier, profit_split_arrangement=arrangement,
        )
        stake = Transaction.objects.create(
            game_day=self.game_day, player=self.player, type=Transaction.Type.PROFIT_SPLIT_STAKE,
            amount=Decimal(stake_amount), channel=Transaction.Channel.DEAL,
            recorded_by=self.cashier, profit_split_arrangement=arrangement,
        )
        return chips_out, stake

    def _run_backfill(self):
        import importlib
        from django.apps import apps
        importlib.import_module('gaming.migrations.0026_backfill_profit_split_stake_pairs').backfill(apps, None)

    def test_backfill_restores_full_chips_out_and_links_the_pair(self):
        arrangement = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(10000000),
        )
        chips_out, stake = self._old_style_pair(arrangement, 250000, 250000)
        self._run_backfill()
        chips_out.refresh_from_db()
        stake.refresh_from_db()
        self.assertEqual(chips_out.amount, Decimal(500000))
        self.assertEqual(chips_out.linked_transaction_id, stake.pk)
        self.assertEqual(stake.linked_transaction_id, chips_out.pk)
        # Same net debt the old design gave: the reduced 250000.
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(-250000))

    def test_backfill_pairs_each_stake_with_its_own_buy_in(self):
        arrangement = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(10000000),
        )
        first_out, first_stake = self._old_style_pair(arrangement, 250000, 250000)
        second_out, second_stake = self._old_style_pair(arrangement, 500000, 500000)
        self._run_backfill()
        for out, stake, full in ((first_out, first_stake, 500000), (second_out, second_stake, 1000000)):
            out.refresh_from_db()
            self.assertEqual(out.amount, Decimal(full))
            self.assertEqual(out.linked_transaction_id, stake.pk)
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(-750000))

    def test_backfill_voids_the_stake_of_an_already_voided_buy_in(self):
        arrangement = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(10000000),
        )
        chips_out, stake = self._old_style_pair(arrangement, 250000, 250000)
        Transaction.objects.filter(pk=chips_out.pk).update(is_voided=True, void_reason='old void')
        self._run_backfill()
        stake.refresh_from_db()
        self.assertTrue(stake.is_voided)
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(0))

    def test_backfill_leaves_already_linked_pairs_alone(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(10000000),
        )
        txn = self._buy_in(100000)
        self._run_backfill()
        txn.refresh_from_db()
        self.assertEqual(txn.amount, Decimal(100000))

    def test_room_is_none_without_a_chips_limit_set(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(1000000),
        )
        self.assertIsNone(selectors.chips_room_remaining(self.player, self.game_day))

    def test_seated_players_endpoint_shows_room_remaining(self):
        self.player.chips_limit = Decimal(750000)
        self.player.save()
        services.seat_player(self.game_day, self.owner, player=self.player)
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(1000000),
        )
        self.client.force_authenticate(self.cashier)
        response = self.client.get(f'/api/game-days/{self.game_day.id}/players/')
        row = next(r for r in response.data if r['id'] == self.player.id)
        self.assertEqual(Decimal(str(row['chips_room_remaining'])), Decimal(1500000))
        self.assertEqual(Decimal(str(row['chips_limit'])), Decimal(750000))  # unchanged, still the real number

    # --- status endpoint ---

    def test_status_endpoint_returns_none_without_an_arrangement(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get(f'/api/deals/profit-split/{self.player.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsNone(response.data)

    def test_status_endpoint_reflects_cumulative_covered(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(1000000),
        )
        self._buy_in(100000)
        self.client.force_authenticate(self.owner)
        response = self.client.get(f'/api/deals/profit-split/{self.player.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(Decimal(str(response.data['cumulative_covered'])), Decimal(50000))
        self.assertFalse(response.data['is_exhausted'])

    def test_deactivate_via_api(self):
        arrangement = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(1000000),
        )
        self.client.force_authenticate(self.owner)
        response = self.client.post(f'/api/deals/profit-split/{arrangement.pk}/deactivate/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data['is_active'])

    # --- bulk active-arrangements endpoint (2026-09-23, feeds the web
    # Deals player list's "active" badge without an N+1 per-player call) ---

    def test_active_arrangements_endpoint_lists_only_active_ones(self):
        other = Player.objects.create(account_code='WWI PS2', display_name='Other Player')
        active = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(100000),
        )
        ended = services.create_profit_split_arrangement(
            other, self.owner, house_stake_pct=Decimal(30), cap_amount=Decimal(50000),
        )
        services.deactivate_profit_split_arrangement(ended, self.owner)

        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/deals/profit-split/active/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = [row['id'] for row in response.data]
        self.assertEqual(ids, [active.pk])

    def test_cashier_cannot_view_active_arrangements(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/deals/profit-split/active/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_accountant_can_view_active_arrangements(self):
        """Broadened 2026-09-25 — feeds the Players table's own 'Deal' icon column, a shared page."""
        accountant = StaffUser.objects.create_user(username='ps_acct', password='x', role=StaffUser.Role.ACCOUNTANT)
        self.client.force_authenticate(accountant)
        response = self.client.get('/api/deals/profit-split/active/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    # --- by-arrangement-id status (2026-10-02, for the Deals ledger's "click Deal ID" pop-up) ---

    def test_arrangement_status_by_id_works_even_once_inactive(self):
        arrangement = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(100000),
        )
        services.deactivate_profit_split_arrangement(arrangement, self.owner)

        self.client.force_authenticate(self.owner)
        response = self.client.get(f'/api/deals/profit-split/arrangement/{arrangement.pk}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['arrangement']['id'], arrangement.pk)

    def test_cashier_cannot_view_arrangement_status_by_id(self):
        arrangement = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(100000),
        )
        self.client.force_authenticate(self.cashier)
        response = self.client.get(f'/api/deals/profit-split/arrangement/{arrangement.pk}/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class ProfitSplitReturnTests(APITestCase):
    """
    "SPA In" (added 2026-10-02) — the payout-side counterpart to the stake
    side's "SPA Out", exercised in ProfitSplitArrangementTests above. Terms
    confirmed with the user via a worked example (buy-in ₦500,000; deal
    stake 40%, capped at ₦100,000/game; ₦800,000 returned) — see
    services._compute_profit_split_return's own docstring and PLAN.md's
    dated entry for the full confirmation.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner_spa', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier_spa', password='x', role=StaffUser.Role.CASHIER)
        self.player = Player.objects.create(account_code='WWI SPA1', display_name='SPA Player')
        self.game_day = services.open_game_day(80, timezone.now(), self.owner)
        self.fm = FloorManager(name='SPA Floor Boss', created_by=self.owner)
        self.fm.set_pin('8888')
        self.fm.save()
        # "Chips returned can never exceed chips issued" is a GAME-DAY-WIDE
        # ceiling (gaming.services.record_transaction), not per-player — a
        # player can legitimately cash out more than their own buy-in (won
        # off other players at the table). An opponent with a large enough
        # stack of their own keeps every test below's cash-out figures
        # (well under this) from tripping that unrelated check.
        opponent = Player.objects.create(account_code='WWI SPA2', display_name='SPA Opponent')
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(2000000), recorded_by=self.cashier,
            game_day=self.game_day, player=opponent, floor_manager_id=self.fm.pk, floor_manager_pin='8888',
        )

    def _buy_in(self, amount):
        return services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(amount), recorded_by=self.cashier,
            game_day=self.game_day, player=self.player,
            floor_manager_id=self.fm.pk, floor_manager_pin='8888',
        )

    def _cash_out(self, amount):
        return services.record_transaction(
            type=Transaction.Type.CHIPS_IN, amount=Decimal(amount), recorded_by=self.cashier,
            game_day=self.game_day, player=self.player,
            floor_manager_id=self.fm.pk, floor_manager_pin='8888',
        )

    def test_worked_example_after_buyin_stake_ratio(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(40), cap_amount=Decimal(100000),
        )
        self._buy_in(500000)  # house covers min(40% * 500000, 100000) = 100000
        cash_out_txn = self._cash_out(800000)
        self.assertEqual(cash_out_txn.amount, Decimal(800000))  # full physical amount
        return_txn = Transaction.objects.get(type=Transaction.Type.PROFIT_SPLIT_RETURN, player=self.player)
        # Profit = 800000 - 500000 = 300000; house's WRITTEN stake % (40%), not the
        # smaller share actually covered after the cap (20%): 40% * 300000 = 120000.
        self.assertEqual(return_txn.amount, Decimal(120000))
        self.assertEqual(return_txn.linked_transaction_id, cash_out_txn.pk)
        self.assertEqual(cash_out_txn.linked_transaction_id, return_txn.pk)
        # -500000 (buy-in) + 100000 (stake credit) + 800000 (cash-out) - 120000 (SPA In)
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(280000))

    def test_before_buyin_basis_applies_to_the_whole_return(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(40), cap_amount=Decimal(100000),
            payout_basis=ProfitSplitArrangement.PayoutBasis.BEFORE_BUYIN,
        )
        self._buy_in(500000)
        self._cash_out(800000)
        return_txn = Transaction.objects.get(type=Transaction.Type.PROFIT_SPLIT_RETURN, player=self.player)
        self.assertEqual(return_txn.amount, Decimal(320000))  # 40% of the full 800000

    def test_custom_ratio_method(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(40), cap_amount=Decimal(100000),
            payout_split_method=ProfitSplitArrangement.PayoutSplitMethod.CUSTOM_RATIO, custom_ratio_pct=Decimal(25),
        )
        self._buy_in(500000)
        self._cash_out(800000)
        return_txn = Transaction.objects.get(type=Transaction.Type.PROFIT_SPLIT_RETURN, player=self.player)
        self.assertEqual(return_txn.amount, Decimal(75000))  # 25% of the 300000 profit

    def test_fixed_method_is_a_threshold_not_a_subtraction(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(40), cap_amount=Decimal(100000),
            payout_split_method=ProfitSplitArrangement.PayoutSplitMethod.FIXED,
            fixed_amount=Decimal(50000), fixed_offset=Decimal(200000),
        )
        self._buy_in(500000)
        # Profit (150000) doesn't exceed the 200000 offset — house takes nothing.
        self._cash_out(650000)
        self.assertFalse(Transaction.objects.filter(type=Transaction.Type.PROFIT_SPLIT_RETURN).exists())
        # Profit now 300000, over the offset — house takes the flat fixed_amount, not fixed_amount - offset.
        self._cash_out(150000)
        return_txn = Transaction.objects.get(type=Transaction.Type.PROFIT_SPLIT_RETURN, player=self.player)
        self.assertEqual(return_txn.amount, Decimal(50000))

    def test_losing_night_after_buyin_basis_takes_no_cut(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(40), cap_amount=Decimal(100000),
        )
        self._buy_in(500000)
        txn = self._cash_out(300000)  # below the buy-in — no profit
        self.assertEqual(txn.amount, Decimal(300000))
        self.assertFalse(Transaction.objects.filter(type=Transaction.Type.PROFIT_SPLIT_RETURN).exists())

    def test_partial_cash_outs_total_the_same_as_one_full_return(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(40), cap_amount=Decimal(1000000),
        )
        self._buy_in(200000)
        self._cash_out(500000)  # profit so far 300000, target 40% = 120000
        self._cash_out(300000)  # profit now 600000, target 240000, minus 120000 already taken = 120000
        total_returned = sum(
            Transaction.objects.filter(
                type=Transaction.Type.PROFIT_SPLIT_RETURN, player=self.player,
            ).values_list('amount', flat=True),
            Decimal(0),
        )
        self.assertEqual(total_returned, Decimal(240000))  # same as 40% of a single 800000-on-200000 cash-out

    def test_no_active_arrangement_means_no_cut(self):
        txn = self._cash_out(800000)
        self.assertEqual(txn.amount, Decimal(800000))
        self.assertFalse(Transaction.objects.filter(type=Transaction.Type.PROFIT_SPLIT_RETURN).exists())

    def test_payout_turned_off_stores_as_zero_percent_and_takes_no_cut(self):
        # Matches how DealProfitSplitView.vue saves "Payout off" — CUSTOM_RATIO
        # at 0%, no special-casing needed in _compute_profit_split_return.
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(40), cap_amount=Decimal(100000),
            payout_split_method=ProfitSplitArrangement.PayoutSplitMethod.CUSTOM_RATIO, custom_ratio_pct=Decimal(0),
        )
        self._buy_in(500000)
        self._cash_out(800000)
        self.assertFalse(Transaction.objects.filter(type=Transaction.Type.PROFIT_SPLIT_RETURN).exists())

    def test_void_cascades_from_cash_out_to_its_profit_split_return(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(40), cap_amount=Decimal(100000),
        )
        self._buy_in(500000)
        cash_out_txn = self._cash_out(800000)
        return_txn = Transaction.objects.get(type=Transaction.Type.PROFIT_SPLIT_RETURN, player=self.player)

        services.void_transaction(cash_out_txn, self.owner, 'test void')

        cash_out_txn.refresh_from_db()
        return_txn.refresh_from_db()
        self.assertTrue(cash_out_txn.is_voided)
        self.assertTrue(return_txn.is_voided)


class DealsLedgerTests(APITestCase):
    """
    Owner-only Ledgers -> Deals page (added 2026-10-02) — see
    gaming.selectors.deals_ledger_summary/deals_ledger_detail and
    gaming.views.DealsLedgerView/DealsLedgerDetailView.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner_dl', password='x', role=StaffUser.Role.OWNER)
        self.accountant = StaffUser.objects.create_user(
            username='acct_dl', password='x', role=StaffUser.Role.ACCOUNTANT,
        )
        self.cashier = StaffUser.objects.create_user(username='cashier_dl', password='x', role=StaffUser.Role.CASHIER)
        self.player = Player.objects.create(account_code='WWI DL1', display_name='Deal Player')
        self.quiet_game_day = _open_and_assign(self.cashier, 90, timezone.now(), self.owner)  # no Profit Split activity at all
        self.game_day = _open_and_assign(self.cashier, 91, timezone.now(), self.owner)
        self.fm = FloorManager(name='DL Floor Boss', created_by=self.owner)
        self.fm.set_pin('9999')
        self.fm.save()
        # See ProfitSplitReturnTests.setUp's own comment — the "chips
        # returned can't exceed chips issued" check is game-day-wide.
        opponent = Player.objects.create(account_code='WWI DL2', display_name='Deal Opponent')
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(2000000), recorded_by=self.cashier,
            game_day=self.game_day, player=opponent, floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )
        self.arrangement = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(40), cap_amount=Decimal(100000),
        )
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(500000), recorded_by=self.cashier,
            game_day=self.game_day, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )
        services.record_transaction(
            type=Transaction.Type.CHIPS_IN, amount=Decimal(800000), recorded_by=self.cashier,
            game_day=self.game_day, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )
        # SPA Out = 100000 (stake capped), SPA In = 120000 (40% of 300000 profit)

    def test_summary_only_lists_game_days_with_profit_split_activity(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/deals/ledger/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        game_day_ids = [row['game_day_id'] for row in response.data]
        self.assertEqual(game_day_ids, [self.game_day.id])  # the quiet game-day is excluded

    def test_summary_stake_roi_net(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/deals/ledger/')
        row = response.data[0]
        self.assertEqual(Decimal(row['stake_total']), Decimal(100000))
        self.assertEqual(Decimal(row['roi_total']), Decimal(120000))
        self.assertEqual(Decimal(row['net']), Decimal(-20000))  # Stake - ROI, can be negative

    def test_detail_row_figures(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get(f'/api/deals/ledger/{self.game_day.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        row = response.data[0]
        self.assertEqual(row['player_name'], 'Deal Player')
        self.assertEqual(row['arrangement_id'], self.arrangement.pk)
        self.assertEqual(Decimal(row['chips']), Decimal(500000))
        self.assertEqual(Decimal(row['cash_out']), Decimal(800000))
        self.assertEqual(Decimal(row['spa']), Decimal(100000))
        self.assertEqual(Decimal(row['roi']), Decimal(120000))

    def test_detail_for_a_quiet_game_day_is_empty(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get(f'/api/deals/ledger/{self.quiet_game_day.id}/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, [])

    def test_accountant_cannot_view_the_deals_ledger(self):
        self.client.force_authenticate(self.accountant)
        response = self.client.get('/api/deals/ledger/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_cashier_cannot_view_the_deals_ledger(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/deals/ledger/')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_dashboard_deals_roi_is_spa_in_minus_spa_out(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/dashboard/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(Decimal(response.data['deals_roi_this_month']), Decimal(20000))  # 120000 - 100000

    def test_dashboard_deals_roi_excludes_a_crossing_game_days_activity_from_the_wrong_month(self):
        now = timezone.localtime(timezone.now())
        last_month_start = (now.replace(day=1) - timedelta(days=1)).replace(
            day=1, hour=12, minute=0, second=0, microsecond=0,
        )
        crossing_game_day = _open_and_assign(self.cashier, 92, last_month_start, self.owner)
        crossing_opponent = Player.objects.create(account_code='WWI DL3', display_name='Crossing Opponent')
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(2000000), recorded_by=self.cashier,
            game_day=crossing_game_day, player=crossing_opponent, floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )
        crossing_player = Player.objects.create(account_code='WWI DL4', display_name='Crossing Player')
        services.create_profit_split_arrangement(
            crossing_player, self.owner, house_stake_pct=Decimal(40), cap_amount=Decimal(100000),
        )
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(500000), recorded_by=self.cashier,
            game_day=crossing_game_day, player=crossing_player, floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )
        services.record_transaction(
            type=Transaction.Type.CHIPS_IN, amount=Decimal(800000), recorded_by=self.cashier,
            game_day=crossing_game_day, player=crossing_player, floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )
        # Force this game-day's own transactions into "this month" — as if
        # the whole night actually happened well after midnight — to prove
        # attribution follows the game-day's own started_at, not these.
        Transaction.objects.filter(game_day=crossing_game_day).update(created_at=timezone.now())

        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/dashboard/')
        # Unchanged from the base fixture's 20000 — this crossing game-day
        # has the identical SPA Out/In (100000/120000) but must NOT add on
        # top, since it belongs to last month.
        self.assertEqual(Decimal(response.data['deals_roi_this_month']), Decimal(20000))


class StartGameDayFlowTests(APITestCase):
    """
    Game/Table/Buy-in selection at open (added 2026-09-21) — see
    PLAN.md's "Game/Table selection + two-step chip custody" entry.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='sgd_owner', password='x', role=StaffUser.Role.OWNER)
        # Distinct from the seeded "Texas Hold'em"/"Omaha" rows (see
        # gaming/migrations/0011_seed_games_and_tables.py) — Game.name is
        # globally unique, and those already exist in every test schema.
        self.game = Game.objects.create(name='Test Game — Start Flow')
        self.table = Table.objects.create(game=self.game, name='Main Table', default_buy_in=Decimal(500000))

    def test_game_day_can_still_be_opened_without_any_of_the_three(self):
        """Backward compatible — every game-day before this change had none of these."""
        game_day = services.open_game_day(100, timezone.now(), self.owner)
        self.assertIsNone(game_day.game)
        self.assertIsNone(game_day.table)
        self.assertIsNone(game_day.buy_in_amount)

    def test_buy_in_amount_defaults_from_the_table_when_omitted(self):
        game_day = services.open_game_day(101, timezone.now(), self.owner, game=self.game, table=self.table)
        self.assertEqual(game_day.buy_in_amount, Decimal(500000))

    def test_buy_in_amount_can_override_the_tables_default(self):
        """Independent choice each night, with a pre-filled default — confirmed, not a hard rule."""
        game_day = services.open_game_day(
            102, timezone.now(), self.owner, game=self.game, table=self.table, buy_in_amount=Decimal(100000),
        )
        self.assertEqual(game_day.buy_in_amount, Decimal(100000))

    def test_open_via_api_with_game_and_table(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            '/api/game-days/open/', {'number': 103, 'game_id': self.game.id, 'table_id': self.table.id},
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['game'], self.game.id)
        self.assertEqual(response.data['table'], self.table.id)
        self.assertEqual(Decimal(str(response.data['buy_in_amount'])), Decimal(500000))

    def test_games_and_tables_are_listed_read_only(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/games/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn(self.game.name, [row['name'] for row in response.data])

        response = self.client.get(f'/api/tables/?game={self.game.id}')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([row['id'] for row in response.data], [self.table.id])




class ClubSettingsModelTests(TestCase):
    """ClubSettings.load() — the pk=1 singleton convention. Added 2026-09-23
    alongside the "Settings" screen — see ClubSettings' own docstring."""

    def test_load_creates_the_row_with_documented_defaults(self):
        self.assertFalse(ClubSettings.objects.exists())
        obj = ClubSettings.load()
        self.assertEqual(obj.pk, 1)
        self.assertTrue(obj.require_approval_open_game_day)
        self.assertTrue(obj.require_approval_close_game_day)
        self.assertTrue(obj.require_approval_issue_chips)
        self.assertTrue(obj.require_approval_return_chips)
        self.assertTrue(obj.require_approval_add_tip)
        self.assertTrue(obj.require_approval_add_rake)
        self.assertEqual(obj.payout_auto_approve_threshold, Decimal('500000'))

    def test_load_is_a_true_singleton(self):
        first = ClubSettings.load()
        first.require_approval_open_game_day = False
        first.save()
        second = ClubSettings.load()
        self.assertEqual(second.pk, 1)
        self.assertFalse(second.require_approval_open_game_day)
        self.assertEqual(ClubSettings.objects.count(), 1)


class RequireApprovalTogglesTests(APITestCase):
    """
    ClubSettings.require_approval_* — each toggle governs whether its
    action needs an Owner-or-Floor-Manager (or Floor-Manager-only) PIN at
    all. Off doesn't touch anything else about the action — see
    gaming.services.open_game_day/close_game_day/record_transaction.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='rat_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='rat_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.fm = FloorManager(name='RAT Floor Boss', created_by=self.owner)
        self.fm.set_pin('7777')
        self.fm.save()

    def test_open_game_day_requires_pin_by_default(self):
        with self.assertRaises(AuthorizationError):
            services.open_game_day(200, timezone.now(), self.cashier)

    def test_open_game_day_needs_no_pin_once_disabled(self):
        settings_obj = ClubSettings.load()
        settings_obj.require_approval_open_game_day = False
        settings_obj.save()
        gd = services.open_game_day(201, timezone.now(), self.cashier)
        self.assertIsNone(gd.opened_by)
        self.assertIsNone(gd.opened_by_floor_manager)

    def test_ordinary_close_needs_no_pin_once_disabled(self):
        settings_obj = ClubSettings.load()
        settings_obj.require_approval_close_game_day = False
        settings_obj.save()
        gd = services.open_game_day(202, timezone.now(), self.owner)
        closed = services.close_game_day(gd, self.cashier)  # no floor_manager_id/pin at all
        self.assertEqual(closed.status, GameDay.Status.CLOSED)
        self.assertIsNone(closed.closed_by_floor_manager)

    def test_discrepancy_close_still_requires_sign_off_even_when_disabled(self):
        """The toggle only streamlines the ROUTINE close — a chip
        discrepancy is a genuine anomaly and always needs sign-off."""
        settings_obj = ClubSettings.load()
        settings_obj.require_approval_close_game_day = False
        settings_obj.save()
        gd = services.open_game_day(203, timezone.now(), self.owner)
        player = Player.objects.create(account_code='WWI 200', display_name='Discrepancy Player')
        services.seat_player(gd, self.owner, player=player)
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(500000), recorded_by=self.cashier,
            game_day=gd, player=player, floor_manager_id=self.fm.pk, floor_manager_pin='7777',
        )
        services.leave_table(gd, player, operator=self.cashier)  # left with chips still out — the discrepancy
        with self.assertRaises(AuthorizationError):
            services.close_game_day(gd, self.cashier, discrepancy_reason='Player walked with chips.')
        # Sign off with the FM PIN still works, exactly as before this toggle existed.
        closed = services.close_game_day(
            gd, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='7777',
            discrepancy_reason='Player walked with chips.',
        )
        self.assertEqual(closed.status, GameDay.Status.CLOSED)

    def _open_and_seat(self, number):
        gd = services.open_game_day(number, timezone.now(), self.owner)
        player = Player.objects.create(account_code=f'WWI {number}', display_name=f'Player {number}')
        services.seat_player(gd, self.owner, player=player)
        return gd, player

    def test_payment_cash_always_requires_a_pin_regardless_of_toggles(self):
        """PAYMENT_CASH has no toggle at all — turning every other toggle
        (including issue chips) off must not affect it."""
        settings_obj = ClubSettings.load()
        settings_obj.require_approval_issue_chips = False
        settings_obj.require_approval_return_chips = False
        settings_obj.require_approval_add_tip = False
        settings_obj.require_approval_add_rake = False
        settings_obj.save()
        gd, player = self._open_and_seat(210)
        with self.assertRaises(AuthorizationError):
            services.record_transaction(
                type=Transaction.Type.PAYMENT_CASH, amount=Decimal(1000), recorded_by=self.cashier,
                game_day=gd, player=player,
            )

    def test_issue_chips_needs_no_pin_once_disabled(self):
        settings_obj = ClubSettings.load()
        settings_obj.require_approval_issue_chips = False
        settings_obj.save()
        gd, player = self._open_and_seat(214)
        txn = services.record_transaction(  # no PIN supplied at all
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(50000), recorded_by=self.cashier,
            game_day=gd, player=player,
        )
        self.assertIsNotNone(txn.pk)

    def test_issue_chips_still_requires_a_pin_by_default(self):
        gd, player = self._open_and_seat(215)
        with self.assertRaises(AuthorizationError):
            services.record_transaction(
                type=Transaction.Type.CHIPS_OUT, amount=Decimal(50000), recorded_by=self.cashier,
                game_day=gd, player=player,
            )

    def test_return_chips_needs_no_pin_once_disabled(self):
        settings_obj = ClubSettings.load()
        settings_obj.require_approval_return_chips = False
        settings_obj.save()
        gd, player = self._open_and_seat(211)
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(50000), recorded_by=self.cashier,
            game_day=gd, player=player, floor_manager_id=self.fm.pk, floor_manager_pin='7777',
        )
        txn = services.record_transaction(  # no PIN supplied at all
            type=Transaction.Type.CHIPS_IN, amount=Decimal(20000), recorded_by=self.cashier,
            game_day=gd, player=player,
        )
        self.assertIsNotNone(txn.pk)

    def test_add_tip_needs_no_pin_once_disabled(self):
        settings_obj = ClubSettings.load()
        settings_obj.require_approval_add_tip = False
        settings_obj.save()
        gd, player = self._open_and_seat(212)
        # Headroom for the tip below (added 2026-09-28 alongside the new
        # rake/tip-can't-exceed-chips-issued check) — this test is about the
        # PIN toggle, not chip-count integrity.
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(50000), recorded_by=self.cashier,
            game_day=gd, player=player, floor_manager_id=self.fm.pk, floor_manager_pin='7777',
        )
        txn = services.record_transaction(
            type=Transaction.Type.TIP, amount=Decimal(5000), recorded_by=self.cashier,
            game_day=gd, tip_category=Transaction.TipCategory.SERVICE_STAFF,
        )
        self.assertIsNotNone(txn.pk)

    def test_add_rake_needs_no_pin_once_disabled(self):
        settings_obj = ClubSettings.load()
        settings_obj.require_approval_add_rake = False
        settings_obj.save()
        gd, player = self._open_and_seat(213)
        # Headroom for the rake below — see test_add_tip_needs_no_pin_once_disabled.
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(50000), recorded_by=self.cashier,
            game_day=gd, player=player, floor_manager_id=self.fm.pk, floor_manager_pin='7777',
        )
        txn = services.record_transaction(
            type=Transaction.Type.RAKE, amount=Decimal(15000), recorded_by=self.cashier, game_day=gd,
        )
        self.assertIsNotNone(txn.pk)


class CashierCanInitiatePayoutToggleTests(APITestCase):
    """
    ClubSettings.cashier_can_initiate_payout (Owner-only, default True,
    added 2026-09-27) — off rejects a Cashier's call to initiate_payout
    outright, before any other check. Owner's own initiate_direct_payout
    is a separate flow, never affected.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='ccip_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='ccip_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.player = Player.objects.create(account_code='CCIP 1', display_name='CCIP Player')
        PlayerBankAccount.objects.create(
            player=self.player, bank_name='GTBank', bank_code='058', account_number='0123456700',
            account_name='CCIP Player', is_default=True,
        )
        self.gd = services.open_game_day(260, timezone.now(), self.owner)
        services.seat_player(self.gd, self.owner, player=self.player)
        services.leave_table(self.gd, self.player, operator=self.cashier)
        Transaction.objects.create(
            game_day=self.gd, player=self.player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(50000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )

    def test_cashier_blocked_when_disabled(self):
        settings_obj = ClubSettings.load()
        settings_obj.cashier_can_initiate_payout = False
        settings_obj.save()
        with self.assertRaises(AuthorizationError):
            services.initiate_payout(self.player, Decimal(50000), self.cashier, game_day=self.gd)

    def test_cashier_allowed_by_default(self):
        _disable_payout_auto_approval()
        payout = services.initiate_payout(self.player, Decimal(50000), self.cashier, game_day=self.gd)
        self.assertIsNotNone(payout.pk)

    def test_toggle_off_does_not_affect_owner_direct_payout(self):
        settings_obj = ClubSettings.load()
        settings_obj.cashier_can_initiate_payout = False
        settings_obj.save()
        # A separate lifetime-balance credit, independent of tonight's game-day.
        Transaction.objects.create(
            game_day=None, player=self.player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(10000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        txn = services.initiate_direct_payout(self.player, Decimal(10000), self.owner)
        self.assertIsNotNone(txn.pk)


class MinimumPlayerTimeTests(APITestCase):
    """
    ClubSettings.observe_min_player_time / min_player_time_minutes (Owner-
    or-Floor-Manager-editable, off by default, added 2026-09-27) — a
    player can leave the table any time, but chips can't be RETURNED
    (CHIPS_IN) for them until min_player_time_minutes have passed since
    they were seated, unless a Floor Manager PIN overrides it.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='mpt_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='mpt_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.fm = FloorManager(name='MPT Floor Boss', created_by=self.owner)
        self.fm.set_pin('9999')
        self.fm.save()
        self.gd = services.open_game_day(270, timezone.now(), self.owner)
        # Isolates the min-player-time gate from the separate, pre-existing
        # require_approval_return_chips toggle (default True — would
        # otherwise demand a PIN on every test here regardless of this
        # feature). test_one_pin_satisfies_both... turns it back on deliberately.
        settings_obj = ClubSettings.load()
        settings_obj.require_approval_return_chips = False
        settings_obj.save()

    def _seat(self, code, seated_minutes_ago):
        player = Player.objects.create(account_code=code, display_name=code)
        services.seat_player(self.gd, self.owner, player=player)
        seat = GameDayPlayer.objects.get(game_day=self.gd, player=player)
        seat.added_at = timezone.now() - timedelta(minutes=seated_minutes_ago)
        seat.save(update_fields=['added_at'])
        Transaction.objects.create(
            game_day=self.gd, player=player, type=Transaction.Type.CHIPS_OUT, amount=Decimal(100000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        return player

    def test_off_by_default_no_gate_at_all(self):
        player = self._seat('MPT 1', seated_minutes_ago=1)  # just sat down
        txn = services.record_transaction(  # no PIN supplied — off means off
            type=Transaction.Type.CHIPS_IN, amount=Decimal(50000), recorded_by=self.cashier,
            game_day=self.gd, player=player,
        )
        self.assertIsNotNone(txn.pk)

    def test_blocked_before_minimum_time_without_a_pin(self):
        settings_obj = ClubSettings.load()
        settings_obj.observe_min_player_time = True
        settings_obj.min_player_time_minutes = 240
        settings_obj.save()
        player = self._seat('MPT 2', seated_minutes_ago=30)  # well under 240
        with self.assertRaises(AuthorizationError):
            services.record_transaction(
                type=Transaction.Type.CHIPS_IN, amount=Decimal(50000), recorded_by=self.cashier,
                game_day=self.gd, player=player,
            )

    def test_floor_manager_pin_overrides_it(self):
        settings_obj = ClubSettings.load()
        settings_obj.observe_min_player_time = True
        settings_obj.min_player_time_minutes = 240
        settings_obj.save()
        player = self._seat('MPT 3', seated_minutes_ago=30)
        txn = services.record_transaction(
            type=Transaction.Type.CHIPS_IN, amount=Decimal(50000), recorded_by=self.cashier,
            game_day=self.gd, player=player, floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )
        self.assertIsNotNone(txn.pk)
        self.assertEqual(txn.floor_manager, self.fm)

    def test_allowed_once_minimum_time_has_elapsed(self):
        settings_obj = ClubSettings.load()
        settings_obj.observe_min_player_time = True
        settings_obj.min_player_time_minutes = 240
        settings_obj.save()
        player = self._seat('MPT 4', seated_minutes_ago=241)  # just over the line
        txn = services.record_transaction(  # no PIN supplied
            type=Transaction.Type.CHIPS_IN, amount=Decimal(50000), recorded_by=self.cashier,
            game_day=self.gd, player=player,
        )
        self.assertIsNotNone(txn.pk)

    def test_one_pin_satisfies_both_the_general_toggle_and_the_time_override(self):
        """When require_approval_return_chips is ALSO on, the same single PIN
        covers both requirements — no second prompt."""
        settings_obj = ClubSettings.load()
        settings_obj.observe_min_player_time = True
        settings_obj.min_player_time_minutes = 240
        settings_obj.require_approval_return_chips = True
        settings_obj.save()
        player = self._seat('MPT 5', seated_minutes_ago=30)
        txn = services.record_transaction(
            type=Transaction.Type.CHIPS_IN, amount=Decimal(50000), recorded_by=self.cashier,
            game_day=self.gd, player=player, floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )
        self.assertIsNotNone(txn.pk)

    def test_leaving_the_table_has_no_time_gate_at_all(self):
        settings_obj = ClubSettings.load()
        settings_obj.observe_min_player_time = True
        settings_obj.min_player_time_minutes = 240
        settings_obj.save()
        player = self._seat('MPT 6', seated_minutes_ago=1)
        seat = services.leave_table(self.gd, player, operator=self.cashier)  # should not raise
        self.assertIsNotNone(seat.left_at)

    def test_api_response_flags_requires_floor_manager_pin(self):
        """The frontend needs to tell this apart from any other 403 without
        string-matching the message — see TransactionEntryModal.vue's onSubmit."""
        settings_obj = ClubSettings.load()
        settings_obj.observe_min_player_time = True
        settings_obj.min_player_time_minutes = 240
        settings_obj.save()
        player = self._seat('MPT 7', seated_minutes_ago=5)
        self.client.force_authenticate(self.cashier)
        response = self.client.post('/api/transactions/', {
            'type': 'CHIPS_IN', 'amount': '10000', 'game_day': self.gd.id, 'player': player.id,
        })
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(response.data['requires_floor_manager_pin'])


class MaxChipsIssuablePerTableTests(APITestCase):
    """
    Table.max_chips_issuable (added 2026-09-23, corrected same day) — a
    ceiling on any ONE issuance, not a running/cumulative total: a player
    can buy in at the cap as many times as they like over the night, and
    there's no limit at all on total chips outstanding at once. See
    record_transaction's CHIPS_OUT branch.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='mcit_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='mcit_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.fm = FloorManager(name='MCIT Floor Boss', created_by=self.owner)
        self.fm.set_pin('3333')
        self.fm.save()
        self.game = Game.objects.create(name='Test Game — Max Chips')
        self.table = Table.objects.create(
            game=self.game, name='Capped Table', default_buy_in=Decimal(100000),
            max_chips_issuable=Decimal(300000),
        )
        # buy_in_amount=0 (falsy) — otherwise seat_player's own auto buy-in
        # (see its docstring) would issue the table's default_buy_in to
        # each seated player below, throwing off this test's own amounts.
        self.game_day = services.open_game_day(
            220, timezone.now(), self.owner, game=self.game, table=self.table, buy_in_amount=Decimal(0),
        )
        self.p1 = Player.objects.create(account_code='WWI 220', display_name='Capped Player One')
        self.p2 = Player.objects.create(account_code='WWI 221', display_name='Capped Player Two')
        services.seat_player(self.game_day, self.owner, player=self.p1)
        services.seat_player(self.game_day, self.owner, player=self.p2)

    def _chips_out(self, player, amount):
        return services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(amount), recorded_by=self.cashier,
            game_day=self.game_day, player=player, floor_manager_id=self.fm.pk, floor_manager_pin='3333',
        )

    def test_issuing_up_to_the_cap_in_one_go_is_allowed(self):
        self._chips_out(self.p1, 300000)  # exact cap — allowed

    def test_issuing_beyond_the_cap_in_one_go_raises(self):
        with self.assertRaises(InvalidStateError):
            self._chips_out(self.p1, 300001)

    def test_multiple_buy_ins_at_the_cap_are_each_allowed_no_running_total(self):
        """There is no limit on total chips outstanding at once — only on
        the size of any single issuance."""
        self._chips_out(self.p1, 300000)
        self._chips_out(self.p1, 300000)  # a second buy-in at the same player, still fine
        self._chips_out(self.p2, 300000)  # and a different player, also fine

    def test_a_table_with_no_cap_set_is_unaffected(self):
        uncapped = Table.objects.create(
            game=self.game, name='Uncapped Table', default_buy_in=Decimal(100000),
        )
        gd = services.open_game_day(221, timezone.now(), self.owner, game=self.game, table=uncapped)
        player = Player.objects.create(account_code='WWI 222', display_name='Uncapped Player')
        services.seat_player(gd, self.owner, player=player)
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(5000000), recorded_by=self.cashier,
            game_day=gd, player=player, floor_manager_id=self.fm.pk, floor_manager_pin='3333',
        )  # far beyond the OTHER table's cap — should not raise, this table has none

    def test_error_message_reports_the_requested_amount_and_the_cap(self):
        with self.assertRaises(InvalidStateError) as ctx:
            self._chips_out(self.p1, 300001)
        message = str(ctx.exception)
        self.assertIn('300,001', message)
        self.assertIn('300,000', message)


class AutoIssueBuyInOnSeatingTests(APITestCase):
    """
    ClubSettings.auto_issue_buy_in_on_seating (added 2026-10-02) — seat_player's
    automatic default-buy-in CHIPS_OUT, made opt-in and off by default. See
    that setting's own comment and seat_player's docstring.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='aibs_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='aibs_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.game = Game.objects.create(name='Test Game — Auto Issue')
        self.table = Table.objects.create(
            game=self.game, name='Auto Issue Table', default_buy_in=Decimal(500000),
        )
        self.game_day = services.open_game_day(
            240, timezone.now(), self.owner, game=self.game, table=self.table,
        )
        self.player = Player.objects.create(account_code='WWI 240', display_name='Auto Issue Player')

    def test_off_by_default_seating_issues_no_chips(self):
        self.assertFalse(ClubSettings.load().auto_issue_buy_in_on_seating)
        services.seat_player(self.game_day, self.owner, player=self.player)
        self.assertFalse(
            Transaction.objects.filter(game_day=self.game_day, player=self.player, type=Transaction.Type.CHIPS_OUT).exists()
        )

    def test_once_enabled_seating_issues_the_default_buy_in(self):
        settings_obj = ClubSettings.load()
        settings_obj.auto_issue_buy_in_on_seating = True
        settings_obj.save()
        services.seat_player(self.game_day, self.owner, player=self.player)
        txn = Transaction.objects.get(game_day=self.game_day, player=self.player, type=Transaction.Type.CHIPS_OUT)
        self.assertEqual(txn.amount, Decimal(500000))
        self.assertIsNone(txn.floor_manager)  # no PIN — _skip_pin_check

    def test_enabled_and_rejected_default_buy_in_rolls_back_the_seat(self):
        settings_obj = ClubSettings.load()
        settings_obj.auto_issue_buy_in_on_seating = True
        settings_obj.save()
        self.player.chips_limit = Decimal(100000)  # below the table's 500,000 default buy-in
        self.player.save()
        with self.assertRaises(InvalidStateError):
            services.seat_player(self.game_day, self.owner, player=self.player)
        self.assertFalse(GameDayPlayer.objects.filter(game_day=self.game_day, player=self.player).exists())

    def test_owner_can_toggle_via_api(self):
        self.client.force_authenticate(self.owner)
        response = self.client.patch('/api/club-settings/', {'auto_issue_buy_in_on_seating': True})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertTrue(ClubSettings.load().auto_issue_buy_in_on_seating)

    def test_cashier_cannot_toggle_via_api(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.patch('/api/club-settings/', {'auto_issue_buy_in_on_seating': True})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class TableMaxPlayersOverrideTests(TestCase):
    """selectors.max_active_players' table-first tier (added 2026-09-23)."""

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='tmp_owner', password='x', role=StaffUser.Role.OWNER)
        self.game = Game.objects.create(name='Test Game — Max Players', max_players=9)

    def test_table_override_wins_over_the_games_value(self):
        table = Table.objects.create(
            game=self.game, name='Small Table', default_buy_in=Decimal(100000), max_players=4,
        )
        gd = services.open_game_day(230, timezone.now(), self.owner, game=self.game, table=table)
        self.assertEqual(selectors.max_active_players(gd), 4)

    def test_null_table_override_falls_back_to_the_game(self):
        table = Table.objects.create(game=self.game, name='Default Table', default_buy_in=Decimal(100000))
        gd = services.open_game_day(231, timezone.now(), self.owner, game=self.game, table=table)
        self.assertEqual(selectors.max_active_players(gd), 9)


class PayoutAutoApprovalThresholdTests(APITestCase):
    """
    ClubSettings.payout_auto_approve_threshold (added 2026-09-23, default
    ₦500,000) — a payout at or under it skips PENDING_APPROVAL entirely.
    See gaming.services.initiate_payout/_execute_payout_transfer.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='paat_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='paat_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.game_day = services.open_game_day(240, timezone.now(), self.owner)

    def _winning_player(self, code, winnings):
        player = Player.objects.create(account_code=code, display_name=code)
        PlayerBankAccount.objects.create(
            player=player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name=code, is_default=True,
        )
        services.seat_player(self.game_day, self.owner, player=player)
        services.leave_table(self.game_day, player, operator=self.cashier)
        # Funds the Main Account too (TRANSFER_DVA), so the funds guard inside
        # _execute_payout_transfer doesn't get in the way of this test.
        Transaction.objects.create(
            game_day=self.game_day, player=player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(winnings),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        return player

    @patch('payments.paystack_client.initiate_transfer', return_value={'transfer_code': 'TRF_auto'})
    @patch('payments.paystack_client.create_transfer_recipient', return_value={'recipient_code': 'RCP_auto'})
    def test_at_or_under_threshold_auto_approves(self, mock_recipient, mock_transfer):
        player = self._winning_player('WWI 240', 500000)
        payout = services.initiate_payout(player, Decimal(500000), self.cashier, game_day=self.game_day)
        self.assertEqual(payout.status, Transaction.Status.APPROVED)
        self.assertIsNone(payout.approved_by)
        self.assertIsNotNone(payout.approved_at)
        self.assertEqual(payout.external_reference, 'TRF_auto')

    def test_over_threshold_stays_pending(self):
        player = self._winning_player('WWI 241', 500001)
        payout = services.initiate_payout(player, Decimal(500001), self.cashier, game_day=self.game_day)
        self.assertEqual(payout.status, Transaction.Status.PENDING_APPROVAL)
        self.assertIsNone(payout.approved_by)

    @patch('payments.paystack_client.initiate_transfer', return_value={'transfer_code': 'TRF_custom'})
    @patch('payments.paystack_client.create_transfer_recipient', return_value={'recipient_code': 'RCP_custom'})
    def test_owner_can_lower_the_threshold(self, mock_recipient, mock_transfer):
        settings_obj = ClubSettings.load()
        settings_obj.payout_auto_approve_threshold = Decimal('10000')
        settings_obj.save()
        player = self._winning_player('WWI 242', 10000)
        payout = services.initiate_payout(player, Decimal(10000), self.cashier, game_day=self.game_day)
        self.assertEqual(payout.status, Transaction.Status.APPROVED)

        other = self._winning_player('WWI 243', 10001)
        other_payout = services.initiate_payout(other, Decimal(10001), self.cashier, game_day=self.game_day)
        self.assertEqual(other_payout.status, Transaction.Status.PENDING_APPROVAL)


class PayoutNettingAgainstPriorDebtTests(APITestCase):
    """
    services.initiate_payout automatically netting against a player's prior
    outstanding (lifetime) balance — added 2026-09-27. See initiate_payout's
    own docstring for the full reasoning; this is the exact scenario that
    motivated it: a player owes the house from an earlier game-day, the
    Cashier only ever sees tonight's own winnings, and the actual bank
    transfer must not exceed what's left once the old debt is accounted for.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='pnd_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='pnd_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.player = Player.objects.create(account_code='WWI 250', display_name='Netting Player')
        PlayerBankAccount.objects.create(
            player=self.player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Netting Player', is_default=True,
        )
        # A prior, already-closed game-day the player owes ₦600,000 from —
        # chips issued, never returned. Not closed via services.close_game_day
        # (irrelevant to this feature — player_balance doesn't care about
        # GameDay.status, only Transaction rows), so no FM sign-off needed here.
        old_gd = services.open_game_day(250, timezone.now() - timedelta(days=7), self.owner)
        services.seat_player(old_gd, self.owner, player=self.player)
        Transaction.objects.create(
            game_day=old_gd, player=self.player, type=Transaction.Type.CHIPS_OUT, amount=Decimal(600000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        self.assertEqual(selectors.player_balance(self.player), Decimal(-600000))

        # Tonight's game-day — the player wins ₦1,000,000, funding both their
        # own game-day balance AND the Main Account (TRANSFER_DVA) so the
        # payout's own funds guard never blocks these tests.
        self.game_day = services.open_game_day(251, timezone.now(), self.owner)
        services.seat_player(self.game_day, self.owner, player=self.player)
        services.leave_table(self.game_day, self.player, operator=self.cashier)
        Transaction.objects.create(
            game_day=self.game_day, player=self.player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(1000000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )

    @patch('payments.paystack_client.initiate_transfer', return_value={'transfer_code': 'TRF_net'})
    @patch('payments.paystack_client.create_transfer_recipient', return_value={'recipient_code': 'RCP_net'})
    def test_payout_nets_against_prior_debt_and_auto_approves_under_threshold(self, mock_recipient, mock_transfer):
        # Lifetime balance going in: -600,000 + 1,000,000 = 400,000 — under
        # the default ₦500,000 threshold, so despite the Cashier asking for
        # the full 1,000,000, this should auto-approve at the netted figure.
        payout = services.initiate_payout(self.player, Decimal(1000000), self.cashier, game_day=self.game_day)
        self.assertEqual(payout.amount, Decimal(400000))
        self.assertEqual(payout.requested_amount, Decimal(1000000))
        self.assertEqual(payout.status, Transaction.Status.APPROVED)
        self.assertIsNone(payout.approved_by)  # auto-approved, not manually signed off
        self.assertIn('600,000', payout.notes)
        self.assertIn('400,000', payout.notes)
        # The old debt is now fully cleared — lifetime balance nets to zero
        # once the actual (netted) payout amount is debited.
        self.assertEqual(selectors.player_balance(self.player), Decimal(0))

    def test_net_amount_over_threshold_requires_approval_for_the_net_only(self):
        # A smaller prior debt (₦200,000) leaves a ₦800,000 net — over the
        # default threshold, so this should land PENDING_APPROVAL, and
        # specifically at the netted 800,000, not the requested 1,000,000.
        player2 = Player.objects.create(account_code='WWI 252', display_name='Netting Player 2')
        PlayerBankAccount.objects.create(
            player=player2, bank_name='GTBank', bank_code='058', account_number='0123456780',
            account_name='Netting Player 2', is_default=True,
        )
        old_gd = services.open_game_day(253, timezone.now() - timedelta(days=7), self.owner)
        services.seat_player(old_gd, self.owner, player=player2)
        Transaction.objects.create(
            game_day=old_gd, player=player2, type=Transaction.Type.CHIPS_OUT, amount=Decimal(200000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        services.seat_player(self.game_day, self.owner, player=player2)
        services.leave_table(self.game_day, player2, operator=self.cashier)
        Transaction.objects.create(
            game_day=self.game_day, player=player2, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(1000000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )

        payout = services.initiate_payout(player2, Decimal(1000000), self.cashier, game_day=self.game_day)
        self.assertEqual(payout.amount, Decimal(800000))
        self.assertEqual(payout.requested_amount, Decimal(1000000))
        self.assertEqual(payout.status, Transaction.Status.PENDING_APPROVAL)

    def test_debt_larger_than_winnings_records_a_zero_payout_capped_at_the_request(self):
        # Revised 2026-09-27 — a player whose prior debt is larger than what
        # they won tonight has nothing PAYABLE, but this is no longer a
        # silent no-op: a ₦0 payout is still recorded (settled immediately,
        # no real transfer attempted), with requested_amount preserved so
        # the "Payout BBF" ledger line has something to attach to. Per
        # explicit follow-up, the BBF/cleared figure is capped at what was
        # actually REQUESTED (₦1,000,000), never the full prior debt
        # (₦1,200,000) even though it's larger.
        player3 = Player.objects.create(account_code='WWI 254', display_name='Netting Player 3')
        PlayerBankAccount.objects.create(
            player=player3, bank_name='GTBank', bank_code='058', account_number='0123456781',
            account_name='Netting Player 3', is_default=True,
        )
        old_gd = services.open_game_day(255, timezone.now() - timedelta(days=7), self.owner)
        services.seat_player(old_gd, self.owner, player=player3)
        Transaction.objects.create(
            game_day=old_gd, player=player3, type=Transaction.Type.CHIPS_OUT, amount=Decimal(1200000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        services.seat_player(self.game_day, self.owner, player=player3)
        services.leave_table(self.game_day, player3, operator=self.cashier)
        Transaction.objects.create(
            game_day=self.game_day, player=player3, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(1000000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )

        payout = services.initiate_payout(player3, Decimal(1000000), self.cashier, game_day=self.game_day)
        self.assertEqual(payout.amount, Decimal(0))
        self.assertEqual(payout.requested_amount, Decimal(1000000))  # capped at the request, not the 1,200,000 debt
        self.assertEqual(payout.status, Transaction.Status.APPROVED)
        self.assertIsNone(payout.approved_by)
        # The 1,200,000 debt isn't fully cleared by this — only 1,000,000 of
        # it (what was actually available) is accounted for; 200,000 stays
        # outstanding, same as it was before this payout was attempted.
        self.assertEqual(selectors.player_balance(player3), Decimal(-200000))

    def test_no_prior_debt_leaves_amount_and_requested_amount_unaffected(self):
        # Baseline regression: with no prior debt, requested_amount stays
        # unset and amount equals exactly what was requested — same as
        # before this feature existed.
        player4 = Player.objects.create(account_code='WWI 256', display_name='Netting Player 4')
        PlayerBankAccount.objects.create(
            player=player4, bank_name='GTBank', bank_code='058', account_number='0123456782',
            account_name='Netting Player 4', is_default=True,
        )
        # Kept above the auto-approval threshold so this stays PENDING_APPROVAL
        # without attempting (and failing) a real Paystack transfer — this
        # test only cares about the amount/requested_amount/notes fields, not
        # the transfer outcome, which is exercised elsewhere.
        services.seat_player(self.game_day, self.owner, player=player4)
        services.leave_table(self.game_day, player4, operator=self.cashier)
        Transaction.objects.create(
            game_day=self.game_day, player=player4, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(600000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        payout = services.initiate_payout(player4, Decimal(600000), self.cashier, game_day=self.game_day)
        self.assertEqual(payout.amount, Decimal(600000))
        self.assertIsNone(payout.requested_amount)
        self.assertEqual(payout.notes, '')
        self.assertEqual(payout.status, Transaction.Status.PENDING_APPROVAL)


class DirectPayoutTests(APITestCase):
    """
    services.initiate_direct_payout + POST /api/transactions/direct-payout/
    (added 2026-09-24) — the Owner-initiated payout of a player's LIFETIME
    balance from the Players page, with no game-day involved at all. See
    PayoutAutoApprovalThresholdTests above for the game-day-scoped
    equivalent this deliberately does not touch.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='dp_owner', password='x', role=StaffUser.Role.OWNER)
        self.accountant = StaffUser.objects.create_user(username='dp_acct', password='x', role=StaffUser.Role.ACCOUNTANT)
        self.player = Player.objects.create(account_code='DP 1', display_name='Direct Payout Player')
        PlayerBankAccount.objects.create(
            player=self.player, bank_name='GTBank', bank_code='058', account_number='0123456789',
            account_name='Direct Payout Player', is_default=True,
        )
        # A credit with no game_day at all — an "owed outside any game-day"
        # balance, same shape as a Deal or a carried-over Outstanding figure.
        Transaction.objects.create(
            game_day=None, player=self.player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(200000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )

    def test_requires_no_game_day_at_all(self):
        # No game-day ever opened in this test — proves this path doesn't
        # need one, unlike initiate_payout.
        self.assertIsNone(GameDay.objects.filter(seated_players__player=self.player).first())
        txn = services.initiate_direct_payout(self.player, Decimal(50000), self.owner)
        self.assertIsNone(txn.game_day)
        self.assertEqual(txn.player, self.player)

    def test_capped_at_lifetime_balance_not_more(self):
        with self.assertRaises(InvalidStateError):
            services.initiate_direct_payout(self.player, Decimal(200001), self.owner)

    def test_owner_can_pay_out_less_than_the_full_balance(self):
        txn = services.initiate_direct_payout(self.player, Decimal(1000), self.owner)
        self.assertEqual(txn.amount, Decimal(1000))

    def test_blocked_without_a_bank_account(self):
        no_bank_player = Player.objects.create(account_code='DP 2', display_name='No Bank Player')
        Transaction.objects.create(
            game_day=None, player=no_bank_player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(50000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        with self.assertRaises(InvalidStateError):
            services.initiate_direct_payout(no_bank_player, Decimal(10000), self.owner)

    @patch('payments.paystack_client.initiate_transfer', return_value={'transfer_code': 'TRF_direct'})
    @patch('payments.paystack_client.create_transfer_recipient', return_value={'recipient_code': 'RCP_direct'})
    def test_under_threshold_executes_immediately_via_api(self, mock_recipient, mock_transfer):
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            '/api/transactions/direct-payout/', {'player': self.player.id, 'amount': '50000'},
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data['status'], 'APPROVED')

    @patch('payments.paystack_client.initiate_transfer', return_value={'transfer_code': 'TRF_direct_big'})
    @patch('payments.paystack_client.create_transfer_recipient', return_value={'recipient_code': 'RCP_direct_big'})
    def test_above_threshold_still_executes_immediately_no_pending_approval(self, mock_recipient, mock_transfer):
        # payout_auto_approve_threshold only ever gates a CASHIER's request
        # (initiate_payout) — an Owner-initiated direct payout has no one
        # left to seek approval from, so it must never sit PENDING_APPROVAL
        # regardless of amount. See initiate_direct_payout's 2026-09-28 note.
        big_player = Player.objects.create(account_code='DP 3', display_name='Big Direct Payout Player')
        PlayerBankAccount.objects.create(
            player=big_player, bank_name='GTBank', bank_code='058', account_number='0123456701',
            account_name='Big Direct Payout Player', is_default=True,
        )
        Transaction.objects.create(
            game_day=None, player=big_player, type=Transaction.Type.PAYMENT_TRANSFER, amount=Decimal(900000),
            channel=Transaction.Channel.TRANSFER_DVA,
        )
        threshold = ClubSettings.load().payout_auto_approve_threshold
        txn = services.initiate_direct_payout(big_player, threshold + Decimal(1), self.owner)
        self.assertEqual(txn.status, Transaction.Status.APPROVED)
        self.assertEqual(txn.approved_by, self.owner)

    def test_non_owner_cannot_initiate_a_direct_payout(self):
        self.client.force_authenticate(self.accountant)
        response = self.client.post(
            '/api/transactions/direct-payout/', {'player': self.player.id, 'amount': '1000'},
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class GameDaysForPlayerFilterTests(APITestCase):
    """GET /api/game-days/?player=<id> (added 2026-09-24) — only game-days that player was actually seated in."""

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='gdfp_owner', password='x', role=StaffUser.Role.OWNER)
        self.player = Player.objects.create(account_code='GDFP 1', display_name='Seated Player')
        self.other_player = Player.objects.create(account_code='GDFP 2', display_name='Other Player')
        self.seated_gd = services.open_game_day(310, timezone.now(), self.owner)
        services.seat_player(self.seated_gd, self.owner, player=self.player)
        self.unrelated_gd = services.open_game_day(311, timezone.now(), self.owner)
        services.seat_player(self.unrelated_gd, self.owner, player=self.other_player)

    def test_filters_to_only_game_days_the_player_played_in(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get(f'/api/game-days/?player={self.player.id}')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = {gd['id'] for gd in response.data}
        self.assertEqual(ids, {self.seated_gd.id})

    def test_unfiltered_without_the_param_returns_everything(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/game-days/')
        ids = {gd['id'] for gd in response.data}
        self.assertIn(self.seated_gd.id, ids)
        self.assertIn(self.unrelated_gd.id, ids)

    def test_status_filter_finds_multiple_concurrently_open_game_days(self):
        """?status=OPEN (added 2026-09-26) for the Owner Dashboard's live-tables summary."""
        settings_obj = ClubSettings.load()
        settings_obj.require_approval_close_game_day = False
        settings_obj.save()
        closed_gd = services.open_game_day(312, timezone.now(), self.owner)
        services.close_game_day(closed_gd, self.owner)

        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/game-days/?status=OPEN')
        ids = {gd['id'] for gd in response.data}
        # seated_gd and unrelated_gd are BOTH still open by construction —
        # nothing stops two tables running concurrently — closed_gd is not.
        self.assertEqual(ids, {self.seated_gd.id, self.unrelated_gd.id})
        self.assertNotIn(closed_gd.id, ids)


class ClubSettingsAndTablePermissionsAPITests(APITestCase):
    """
    ClubSettingsView (everyone reads; writes are Owner-only except the 4
    fields in FLOOR_MANAGER_EDITABLE_FIELDS, added 2026-09-27 — see that
    class) and TableViewSet's write half (Owner-or-Floor-Manager, added
    2026-09-23 for the "Settings" screen).
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='csp_owner', password='x', role=StaffUser.Role.OWNER)
        self.fm_user = StaffUser.objects.create_user(username='csp_fm', password='x', role=StaffUser.Role.FLOOR_MANAGER)
        self.cashier = StaffUser.objects.create_user(username='csp_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.game = Game.objects.create(name='Test Game — Settings Perms')
        self.table = Table.objects.create(game=self.game, name='Perms Table', default_buy_in=Decimal(100000))

    def test_any_authenticated_role_can_read_club_settings(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/club-settings/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('payout_auto_approve_threshold', response.data)

    def test_owner_dashboard_game_day_widget_defaults_off_and_owner_can_enable_it(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/club-settings/')
        self.assertFalse(response.data['owner_dashboard_game_day_enabled'])

        self.client.force_authenticate(self.owner)
        response = self.client.patch('/api/club-settings/', {'owner_dashboard_game_day_enabled': True})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(ClubSettings.load().owner_dashboard_game_day_enabled)

    def test_only_owner_can_write_club_settings(self):
        self.client.force_authenticate(self.fm_user)
        response = self.client.patch('/api/club-settings/', {'require_approval_open_game_day': False})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(self.owner)
        response = self.client.patch('/api/club-settings/', {'require_approval_open_game_day': False})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(ClubSettings.load().require_approval_open_game_day)

    def test_cashier_cannot_write_club_settings_at_all(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.patch('/api/club-settings/', {'observe_min_player_time': True})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_floor_manager_can_write_min_player_time_and_track_away_fields(self):
        self.client.force_authenticate(self.fm_user)
        response = self.client.patch('/api/club-settings/', {
            'observe_min_player_time': True, 'min_player_time_minutes': 90,
            'track_away_from_table': True, 'away_max_minutes': 15,
        })
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        obj = ClubSettings.load()
        self.assertTrue(obj.observe_min_player_time)
        self.assertEqual(obj.min_player_time_minutes, 90)
        self.assertTrue(obj.track_away_from_table)
        self.assertEqual(obj.away_max_minutes, 15)

    def test_floor_manager_cannot_write_owner_only_fields(self):
        self.client.force_authenticate(self.fm_user)
        response = self.client.patch('/api/club-settings/', {'cashier_can_initiate_payout': False})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(ClubSettings.load().cashier_can_initiate_payout)  # unchanged

    def test_floor_manager_cannot_mix_an_owner_only_field_into_an_otherwise_allowed_request(self):
        self.client.force_authenticate(self.fm_user)
        response = self.client.patch('/api/club-settings/', {
            'observe_min_player_time': True, 'require_approval_open_game_day': False,
        })
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(ClubSettings.load().observe_min_player_time)  # neither field was written

    def test_owner_can_write_every_field_including_floor_manager_ones(self):
        self.client.force_authenticate(self.owner)
        response = self.client.patch('/api/club-settings/', {
            'cashier_can_initiate_payout': False, 'observe_min_player_time': True,
        })
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        obj = ClubSettings.load()
        self.assertFalse(obj.cashier_can_initiate_payout)
        self.assertTrue(obj.observe_min_player_time)

    def test_min_player_time_minutes_rejects_sub_30_and_non_increments(self):
        self.client.force_authenticate(self.owner)
        for bad_value in (0, 15, 45, 100):
            response = self.client.patch('/api/club-settings/', {'min_player_time_minutes': bad_value})
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, bad_value)
        response = self.client.patch('/api/club-settings/', {'min_player_time_minutes': 90})
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_floor_manager_and_owner_can_edit_a_table(self):
        for user in (self.fm_user, self.owner):
            self.client.force_authenticate(user)
            response = self.client.patch(f'/api/tables/{self.table.id}/', {'default_buy_in': '150000'})
            self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)

    def test_cashier_cannot_edit_a_table(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.patch(f'/api/tables/{self.table.id}/', {'default_buy_in': '150000'})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_table_identity_fields_stay_locked(self):
        self.client.force_authenticate(self.owner)
        response = self.client.patch(f'/api/tables/{self.table.id}/', {'name': 'Renamed Table'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.table.refresh_from_db()
        self.assertEqual(self.table.name, 'Perms Table')  # read_only_fields silently ignores it, not rejects


class CashierVisibleCreditTests(APITestCase):
    """
    2026-09-25: a credit carried forward from a previous game-day (the
    house owes the player) is now visible to the Cashier and drawn against
    before any of tonight's own buy-ins count as new debt against
    chips_limit — see selectors.cashier_visible_balance and CONCEPT.md's
    "Cashier player-history visibility" (widened 2026-09-25). Mirrors the
    setup style of PayoutNettingAgainstPriorDebtTests, but for a CREDIT
    instead of a debt, and for balance display/chips_limit rather than payout.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='cvc_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cvc_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.player = Player.objects.create(
            account_code='WWI 300', display_name='Credit Player', chips_limit=Decimal(300000),
        )
        self.fm = FloorManager(name='CVC Floor Boss', created_by=self.owner)
        self.fm.set_pin('9999')
        self.fm.save()

        # A prior, closed-out game-day the house owes the player ₦600,000
        # from (chips returned, never paid out) — not closed via
        # services.close_game_day, same as PayoutNettingAgainstPriorDebtTests
        # (irrelevant here; player_balance doesn't care about GameDay.status).
        old_gd = services.open_game_day(300, timezone.now() - timedelta(days=3), self.owner)
        services.seat_player(old_gd, self.owner, player=self.player)
        Transaction.objects.create(
            game_day=old_gd, player=self.player, type=Transaction.Type.CHIPS_IN, amount=Decimal(600000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        self.assertEqual(selectors.player_balance(self.player), Decimal(600000))

        self.game_day = services.open_game_day(301, timezone.now(), self.owner)

    def _buy_in(self, amount):
        return services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(amount), recorded_by=self.cashier,
            game_day=self.game_day, player=self.player,
            floor_manager_id=self.fm.pk, floor_manager_pin='9999',
        )

    # --- selectors.cashier_visible_balance ---

    def test_prior_credit_is_visible_before_any_activity_tonight(self):
        self.assertEqual(selectors.cashier_visible_balance(self.player, self.game_day), Decimal(600000))

    def test_prior_debt_stays_hidden_unchanged(self):
        debtor = Player.objects.create(account_code='WWI 301', display_name='Debtor Player')
        old_gd = services.open_game_day(302, timezone.now() - timedelta(days=3), self.owner)
        services.seat_player(old_gd, self.owner, player=debtor)
        Transaction.objects.create(
            game_day=old_gd, player=debtor, type=Transaction.Type.CHIPS_OUT, amount=Decimal(400000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        self.assertEqual(selectors.player_balance(debtor), Decimal(-400000))
        # No activity yet tonight — the -400,000 stays invisible; today's own (zero) is shown instead.
        self.assertEqual(selectors.cashier_visible_balance(debtor, self.game_day), Decimal(0))

    def test_credit_is_drawn_down_by_tonights_buy_in(self):
        self._buy_in(200000)
        # 600,000 credit - 200,000 buy-in = 400,000 still owed to the player.
        self.assertEqual(selectors.cashier_visible_balance(self.player, self.game_day), Decimal(400000))

    def test_balance_goes_negative_once_the_credit_is_exhausted(self):
        self._buy_in(600000)  # exactly exhausts the credit
        self._buy_in(50000)   # now genuinely new debt, incurred tonight
        self.assertEqual(selectors.cashier_visible_balance(self.player, self.game_day), Decimal(-50000))

    # --- chips_limit enforcement (record_transaction) ---

    def test_buy_in_within_credit_plus_limit_succeeds(self):
        # 600,000 credit + 300,000 limit = 900,000 available before real debt is blocked.
        txn = self._buy_in(900000)
        self.assertEqual(txn.amount, Decimal(900000))
        self.assertEqual(selectors.cashier_visible_balance(self.player, self.game_day), Decimal(-300000))

    def test_buy_in_beyond_credit_plus_limit_is_rejected(self):
        with self.assertRaises(InvalidStateError):
            self._buy_in(900001)

    def test_rejection_names_only_the_available_figure_not_the_limit_or_debt(self):
        # 2026-09-26: the Cashier is never shown the credit limit, the "used"
        # figure, or a Profit-Split deal's terms — only chips_room_remaining
        # ("Available now"). The rejection message must match what's on
        # screen: it should name that figure and nothing else.
        room = selectors.chips_room_remaining(self.player, self.game_day)
        with self.assertRaises(InvalidStateError) as ctx:
            self._buy_in(900001)
        message = str(ctx.exception)
        self.assertIn(f'{room:,}', message)
        self.assertNotIn('limit', message.lower())
        self.assertNotIn('debt', message.lower())

    def test_buy_in_that_only_partly_consumes_the_credit_is_never_blocked(self):
        # Nowhere near the limit — the credit alone covers it several times over.
        txn = self._buy_in(100000)
        self.assertEqual(txn.amount, Decimal(100000))

    # --- chips_room_remaining (display) ---

    def test_room_remaining_includes_the_carried_credit(self):
        self.assertEqual(selectors.chips_room_remaining(self.player, self.game_day), Decimal(900000))

    def test_room_remaining_shrinks_as_the_credit_and_then_the_limit_are_used(self):
        self._buy_in(700000)  # uses the full 600,000 credit + 100,000 of the limit
        self.assertEqual(selectors.chips_room_remaining(self.player, self.game_day), Decimal(200000))

    # --- API-level: seated-player list & general Player list ---

    def test_seated_player_endpoint_shows_the_carried_credit(self):
        services.seat_player(self.game_day, self.owner, player=self.player)
        self.client.force_authenticate(self.cashier)
        response = self.client.get(f'/api/game-days/{self.game_day.id}/players/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        row = next(r for r in response.data if r['id'] == self.player.id)
        self.assertEqual(Decimal(str(row['balance'])), Decimal(600000))
        self.assertEqual(Decimal(str(row['chips_room_remaining'])), Decimal(900000))

    def test_general_player_list_shows_the_carried_credit_to_cashier(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/players/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        row = next(r for r in response.data if r['id'] == self.player.id)
        self.assertEqual(Decimal(str(row['balance'])), Decimal(600000))

    def test_general_player_list_still_hides_a_prior_debt_from_cashier(self):
        debtor = Player.objects.create(account_code='WWI 302', display_name='Debtor Player Two')
        old_gd = services.open_game_day(303, timezone.now() - timedelta(days=3), self.owner)
        services.seat_player(old_gd, self.owner, player=debtor)
        Transaction.objects.create(
            game_day=old_gd, player=debtor, type=Transaction.Type.CHIPS_OUT, amount=Decimal(400000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/players/')
        row = next(r for r in response.data if r['id'] == debtor.id)
        self.assertEqual(Decimal(str(row['balance'])), Decimal(0))  # not -400,000

    def test_owner_sees_raw_lifetime_balance_regardless(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/players/')
        row = next(r for r in response.data if r['id'] == self.player.id)
        self.assertEqual(Decimal(str(row['balance'])), Decimal(600000))


class PlayerBalanceLedgerLineTests(APITestCase):
    """
    2026-09-25 follow-up on CashierVisibleCreditTests: "one line per
    action" — a buy-in's CHIPS_OUT row stays "chips issued" only, and
    drawing down a player's carried-forward credit against it gets its own
    explicit ledger line ("Player balance"), a real linked
    PLAYER_BALANCE_IN/OUT pair created by record_transaction, mirroring how
    PROFIT_SPLIT_STAKE is a real credit alongside its CHIPS_OUT. See
    Transaction.Type's own comment and record_transaction's CHIPS_OUT branch.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='pbl_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='pbl_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.player = Player.objects.create(
            account_code='WWI 400', display_name='Ledger Line Player', chips_limit=Decimal(300000),
        )
        self.fm = FloorManager(name='PBL Floor Boss', created_by=self.owner)
        self.fm.set_pin('4444')
        self.fm.save()

        old_gd = services.open_game_day(400, timezone.now() - timedelta(days=3), self.owner)
        services.seat_player(old_gd, self.owner, player=self.player)
        Transaction.objects.create(
            game_day=old_gd, player=self.player, type=Transaction.Type.CHIPS_IN, amount=Decimal(600000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        self.game_day = services.open_game_day(401, timezone.now(), self.owner)

    def _buy_in(self, amount):
        return services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(amount), recorded_by=self.cashier,
            game_day=self.game_day, player=self.player,
            floor_manager_id=self.fm.pk, floor_manager_pin='4444',
        )

    # --- creation ---

    def test_no_pair_when_there_is_no_carried_credit(self):
        debtor = Player.objects.create(account_code='WWI 401', display_name='No Credit Player')
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(100000), recorded_by=self.cashier,
            game_day=self.game_day, player=debtor, floor_manager_id=self.fm.pk, floor_manager_pin='4444',
        )
        self.assertFalse(Transaction.objects.filter(player=debtor, type=Transaction.Type.PLAYER_BALANCE_IN).exists())

    def test_pair_is_created_and_sized_at_the_full_buy_in_when_credit_covers_it(self):
        txn = self._buy_in(200000)
        in_txn = Transaction.objects.get(type=Transaction.Type.PLAYER_BALANCE_IN, player=self.player)
        out_txn = Transaction.objects.get(type=Transaction.Type.PLAYER_BALANCE_OUT, player=self.player)
        self.assertEqual(in_txn.amount, Decimal(200000))
        self.assertEqual(out_txn.amount, Decimal(200000))
        self.assertEqual(in_txn.game_day_id, self.game_day.id)
        self.assertIsNone(out_txn.game_day_id)  # dateless — Outstanding ledger only
        self.assertEqual(in_txn.source_buy_in_id, txn.pk)
        self.assertEqual(in_txn.linked_transaction_id, out_txn.pk)
        self.assertEqual(out_txn.linked_transaction_id, in_txn.pk)
        # Net effect for tonight: the buy-in nets to zero — fully covered.
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(0))

    def test_pair_is_capped_at_the_available_credit_not_the_full_buy_in(self):
        self._buy_in(900000)  # only 600,000 of credit exists
        in_txn = Transaction.objects.get(type=Transaction.Type.PLAYER_BALANCE_IN, player=self.player)
        self.assertEqual(in_txn.amount, Decimal(600000))
        # 900,000 issued, 600,000 covered by credit, 300,000 genuinely new debt.
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(-300000))

    def test_credit_is_drawn_down_progressively_across_two_buy_ins(self):
        self._buy_in(400000)
        first_in = Transaction.objects.get(type=Transaction.Type.PLAYER_BALANCE_IN, player=self.player)
        self.assertEqual(first_in.amount, Decimal(400000))

        self._buy_in(300000)
        second_in = Transaction.objects.filter(
            type=Transaction.Type.PLAYER_BALANCE_IN, player=self.player,
        ).exclude(pk=first_in.pk).get()
        # Only 200,000 of credit remained (600,000 - 400,000).
        self.assertEqual(second_in.amount, Decimal(200000))

    def test_pair_applies_against_the_players_own_share_when_a_stake_deal_is_also_active(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(1000000),
        )
        # 400,000 buy-in: house covers 200,000 (stake), player's own share is 200,000.
        self._buy_in(400000)
        in_txn = Transaction.objects.get(type=Transaction.Type.PLAYER_BALANCE_IN, player=self.player)
        # Capped at the player's own 200,000 share, not the full 400,000 or the 600,000 credit.
        self.assertEqual(in_txn.amount, Decimal(200000))
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(0))

    # --- visibility ---

    def test_out_leg_never_appears_on_the_game_day_ledger(self):
        self._buy_in(200000)
        rows = list(selectors.player_game_day_ledger(self.game_day, self.player))
        types = {row.type for row in rows}
        self.assertIn(Transaction.Type.PLAYER_BALANCE_IN, types)
        self.assertNotIn(Transaction.Type.PLAYER_BALANCE_OUT, types)

    def test_cashier_facing_ledger_endpoint_shows_both_lines(self):
        txn = self._buy_in(200000)
        self.client.force_authenticate(self.cashier)
        response = self.client.get(f'/api/game-days/{self.game_day.id}/players/{self.player.id}/ledger/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        by_id = {row['id']: row for row in response.data}
        self.assertEqual(by_id[txn.pk]['type'], 'CHIPS_OUT')
        self.assertEqual(Decimal(str(by_id[txn.pk]['amount'])), Decimal(200000))
        in_txn = Transaction.objects.get(type=Transaction.Type.PLAYER_BALANCE_IN, player=self.player)
        self.assertEqual(by_id[in_txn.pk]['type'], 'PLAYER_BALANCE_IN')
        self.assertEqual(Decimal(str(by_id[in_txn.pk]['amount'])), Decimal(200000))

    # --- void cascade ---

    def test_voiding_the_chips_out_voids_both_legs_of_the_pair(self):
        txn = self._buy_in(200000)
        in_txn = Transaction.objects.get(type=Transaction.Type.PLAYER_BALANCE_IN, player=self.player)
        out_txn = Transaction.objects.get(type=Transaction.Type.PLAYER_BALANCE_OUT, player=self.player)
        services.void_transaction(txn, self.owner, 'mistaken buy-in')
        in_txn.refresh_from_db()
        out_txn.refresh_from_db()
        self.assertTrue(in_txn.is_voided)
        self.assertTrue(out_txn.is_voided)
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(0))
        # The credit is restored — nothing was really drawn down.
        self.assertEqual(selectors.player_prior_balance(self.player, self.game_day), Decimal(600000))

    def test_voiding_the_player_balance_in_leg_also_voids_the_chips_out_and_out_leg(self):
        txn = self._buy_in(200000)
        in_txn = Transaction.objects.get(type=Transaction.Type.PLAYER_BALANCE_IN, player=self.player)
        out_txn = Transaction.objects.get(type=Transaction.Type.PLAYER_BALANCE_OUT, player=self.player)
        services.void_transaction(in_txn, self.owner, 'mistaken credit')
        txn.refresh_from_db()
        out_txn.refresh_from_db()
        self.assertTrue(txn.is_voided)
        self.assertTrue(out_txn.is_voided)

    def test_voiding_cascades_through_stake_and_player_balance_together(self):
        services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(1000000),
        )
        txn = self._buy_in(400000)  # 200,000 stake + 200,000 player-balance credit
        stake_txn = Transaction.objects.get(type=Transaction.Type.PROFIT_SPLIT_STAKE, player=self.player)
        in_txn = Transaction.objects.get(type=Transaction.Type.PLAYER_BALANCE_IN, player=self.player)
        out_txn = Transaction.objects.get(type=Transaction.Type.PLAYER_BALANCE_OUT, player=self.player)

        services.void_transaction(txn, self.owner, 'mistaken buy-in')
        for row in (stake_txn, in_txn, out_txn):
            row.refresh_from_db()
            self.assertTrue(row.is_voided, f'{row.type} was not voided')
        self.assertEqual(selectors.player_game_day_balance(self.player, self.game_day), Decimal(0))


class ActivityLogTests(APITestCase):
    """
    gaming.models.ActivityLog, gaming.activity.log_activity, and
    gaming.selectors.visible_activity (added 2026-10-02) — see
    ActivityLog's own docstring for why this lives in `gaming`, not
    `accounts`, even though several of its entries come from accounts.views.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='al_owner', password='x', role=StaffUser.Role.OWNER)
        self.accountant = StaffUser.objects.create_user(
            username='al_accountant', password='x', role=StaffUser.Role.ACCOUNTANT,
        )
        self.fm_user = StaffUser.objects.create_user(
            username='al_fm_user', password='x', role=StaffUser.Role.FLOOR_MANAGER,
        )
        self.cashier = StaffUser.objects.create_user(username='al_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.cashier2 = StaffUser.objects.create_user(username='al_cashier2', password='x', role=StaffUser.Role.CASHIER)
        self.player = Player.objects.create(account_code='WWI AL1', display_name='Activity Player')
        self.fm = FloorManager(name='AL Floor Boss', created_by=self.owner)
        self.fm.set_pin('5555')
        self.fm.save()

    # --- log_activity / model ---

    def test_log_activity_creates_a_row_with_the_snapshotted_role(self):
        log_activity(self.cashier, ActivityLog.Action.LOGIN, 'Test entry', player=self.player)
        entry = ActivityLog.objects.get()
        self.assertEqual(entry.actor, self.cashier)
        self.assertEqual(entry.actor_role, StaffUser.Role.CASHIER)
        self.assertEqual(entry.summary, 'Test entry')
        self.assertEqual(entry.player, self.player)

    def test_log_activity_with_no_actor_is_fine(self):
        log_activity(None, ActivityLog.Action.LOGIN, 'System entry')
        entry = ActivityLog.objects.get()
        self.assertIsNone(entry.actor)
        self.assertEqual(entry.actor_role, '')

    def test_log_activity_no_ops_in_the_public_schema(self):
        # The public schema has no gaming_activitylog table at all (gaming
        # is tenant-only) — patching just the name this module reads,
        # never the real test DB connection, so this only exercises the
        # guard itself. See ActivityLog's own docstring.
        with patch('gaming.activity.connection') as mock_conn:
            mock_conn.schema_name = 'public'
            log_activity(self.owner, ActivityLog.Action.LOGIN, 'Should not be written')
        self.assertFalse(ActivityLog.objects.exists())

    def test_log_activity_writes_outside_the_public_schema(self):
        with patch('gaming.activity.connection') as mock_conn:
            mock_conn.schema_name = 'test1'
            log_activity(self.owner, ActivityLog.Action.LOGIN, 'Should be written')
        self.assertTrue(ActivityLog.objects.exists())

    # --- visibility ---

    def _make_entries(self):
        log_activity(self.owner, ActivityLog.Action.OPEN_GAME_DAY, 'Owner action')
        log_activity(self.accountant, ActivityLog.Action.SETTINGS_CHANGED, 'Accountant action')
        log_activity(self.fm_user, ActivityLog.Action.PIN_RESET, 'FM action')
        log_activity(self.cashier, ActivityLog.Action.CHIPS_OUT, 'Cashier 1 action')
        log_activity(self.cashier2, ActivityLog.Action.CHIPS_OUT, 'Cashier 2 action')

    def test_owner_sees_everything(self):
        self._make_entries()
        self.assertEqual(selectors.visible_activity(self.owner).count(), 5)

    def test_accountant_sees_every_cashier_plus_own(self):
        self._make_entries()
        visible = selectors.visible_activity(self.accountant)
        summaries = set(visible.values_list('summary', flat=True))
        self.assertEqual(summaries, {'Accountant action', 'Cashier 1 action', 'Cashier 2 action'})

    def test_floor_manager_sees_every_cashier_plus_own(self):
        self._make_entries()
        visible = selectors.visible_activity(self.fm_user)
        summaries = set(visible.values_list('summary', flat=True))
        self.assertEqual(summaries, {'FM action', 'Cashier 1 action', 'Cashier 2 action'})

    def test_cashier_sees_only_their_own(self):
        self._make_entries()
        visible = selectors.visible_activity(self.cashier)
        summaries = set(visible.values_list('summary', flat=True))
        self.assertEqual(summaries, {'Cashier 1 action'})

    def test_visibility_filters_on_the_snapshotted_role_not_a_live_role_change(self):
        log_activity(self.cashier, ActivityLog.Action.CHIPS_OUT, 'Before promotion')
        self.cashier.role = StaffUser.Role.FLOOR_MANAGER
        self.cashier.save()
        # Still visible to the Accountant as a Cashier entry, even though
        # self.cashier is now (live) a Floor Manager.
        visible = selectors.visible_activity(self.accountant)
        self.assertIn('Before promotion', visible.values_list('summary', flat=True))

    # --- a representative service call per category ---

    def test_seat_player_writes_a_log_entry(self):
        game_day = services.open_game_day(400, timezone.now(), self.owner)
        services.seat_player(game_day, self.owner, player=self.player)
        entry = ActivityLog.objects.get(action=ActivityLog.Action.SEAT_PLAYER)
        self.assertEqual(entry.player, self.player)
        self.assertEqual(entry.game_day, game_day)

    def test_open_and_close_game_day_write_log_entries(self):
        game_day = services.open_game_day(401, timezone.now(), self.owner)
        self.assertTrue(
            ActivityLog.objects.filter(action=ActivityLog.Action.OPEN_GAME_DAY, game_day=game_day).exists()
        )
        services.close_game_day(game_day, self.cashier, floor_manager_id=self.fm.pk, floor_manager_pin='5555')
        self.assertTrue(
            ActivityLog.objects.filter(action=ActivityLog.Action.CLOSE_GAME_DAY, game_day=game_day).exists()
        )

    def test_record_transaction_writes_a_log_entry_for_chips_out(self):
        game_day = services.open_game_day(402, timezone.now(), self.owner)
        services.seat_player(game_day, self.owner, player=self.player)
        txn = services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(100000), recorded_by=self.cashier,
            game_day=game_day, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='5555',
        )
        entry = ActivityLog.objects.get(action=ActivityLog.Action.CHIPS_OUT)
        self.assertEqual(entry.transaction, txn)
        self.assertEqual(entry.actor, self.cashier)

    def test_void_transaction_writes_a_log_entry(self):
        game_day = services.open_game_day(403, timezone.now(), self.owner)
        services.seat_player(game_day, self.owner, player=self.player)
        txn = services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(50000), recorded_by=self.cashier,
            game_day=game_day, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='5555',
        )
        services.void_transaction(txn, self.owner, 'mistake')
        self.assertTrue(ActivityLog.objects.filter(action=ActivityLog.Action.VOID, transaction=txn).exists())

    def test_create_and_deactivate_profit_split_write_log_entries(self):
        arrangement = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(50), cap_amount=Decimal(100000),
        )
        self.assertTrue(
            ActivityLog.objects.filter(action=ActivityLog.Action.DEAL_CREATED, player=self.player).exists()
        )
        services.deactivate_profit_split_arrangement(arrangement, self.owner)
        self.assertTrue(
            ActivityLog.objects.filter(action=ActivityLog.Action.DEAL_ENDED, player=self.player).exists()
        )

    # --- API ---

    def test_api_scopes_results_by_role(self):
        self._make_entries()
        self.client.force_authenticate(self.cashier)
        response = self.client.get('/api/activity-log/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['summary'], 'Cashier 1 action')

    def test_api_filters_by_action(self):
        self._make_entries()
        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/activity-log/', {'action': 'SETTINGS_CHANGED'})
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['summary'], 'Accountant action')

    def test_api_filters_by_actor(self):
        self._make_entries()
        self.client.force_authenticate(self.owner)
        response = self.client.get('/api/activity-log/', {'actor': self.cashier2.id})
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['summary'], 'Cashier 2 action')

    def test_api_requires_authentication(self):
        response = self.client.get('/api/activity-log/')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class DiscardEmptyGameDayTests(APITestCase):
    """
    An open game-day with nothing to reconcile can be discarded instead of
    closed (added 2026-10-03) — see gaming.selectors.game_day_is_discardable
    and gaming.services.discard_empty_game_day.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='dg_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='dg_cashier', password='x', role=StaffUser.Role.CASHIER)
        self.accountant = StaffUser.objects.create_user(
            username='dg_acct', password='x', role=StaffUser.Role.ACCOUNTANT,
        )
        self.fm = FloorManager(name='DG Floor Boss', created_by=self.owner)
        self.fm.set_pin('5555')
        self.fm.save()
        self.player = Player.objects.create(account_code='WWI DG1', display_name='Discard Player')
        self.other = Player.objects.create(account_code='WWI DG2', display_name='Discard Other')
        self.game_day = services.open_game_day(700, timezone.now(), self.owner)

    def _record(self, type, amount, player=None):
        return services.record_transaction(
            type=type, amount=Decimal(amount), recorded_by=self.cashier, game_day=self.game_day,
            player=player or self.player, floor_manager_id=self.fm.pk, floor_manager_pin='5555',
        )

    def _discard(self, user=None):
        self.client.force_authenticate(user or self.cashier)
        return self.client.post(f'/api/game-days/{self.game_day.id}/discard/')

    def _assert_refused(self):
        response = self._discard()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('close it normally', response.data['detail'])
        self.assertTrue(GameDay.objects.filter(pk=self.game_day.pk).exists())

    # --- discardable ---

    def test_no_activity_is_discarded_without_a_pin(self):
        response = self._discard()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {'discarded': True, 'number': 700})
        self.assertFalse(GameDay.objects.filter(pk=self.game_day.pk).exists())

    def test_seated_players_with_no_chips_is_discardable(self):
        services.seat_player(self.game_day, self.cashier, player=self.player)
        services.seat_player(self.game_day, self.cashier, player=self.other)
        response = self._discard()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(GameDayPlayer.objects.filter(game_day_id=self.game_day.pk).exists())
        self.assertTrue(Player.objects.filter(pk=self.player.pk).exists())  # the player stays registered

    def test_one_player_returning_exactly_what_was_issued_is_discardable(self):
        self._record(Transaction.Type.CHIPS_OUT, 300000)
        self._record(Transaction.Type.CHIPS_OUT, 200000)
        self._record(Transaction.Type.CHIPS_IN, 500000)
        response = self._discard()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(Transaction.objects.filter(player=self.player).exists())

    def test_profit_split_rows_do_not_count_as_activity(self):
        arrangement = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(40), cap_amount=Decimal(100000),
            payout_basis=ProfitSplitArrangement.PayoutBasis.BEFORE_BUYIN,
        )
        self._record(Transaction.Type.CHIPS_OUT, 500000)
        self._record(Transaction.Type.CHIPS_IN, 500000)
        self.assertTrue(Transaction.objects.filter(type=Transaction.Type.PROFIT_SPLIT_STAKE).exists())
        self.assertTrue(Transaction.objects.filter(type=Transaction.Type.PROFIT_SPLIT_RETURN).exists())
        response = self._discard()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(Transaction.objects.filter(profit_split_arrangement=arrangement).exists())
        self.assertTrue(ProfitSplitArrangement.objects.filter(pk=arrangement.pk, is_active=True).exists())

    def test_carried_credit_drawn_by_the_buy_in_is_given_back(self):
        old_gd = services.open_game_day(699, timezone.now() - timedelta(days=3), self.owner)
        services.seat_player(old_gd, self.owner, player=self.player)
        Transaction.objects.create(
            game_day=old_gd, player=self.player, type=Transaction.Type.CHIPS_IN, amount=Decimal(600000),
            channel=Transaction.Channel.CASHIER, recorded_by=self.cashier,
        )
        old_gd.status = GameDay.Status.CLOSED
        old_gd.save(update_fields=['status'])
        self._record(Transaction.Type.CHIPS_OUT, 200000)
        self._record(Transaction.Type.CHIPS_IN, 200000)
        self.assertTrue(Transaction.objects.filter(type=Transaction.Type.PLAYER_BALANCE_OUT, player=self.player).exists())
        response = self._discard()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(Transaction.objects.filter(
            type__in=(Transaction.Type.PLAYER_BALANCE_IN, Transaction.Type.PLAYER_BALANCE_OUT),
        ).exists())
        self.assertEqual(selectors.player_balance(self.player), Decimal(600000))

    def test_any_role_can_discard(self):
        response = self._discard(user=self.accountant)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_number_is_free_again_after_discarding(self):
        self._discard()
        services.open_game_day(700, timezone.now(), self.owner)
        self.assertEqual(GameDay.objects.filter(number=700).count(), 1)

    def test_activity_log_keeps_the_trail(self):
        self._discard()
        self.assertTrue(ActivityLog.objects.filter(
            action=ActivityLog.Action.DISCARD_GAME_DAY, actor=self.cashier, summary__contains='#700',
        ).exists())
        opened = ActivityLog.objects.get(action=ActivityLog.Action.OPEN_GAME_DAY, summary__contains='#700')
        self.assertIsNone(opened.game_day_id)

    # --- not discardable ---

    def test_partial_return_is_refused(self):
        self._record(Transaction.Type.CHIPS_OUT, 500000)
        self._record(Transaction.Type.CHIPS_IN, 300000)
        self._assert_refused()

    def test_chips_issued_but_never_returned_is_refused(self):
        self._record(Transaction.Type.CHIPS_OUT, 500000)
        self._assert_refused()

    def test_any_payment_is_refused(self):
        self._record(Transaction.Type.CHIPS_OUT, 500000)
        self._record(Transaction.Type.CHIPS_IN, 500000)
        self._record(Transaction.Type.PAYMENT_CASH, 100000)
        self._assert_refused()

    def test_two_players_issued_chips_is_refused(self):
        self._record(Transaction.Type.CHIPS_OUT, 500000)
        self._record(Transaction.Type.CHIPS_OUT, 100000, player=self.other)
        self._record(Transaction.Type.CHIPS_IN, 500000)
        self._record(Transaction.Type.CHIPS_IN, 100000, player=self.other)
        self._assert_refused()

    def test_a_voided_entry_is_refused(self):
        txn = self._record(Transaction.Type.CHIPS_OUT, 500000)
        services.void_transaction(txn, self.cashier, 'wrong amount')
        self._assert_refused()

    def test_closed_game_day_cannot_be_discarded(self):
        self.game_day.status = GameDay.Status.CLOSED
        self.game_day.save(update_fields=['status'])
        response = self._discard()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(GameDay.objects.filter(pk=self.game_day.pk).exists())

    def test_discarding_a_game_day_that_is_already_gone_says_so(self):
        self._discard()
        response = self._discard()
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertIn('no longer exists', response.data['detail'])

    # --- close preview ---

    def test_close_preview_reports_whether_it_can_be_discarded(self):
        self.client.force_authenticate(self.cashier)
        url = f'/api/game-days/{self.game_day.id}/close-preview/'
        self.assertTrue(self.client.get(url).data['can_discard'])
        self._record(Transaction.Type.CHIPS_OUT, 500000)
        self.assertFalse(self.client.get(url).data['can_discard'])


class ProfitSplitIndefiniteTests(APITestCase):
    """
    The "Indefinitely" reset (2026-12-03): cap per game plus a REQUIRED max total
    value, measured against net exposure (stake covered minus the house's payout
    cuts, never below zero), so returns free the limit up again. The payout cut
    never depends on stake being available.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner_ind', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier_ind', password='x', role=StaffUser.Role.CASHIER)
        self.player = Player.objects.create(account_code='WWI IND1', display_name='Indefinite Player')
        self.opponent = Player.objects.create(account_code='WWI IND2', display_name='Indefinite Opponent')
        self.fm = FloorManager(name='Indefinite Floor Boss', created_by=self.owner)
        self.fm.set_pin('6666')
        self.fm.save()
        self.next_number = 90

    def _open_game_day(self, started_at=None):
        self.next_number += 1
        game_day = _open_and_assign(self.cashier, self.next_number, started_at or timezone.now(), self.owner)
        # Chips returned can never exceed chips issued game-day-wide, so a big opponent
        # buy-in keeps cash-out figures below clear of that unrelated check.
        self._chips(Transaction.Type.CHIPS_OUT, 2000000, game_day, self.opponent)
        return game_day

    def _chips(self, type, amount, game_day, player=None):
        return services.record_transaction(
            type=type, amount=Decimal(amount), recorded_by=self.cashier, game_day=game_day,
            player=player or self.player, floor_manager_id=self.fm.pk, floor_manager_pin='6666',
        )

    def _deal(self, **overrides):
        kwargs = dict(
            house_stake_pct=Decimal(50), cap_amount=Decimal(100000),
            reset_cadence=ProfitSplitArrangement.ResetCadence.INDEFINITE, max_cumulative_value=Decimal(250000),
        )
        kwargs.update(overrides)
        return services.create_profit_split_arrangement(self.player, self.owner, **kwargs)

    # --- validation ---

    def test_max_total_value_is_required(self):
        with self.assertRaises(InvalidStateError):
            self._deal(max_cumulative_value=None)

    def test_max_total_value_must_be_positive(self):
        with self.assertRaises(InvalidStateError):
            self._deal(max_cumulative_value=Decimal(0))

    def test_no_end_date_or_number_of_games(self):
        with self.assertRaises(InvalidStateError):
            self._deal(ends_at=timezone.now() + timedelta(days=30))
        with self.assertRaises(InvalidStateError):
            self._deal(max_resets=3)

    def test_a_valid_indefinite_deal_is_created(self):
        arrangement = self._deal()
        self.assertEqual(arrangement.reset_cadence, ProfitSplitArrangement.ResetCadence.INDEFINITE)
        self.assertIsNone(arrangement.ends_at)

    # --- the revolving limit ---

    def test_limit_is_net_of_payout_cuts_and_refills_the_cap_each_game(self):
        arrangement = self._deal()

        # Game 1: a 400,000 buy-in; 50% would be 200,000 but tonight's cap is 100,000.
        game_1 = self._open_game_day()
        self._chips(Transaction.Type.CHIPS_OUT, 400000, game_1)
        status = selectors.profit_split_status(arrangement, game_day=game_1)
        self.assertEqual(status['cumulative_covered'], Decimal(100000))
        self.assertEqual(status['at_risk'], Decimal(100000))
        # Another buy-in the same night gets nothing more — the per-game cap is used.
        self._chips(Transaction.Type.CHIPS_OUT, 400000, game_1)
        self.assertEqual(selectors.profit_split_status(arrangement, game_day=game_1)['cumulative_covered'], Decimal(100000))

        # Game 2: a fresh cap.
        game_2 = self._open_game_day()
        self._chips(Transaction.Type.CHIPS_OUT, 400000, game_2)
        self.assertEqual(selectors.profit_split_status(arrangement, game_day=game_2)['at_risk'], Decimal(200000))

        # Game 3: only 50,000 of the 250,000 max is left, so the house covers 50,000.
        game_3 = self._open_game_day()
        self._chips(Transaction.Type.CHIPS_OUT, 400000, game_3)
        status = selectors.profit_split_status(arrangement, game_day=game_3)
        self.assertEqual(status['cumulative_covered'], Decimal(250000))
        self.assertTrue(status['is_exhausted'])
        self.assertEqual(status['exhausted_reason'], 'max cumulative value reached')

        # Game 4: used up, so nothing is covered...
        game_4 = self._open_game_day()
        self._chips(Transaction.Type.CHIPS_OUT, 400000, game_4)
        self.assertEqual(selectors.profit_split_status(arrangement, game_day=game_4)['cumulative_covered'], Decimal(250000))
        # ...but the house still takes its payout cut (stake ratio, 50% of the 600,000 profit).
        self._chips(Transaction.Type.CHIPS_IN, 1000000, game_4)
        cut = Transaction.objects.get(type=Transaction.Type.PROFIT_SPLIT_RETURN, game_day=game_4, player=self.player)
        self.assertEqual(cut.amount, Decimal(300000))

        # Returns of 300,000 exceed the 250,000 covered, so exposure is back to zero
        # (never negative) and the limit has refilled.
        game_5 = self._open_game_day()
        status = selectors.profit_split_status(arrangement, game_day=game_5)
        self.assertEqual(status['cumulative_returned'], Decimal(300000))
        self.assertEqual(status['net_result'], Decimal(50000))
        self.assertEqual(status['at_risk'], Decimal(0))
        self.assertFalse(status['is_exhausted'])
        self.assertEqual(status['available_stake_this_period'], Decimal(100000))  # cap per game, 250,000 room

    def test_one_off_and_per_game_still_use_the_gross_total(self):
        # Returns must NOT free up room under Per game: exposure there is gross.
        arrangement = self._deal(reset_cadence=ProfitSplitArrangement.ResetCadence.PER_GAME, max_cumulative_value=Decimal(100000))
        game_day = self._open_game_day()
        self._chips(Transaction.Type.CHIPS_OUT, 400000, game_day)
        self._chips(Transaction.Type.CHIPS_IN, 1000000, game_day)
        status = selectors.profit_split_status(arrangement, game_day=game_day)
        self.assertEqual(status['at_risk'], Decimal(100000))  # gross covered, despite the returns
        self.assertTrue(status['is_exhausted'])

    # --- the end date ---

    def _local(self, year, month, day, hour, minute=0):
        from datetime import datetime
        return timezone.make_aware(datetime(year, month, day, hour, minute), timezone.get_current_timezone())

    def test_end_date_is_the_last_covered_game_day_by_its_start_time(self):
        # Last covered game-day: 10 Mar 2027. A game-day counts if it STARTED before
        # 06:00 on the 11th — so a late-starting night still gets cover.
        arrangement = self._deal(
            reset_cadence=ProfitSplitArrangement.ResetCadence.PER_GAME, max_cumulative_value=None,
            ends_at=self._local(2027, 3, 10, 12),
        )
        evening = self._open_game_day(self._local(2027, 3, 10, 20))
        after_midnight = self._open_game_day(self._local(2027, 3, 11, 1, 30))
        just_before_cutoff = self._open_game_day(self._local(2027, 3, 11, 5, 59))
        at_cutoff = self._open_game_day(self._local(2027, 3, 11, 6, 0))
        later = self._open_game_day(self._local(2027, 3, 11, 20))
        for covered in (evening, after_midnight, just_before_cutoff):
            self.assertFalse(selectors.profit_split_status(arrangement, game_day=covered)['is_exhausted'])
        for ended in (at_cutoff, later):
            status = selectors.profit_split_status(arrangement, game_day=ended)
            self.assertTrue(status['is_exhausted'])
            self.assertEqual(status['exhausted_reason'], 'end date reached')

    def test_end_date_stored_as_midnight_utc_still_means_that_lagos_date(self):
        # Deals saved before this change store the picked date as midnight UTC (01:00 Lagos).
        from datetime import datetime, timezone as dt_timezone
        arrangement = self._deal(
            reset_cadence=ProfitSplitArrangement.ResetCadence.PER_GAME, max_cumulative_value=None,
            ends_at=datetime(2027, 3, 10, 0, 0, tzinfo=dt_timezone.utc),
        )
        on_the_date = self._open_game_day(self._local(2027, 3, 10, 21))
        next_evening = self._open_game_day(self._local(2027, 3, 11, 21))
        self.assertFalse(selectors.profit_split_status(arrangement, game_day=on_the_date)['is_exhausted'])
        self.assertTrue(selectors.profit_split_status(arrangement, game_day=next_evening)['is_exhausted'])

    # --- the profit indicator ---

    def test_profit_results_per_deal_and_on_the_active_endpoint(self):
        # Worked example: buy-in 500,000, stake 40% capped at 100,000/game; 800,000 back.
        # Stake covered 100,000, payout cut 120,000 => +20,000, i.e. +20% of the stake.
        arrangement = self._deal(
            house_stake_pct=Decimal(40), cap_amount=Decimal(100000),
            reset_cadence=ProfitSplitArrangement.ResetCadence.ONE_OFF, max_cumulative_value=None,
        )
        game_day = self._open_game_day()
        self._chips(Transaction.Type.CHIPS_OUT, 500000, game_day)
        # Before any cash-out the house is at a loss: -100,000 on 100,000 staked.
        result = selectors.profit_split_results([arrangement.id])[arrangement.id]
        self.assertEqual((result['net'], result['net_pct']), (Decimal(-100000), Decimal('-100.0')))
        self._chips(Transaction.Type.CHIPS_IN, 800000, game_day)
        result = selectors.profit_split_results([arrangement.id])[arrangement.id]
        self.assertEqual(result['stake_total'], Decimal(100000))
        self.assertEqual(result['return_total'], Decimal(120000))
        self.assertEqual((result['net'], result['net_pct']), (Decimal(20000), Decimal('20.0')))

        self.client.force_authenticate(self.owner)
        rows = self.client.get('/api/deals/profit-split/active/').data
        row = next(r for r in rows if r['id'] == arrangement.id)
        self.assertEqual(Decimal(str(row['net'])), Decimal(20000))
        self.assertEqual(Decimal(str(row['net_pct'])), Decimal('20.0'))

    def test_a_payout_only_deal_has_no_percentage(self):
        arrangement = self._deal(
            house_stake_pct=Decimal(0), cap_amount=Decimal(0),
            reset_cadence=ProfitSplitArrangement.ResetCadence.ONE_OFF, max_cumulative_value=None,
            payout_split_method=ProfitSplitArrangement.PayoutSplitMethod.CUSTOM_RATIO, custom_ratio_pct=Decimal(10),
        )
        result = selectors.profit_split_results([arrangement.id])[arrangement.id]
        self.assertEqual(result['net'], Decimal(0))
        self.assertIsNone(result['net_pct'])


class DealsListScopeTests(APITestCase):
    """
    ClubSettings.deals_list_scope (2026-12-03): what the figure on each Deals-list card counts —
    the player's present deal only (default), or every deal they have ever had.
    """

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='owner_scope', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cashier_scope', password='x', role=StaffUser.Role.CASHIER)
        self.player = Player.objects.create(account_code='WWI SCP1', display_name='Scope Player')
        self.fm = FloorManager(name='Scope Floor Boss', created_by=self.owner)
        self.fm.set_pin('5555')
        self.fm.save()
        # Liam's shape: an ENDED deal that covered 1,000,000 and a current one that covered 450,000.
        old = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(100), cap_amount=Decimal(1000000),
        )
        self._stake(old, 1000000, 90)
        services.deactivate_profit_split_arrangement(old, self.owner)
        self.current = services.create_profit_split_arrangement(
            self.player, self.owner, house_stake_pct=Decimal(100), cap_amount=Decimal(1000000),
        )
        self._stake(self.current, 450000, 91)

    def _stake(self, arrangement, amount, number):
        game_day = _open_and_assign(self.cashier, number, timezone.now(), self.owner)
        services.record_transaction(
            type=Transaction.Type.CHIPS_OUT, amount=Decimal(amount), recorded_by=self.cashier,
            game_day=game_day, player=self.player, floor_manager_id=self.fm.pk, floor_manager_pin='5555',
        )

    def _row(self):
        self.client.force_authenticate(self.owner)
        rows = self.client.get('/api/deals/profit-split/active/').data
        return next(r for r in rows if r['id'] == self.current.id)

    def test_default_scope_is_the_present_deal_only(self):
        self.assertEqual(ClubSettings.load().deals_list_scope, ClubSettings.DealsListScope.CURRENT)
        row = self._row()
        self.assertEqual(Decimal(str(row['stake_total'])), Decimal(450000))
        self.assertEqual(Decimal(str(row['net'])), Decimal(-450000))

    def test_lifetime_scope_counts_every_deal_the_player_has_had(self):
        settings_obj = ClubSettings.load()
        settings_obj.deals_list_scope = ClubSettings.DealsListScope.LIFETIME
        settings_obj.save()
        row = self._row()
        self.assertEqual(Decimal(str(row['stake_total'])), Decimal(1450000))
        self.assertEqual(Decimal(str(row['net'])), Decimal(-1450000))
        self.assertEqual(Decimal(str(row['net_pct'])), Decimal('-100.0'))

    def test_only_the_owner_can_change_the_scope(self):
        self.client.force_authenticate(self.cashier)
        response = self.client.patch('/api/club-settings/', {'deals_list_scope': 'LIFETIME'}, format='json')
        self.assertGreaterEqual(response.status_code, 400)
        self.client.force_authenticate(self.owner)
        response = self.client.patch('/api/club-settings/', {'deals_list_scope': 'LIFETIME'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(ClubSettings.load().deals_list_scope, 'LIFETIME')
        bad = self.client.patch('/api/club-settings/', {'deals_list_scope': 'NONSENSE'}, format='json')
        self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)

    def test_deal_history_rows_say_which_deal_they_belong_to(self):
        self.client.force_authenticate(self.owner)
        rows = self.client.get('/api/transactions/deal-history/', {'player': self.player.id}).data
        stake_rows = [r for r in rows if r['type'] == Transaction.Type.PROFIT_SPLIT_STAKE]
        self.assertEqual(len(stake_rows), 2)
        self.assertEqual({r['profit_split_arrangement'] for r in stake_rows}, {self.current.id - 1, self.current.id})
