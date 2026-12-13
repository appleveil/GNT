"""
Several games open on one night (2026-12-12): one game-day per table, one
Cashier per game, one live poker seat per player, a nightly credit limit that
applies to poker only, non-poker buy-ins from the player's own money, and chip
moves between games that use the same chips.
"""

from decimal import Decimal
from unittest import mock

from django.utils import timezone
from rest_framework import status

from accounts.models import FloorManager, Player, StaffUser
from lpc_backend.testing import APITestCase

from . import selectors, services
from .exceptions import AuthorizationError, InvalidStateError
from .models import ActivityLog, CashierAssignment, ClubSettings, Game, GameDay, GameDayPlayer, Table, Transaction


class MultiGameBase(APITestCase):
    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='mg_owner', password='x', role=StaffUser.Role.OWNER)
        self.cashier_a = StaffUser.objects.create_user(username='mg_cash_a', password='1234', role=StaffUser.Role.CASHIER)
        self.cashier_b = StaffUser.objects.create_user(username='mg_cash_b', password='1234', role=StaffUser.Role.CASHIER)
        self.fm = FloorManager(name='MG Floor', created_by=self.owner)
        self.fm.set_pin('7777')
        self.fm.save()

        self.poker = Game.objects.create(name='MG Hold', kind=Game.Kind.POKER)
        self.omaha = Game.objects.create(name='MG Omaha', kind=Game.Kind.POKER)
        self.slots = Game.objects.create(name='MG Slots', kind=Game.Kind.SLOTS, chip_set='slots')
        self.t1 = Table.objects.create(game=self.poker, name='Table 1', default_buy_in=Decimal(100000))
        self.t2 = Table.objects.create(game=self.omaha, name='Table 2', default_buy_in=Decimal(100000))
        self.t3 = Table.objects.create(game=self.slots, name='Slots A', default_buy_in=Decimal(10000))
        self.number = 500

        self.player = Player.objects.create(account_code='MG 1', display_name='Mover', chips_limit=Decimal(500000))
        self.other = Player.objects.create(account_code='MG 2', display_name='Opponent')

    def open(self, table):
        self.number += 1
        return services.open_game_day(self.number, timezone.now(), self.owner, game=table.game, table=table)

    def chips(self, type, amount, game_day, player=None, by=None):
        return services.record_transaction(
            type=type, amount=Decimal(amount), recorded_by=by or self.owner, game_day=game_day,
            player=player or self.player, floor_manager_id=self.fm.pk, floor_manager_pin='7777',
        )

    def pay(self, amount, player=None):
        return Transaction.objects.create(
            player=player or self.player, type=Transaction.Type.PAYMENT_CASH, amount=Decimal(amount),
            channel=Transaction.Channel.CASHIER, recorded_by=self.owner,
        )


class OpeningAndCashierTests(MultiGameBase):
    def test_two_tables_can_be_open_at_once(self):
        a, b = self.open(self.t1), self.open(self.t2)
        self.assertEqual({gd.pk for gd in selectors.open_game_days()}, {a.pk, b.pk})
        self.assertEqual(a.night, b.night)

    def test_the_same_table_cannot_be_open_twice(self):
        self.open(self.t1)
        with self.assertRaises(InvalidStateError):
            self.open(self.t1)

    def test_without_the_multi_table_feature_a_second_game_day_is_refused(self):
        self.open(self.t1)
        with mock.patch('gaming.services.feature_enabled', return_value=False):
            with self.assertRaises(InvalidStateError):
                self.open(self.t2)

    def test_a_cashier_is_bound_to_the_game_they_picked(self):
        a, b = self.open(self.t1), self.open(self.t2)
        services.assign_cashier_to_game_day(self.cashier_a, a)
        self.chips(Transaction.Type.CHIPS_OUT, 1000, a, by=self.cashier_a)
        with self.assertRaises(AuthorizationError):
            self.chips(Transaction.Type.CHIPS_OUT, 1000, b, by=self.cashier_a)
        # The owner is not bound to any one game.
        self.chips(Transaction.Type.CHIPS_OUT, 1000, b, player=self.other, by=self.owner)

    def test_picking_another_game_replaces_the_first(self):
        a, b = self.open(self.t1), self.open(self.t2)
        services.assign_cashier_to_game_day(self.cashier_a, a)
        services.assign_cashier_to_game_day(self.cashier_a, b)
        self.assertEqual(CashierAssignment.objects.get(user=self.cashier_a).game_day_id, b.pk)

    def test_closing_a_game_releases_its_cashiers(self):
        a, _ = self.open(self.t1), self.open(self.t2)
        services.assign_cashier_to_game_day(self.cashier_a, a)
        services.close_game_day(a, self.owner, floor_manager_id=self.fm.pk, floor_manager_pin='7777')
        self.assertFalse(CashierAssignment.objects.filter(user=self.cashier_a).exists())

    def test_open_games_endpoint_lists_every_open_game_and_the_cashiers_pick(self):
        a, b = self.open(self.t1), self.open(self.t3)
        services.assign_cashier_to_game_day(self.cashier_b, b)
        self.client.force_authenticate(self.cashier_b)
        response = self.client.get('/api/game-days/open-games/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual({row['id'] for row in response.data['results']}, {a.pk, b.pk})
        self.assertEqual(response.data['assigned'], b.pk)
        kinds = {row['id']: row['game_kind'] for row in response.data['results']}
        self.assertEqual(kinds[b.pk], 'SLOTS')

    def test_work_here_endpoint_sets_the_cashiers_game(self):
        a = self.open(self.t1)
        self.client.force_authenticate(self.cashier_a)
        response = self.client.post(f'/api/game-days/{a.pk}/work-here/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(selectors.assigned_game_day(self.cashier_a).pk, a.pk)


class SeatingAndLimitTests(MultiGameBase):
    def test_a_player_cannot_hold_two_live_poker_seats(self):
        a, b = self.open(self.t1), self.open(self.t2)
        services.seat_player(a, self.owner, player=self.player)
        with self.assertRaises(InvalidStateError):
            services.seat_player(b, self.owner, player=self.player)

    def test_poker_plus_slots_is_allowed(self):
        a, s = self.open(self.t1), self.open(self.t3)
        services.seat_player(a, self.owner, player=self.player)
        services.seat_player(s, self.owner, player=self.player)
        self.assertEqual(GameDayPlayer.objects.filter(player=self.player, left_at__isnull=True).count(), 2)

    def test_credit_limit_is_nightly_across_poker_tables(self):
        a, b = self.open(self.t1), self.open(self.t2)
        self.chips(Transaction.Type.CHIPS_OUT, 400000, a)
        # The player left table 1 still owing ₦400,000; the ₦500,000 limit covers the whole night.
        services.leave_table(a, self.player, self.owner)
        with self.assertRaises(InvalidStateError):
            self.chips(Transaction.Type.CHIPS_OUT, 200000, b)
        self.chips(Transaction.Type.CHIPS_OUT, 100000, b)

    def test_credit_limit_does_not_apply_outside_poker(self):
        s = self.open(self.t3)
        with self.assertRaises(InvalidStateError):
            self.chips(Transaction.Type.CHIPS_OUT, 1000, s)  # no money: pay first, not "credit"

    def test_non_poker_buy_in_draws_only_on_the_players_money(self):
        s = self.open(self.t3)
        self.pay(30000)
        self.chips(Transaction.Type.CHIPS_OUT, 20000, s)
        with self.assertRaises(InvalidStateError):
            self.chips(Transaction.Type.CHIPS_OUT, 20000, s)  # only ₦10,000 left
        self.chips(Transaction.Type.CHIPS_OUT, 10000, s)
        self.assertEqual(selectors.player_balance(self.player), Decimal(0))

    def test_poker_chips_held_are_not_money_at_slots(self):
        a, s = self.open(self.t1), self.open(self.t3)
        self.chips(Transaction.Type.CHIPS_OUT, 100000, a)  # a debt at poker: balance is negative
        with self.assertRaises(InvalidStateError):
            self.chips(Transaction.Type.CHIPS_OUT, 1000, s)

    def test_deals_do_not_apply_at_non_poker(self):
        s = self.open(self.t3)
        self.pay(5000)
        txn = self.chips(Transaction.Type.CHIPS_OUT, 5000, s)
        self.assertIsNone(txn.profit_split_arrangement)

    def test_paystack_style_deposit_goes_to_the_live_poker_game(self):
        a, s = self.open(self.t1), self.open(self.t3)
        services.seat_player(s, self.owner, player=self.player)
        services.seat_player(a, self.owner, player=self.player)
        self.assertEqual(selectors.player_current_game_day(self.player).pk, a.pk)


class MoveBetweenTablesTests(MultiGameBase):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.open(self.t1), self.open(self.t2)
        # Make the two poker tables share chips.
        self.omaha.chip_set = 'standard'
        self.omaha.save()
        self.chips(Transaction.Type.CHIPS_OUT, 100000, self.a)
        self.chips(Transaction.Type.CHIPS_OUT, 50000, self.a, player=self.other)

    def test_move_keeps_the_players_balance_and_each_tables_totals(self):
        before = selectors.player_balance(self.player)
        services.move_between_tables(self.a, self.b, self.player, Decimal(100000), self.owner)
        self.assertEqual(selectors.player_balance(self.player), before)
        ta, tb = selectors.game_day_chips_totals(self.a), selectors.game_day_chips_totals(self.b)
        self.assertEqual(ta['chips_in_total'], Decimal(100000))   # returned at A
        self.assertEqual(tb['chips_out_total'], Decimal(100000))  # issued at B
        self.assertEqual(selectors.player_night_balance(self.player, self.a), -Decimal(100000))
        seat_a = GameDayPlayer.objects.get(game_day=self.a, player=self.player)
        seat_b = GameDayPlayer.objects.get(game_day=self.b, player=self.player)
        self.assertIsNotNone(seat_a.left_at)
        self.assertIsNone(seat_b.left_at)

    def test_move_creates_a_linked_pair(self):
        out_txn, in_txn = services.move_between_tables(self.a, self.b, self.player, Decimal(60000), self.owner)
        self.assertEqual(out_txn.type, Transaction.Type.TABLE_MOVE_OUT)
        self.assertEqual(in_txn.type, Transaction.Type.TABLE_MOVE_IN)
        self.assertEqual(out_txn.linked_transaction_id, in_txn.pk)
        self.assertEqual(in_txn.linked_transaction_id, out_txn.pk)

    def test_cannot_move_more_than_the_player_holds(self):
        with self.assertRaises(InvalidStateError):
            services.move_between_tables(self.a, self.b, self.player, Decimal(150000), self.owner)

    def test_cannot_move_between_games_with_different_chips(self):
        s = self.open(self.t3)
        with self.assertRaises(InvalidStateError):
            services.move_between_tables(self.a, s, self.player, Decimal(1000), self.owner)

    def test_destination_cannot_close_until_the_arrival_is_accepted(self):
        _, in_txn = services.move_between_tables(self.a, self.b, self.player, Decimal(100000), self.owner)
        self.assertEqual(len(selectors.open_game_days().get(pk=self.b.pk).seated_players.all()), 1)
        services.leave_table(self.b, self.player, self.owner)
        self.assertIn('chip move', services.close_blocked_reason(self.b))
        services.accept_arrival(in_txn, self.owner)
        self.assertNotIn('chip move', services.close_blocked_reason(self.b) or '')

    def test_send_back_voids_both_rows_and_reseats_at_the_source(self):
        out_txn, in_txn = services.move_between_tables(self.a, self.b, self.player, Decimal(100000), self.owner)
        with self.assertRaises(InvalidStateError):
            services.send_back_arrival(in_txn, self.owner, '  ')
        services.send_back_arrival(in_txn, self.owner, 'wrong table')
        out_txn.refresh_from_db()
        in_txn.refresh_from_db()
        self.assertTrue(out_txn.is_voided and in_txn.is_voided)
        self.assertIsNone(GameDayPlayer.objects.get(game_day=self.a, player=self.player).left_at)
        self.assertIsNotNone(GameDayPlayer.objects.get(game_day=self.b, player=self.player).left_at)
        self.assertEqual(selectors.player_chips_held(self.player, self.a), Decimal(100000))

    def test_move_endpoint_and_pending_arrival_on_the_destination(self):
        services.assign_cashier_to_game_day(self.cashier_a, self.a)
        self.client.force_authenticate(self.cashier_a)
        response = self.client.post(
            f'/api/game-days/{self.a.pk}/move/',
            {'player': self.player.pk, 'destination': self.b.pk, 'amount': '100000'}, format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.client.force_authenticate(self.owner)
        detail = self.client.get(f'/api/game-days/{self.b.pk}/')
        self.assertEqual(len(detail.data['pending_arrivals']), 1)
        self.assertEqual(detail.data['pending_arrivals'][0]['player_name'], 'Mover')

    def test_a_cashier_on_another_game_cannot_record_the_move(self):
        services.assign_cashier_to_game_day(self.cashier_b, self.b)
        with self.assertRaises(AuthorizationError):
            services.move_between_tables(self.a, self.b, self.player, Decimal(1000), self.cashier_b)


class CashierPicksAtLoginTests(APITestCase):
    """2026-12-13: a Cashier chooses their game at every login, and works the game they open."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()  # login throttle
        self.owner = StaffUser.objects.create_user(username='own_pick', password='x', role=StaffUser.Role.OWNER)
        self.cashier = StaffUser.objects.create_user(username='cash_pick', password='1234', role=StaffUser.Role.CASHIER)

    def _go_stale(self):
        from datetime import timedelta
        CashierAssignment.objects.filter(user=self.cashier).update(last_seen_at=timezone.now() - timedelta(minutes=30))

    def _login(self, **extra):
        return self.client.post('/api/auth/login/', {'username': 'cash_pick', 'password': '1234', **extra})

    def test_login_and_logout_drop_the_last_pick(self):
        gd = services.open_game_day(801, timezone.now(), self.owner)
        services.assign_cashier_to_game_day(self.cashier, gd)
        self._go_stale()  # the earlier session was simply closed, not live
        resp = self.client.post('/api/auth/login/', {'username': 'cash_pick', 'password': '1234'})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(CashierAssignment.objects.filter(user=self.cashier).exists())

        services.assign_cashier_to_game_day(self.cashier, gd)
        self.client.force_authenticate(self.cashier)
        self.client.post('/api/auth/logout/', {})
        self.assertFalse(CashierAssignment.objects.filter(user=self.cashier).exists())

    def test_cashier_who_opens_a_game_works_it(self):
        ClubSettings.objects.update_or_create(pk=1, defaults={'require_approval_open_game_day': False})
        first = services.open_game_day(802, timezone.now(), self.owner)
        services.assign_cashier_to_game_day(self.cashier, first)
        self.client.force_authenticate(self.cashier)
        resp = self.client.post('/api/game-days/open/', {'number': 803})
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(CashierAssignment.objects.get(user=self.cashier).game_day_id, resp.data['id'])

    def test_game_picks_switches_and_leaving_are_logged(self):
        first = services.open_game_day(804, timezone.now(), self.owner)
        second = services.open_game_day(805, timezone.now(), self.owner, table=Table.objects.create(game=Game.objects.create(name='Pick Hold'), name='T9', default_buy_in=Decimal(1000)))
        services.assign_cashier_to_game_day(self.cashier, first)
        services.assign_cashier_to_game_day(self.cashier, first)  # same game again: nothing new
        started = ActivityLog.objects.filter(actor=self.cashier, action=ActivityLog.Action.GAME_STARTED)
        self.assertEqual(started.count(), 1)

        services.assign_cashier_to_game_day(self.cashier, second)
        latest = started.order_by('-id').first()
        self.assertEqual(started.count(), 2)
        self.assertEqual(latest.details['switched_from'], first.pk)
        self.assertEqual(latest.game_day_id, second.pk)

        self.client.force_authenticate(self.cashier)
        self.client.post('/api/auth/logout/', {})
        left = ActivityLog.objects.get(actor=self.cashier, action=ActivityLog.Action.GAME_LEFT)
        self.assertEqual(left.game_day_id, second.pk)

    def test_live_game_on_another_device_asks_before_taking_over(self):
        gd = services.open_game_day(806, timezone.now(), self.owner)
        first = self._login()
        self.assertEqual(first.status_code, 200)
        services.assign_cashier_to_game_day(self.cashier, gd)

        asked = self._login()
        self.assertEqual(asked.status_code, 409)
        self.assertEqual(asked.data['code'], 'game_in_use')
        self.assertIn('Game-Day #806', asked.data['game'])
        self.assertTrue(CashierAssignment.objects.filter(user=self.cashier).exists())  # nothing taken yet

        took = self._login(takeover=True)
        self.assertEqual(took.status_code, 200)
        self.assertEqual(CashierAssignment.objects.get(user=self.cashier).game_day_id, gd.pk)  # same game kept

        # The first device's tokens stop working the moment someone takes over.
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {first.data['access']}")
        self.assertEqual(self.client.get('/api/game-days/current/').status_code, 401)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {took.data['access']}")
        self.assertEqual(self.client.get('/api/game-days/current/').status_code, 200)

    def test_stale_session_is_not_asked_about(self):
        gd = services.open_game_day(807, timezone.now(), self.owner)
        services.assign_cashier_to_game_day(self.cashier, gd)
        self._go_stale()
        resp = self._login()
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(CashierAssignment.objects.filter(user=self.cashier).exists())  # chooses again

    def test_unlock_checks_the_pin_and_counts_failures(self):
        self.client.force_authenticate(self.cashier)
        self.assertEqual(self.client.post('/api/auth/unlock/', {'secret': '1234'}).status_code, 204)
        bad = self.client.post('/api/auth/unlock/', {'secret': '9999'})
        self.assertEqual(bad.status_code, 400)
        for _ in range(4):
            last = self.client.post('/api/auth/unlock/', {'secret': '9999'})
        self.assertEqual(last.status_code, 403)
        self.assertTrue(last.data['locked'])
        self.cashier.refresh_from_db()
        self.assertIsNotNone(self.cashier.locked_until)


class OneCashierPerGameTests(APITestCase):
    """2026-12-13: with `one_cashier_per_game` on, a game has one live Cashier at a time."""

    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='own_one', password='x', role=StaffUser.Role.OWNER)
        self.ali = StaffUser.objects.create_user(username='ali_one', password='1234', role=StaffUser.Role.CASHIER)
        self.simbi = StaffUser.objects.create_user(username='simbi_one', password='1234', role=StaffUser.Role.CASHIER)
        ClubSettings.objects.update_or_create(pk=1, defaults={'require_approval_open_game_day': False})
        self.gd = services.open_game_day(901, timezone.now(), self.owner)

    def _turn_on(self):
        ClubSettings.objects.filter(pk=1).update(one_cashier_per_game=True)

    def test_off_by_default_several_cashiers_share_a_game(self):
        services.assign_cashier_to_game_day(self.ali, self.gd)
        services.assign_cashier_to_game_day(self.simbi, self.gd)
        self.assertEqual(CashierAssignment.objects.filter(game_day=self.gd).count(), 2)

    def test_second_cashier_is_refused_and_told_who_has_it(self):
        self._turn_on()
        services.assign_cashier_to_game_day(self.ali, self.gd)
        self.client.force_authenticate(self.simbi)
        resp = self.client.post(f'/api/game-days/{self.gd.pk}/work-here/')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('ali_one', str(resp.data))
        self.assertFalse(CashierAssignment.objects.filter(user=self.simbi).exists())

    def test_same_cashier_picking_again_is_fine(self):
        self._turn_on()
        services.assign_cashier_to_game_day(self.ali, self.gd)
        services.assign_cashier_to_game_day(self.ali, self.gd)
        self.assertEqual(CashierAssignment.objects.filter(game_day=self.gd).count(), 1)

    def test_game_frees_up_when_the_first_cashier_logs_out(self):
        self._turn_on()
        services.assign_cashier_to_game_day(self.ali, self.gd)
        services.release_cashier_game(self.ali)
        services.assign_cashier_to_game_day(self.simbi, self.gd)
        self.assertEqual(CashierAssignment.objects.get(game_day=self.gd).user_id, self.simbi.pk)

    def test_abandoned_session_does_not_hold_the_game(self):
        from datetime import timedelta
        self._turn_on()
        services.assign_cashier_to_game_day(self.ali, self.gd)
        CashierAssignment.objects.filter(user=self.ali).update(last_seen_at=timezone.now() - timedelta(minutes=30))
        services.assign_cashier_to_game_day(self.simbi, self.gd)
        self.assertEqual(list(CashierAssignment.objects.filter(game_day=self.gd).values_list('user', flat=True)),
                         [self.simbi.pk])

    def test_open_games_lists_who_is_working_each(self):
        self._turn_on()
        services.assign_cashier_to_game_day(self.ali, self.gd)
        self.client.force_authenticate(self.simbi)
        resp = self.client.get('/api/game-days/open-games/')
        self.assertEqual([w['id'] for w in resp.data['results'][0]['working_cashiers']], [self.ali.pk])

    def test_owner_can_turn_it_on(self):
        self.client.force_authenticate(self.owner)
        resp = self.client.patch('/api/club-settings/', {'one_cashier_per_game': True})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.data['one_cashier_per_game'])

    def test_owner_releases_a_cashier_and_it_is_logged(self):
        self._turn_on()
        services.assign_cashier_to_game_day(self.ali, self.gd)
        self.client.force_authenticate(self.owner)
        resp = self.client.post(f'/api/game-days/{self.gd.pk}/release-cashier/', {'cashier': self.ali.pk})
        self.assertEqual(resp.status_code, 204)
        self.assertFalse(CashierAssignment.objects.filter(user=self.ali).exists())
        entry = ActivityLog.objects.filter(action=ActivityLog.Action.GAME_LEFT).latest('id')
        self.assertIn('released by', entry.summary)
        services.assign_cashier_to_game_day(self.simbi, self.gd)  # the game is free now

    def test_a_cashier_cannot_release_another_cashier(self):
        services.assign_cashier_to_game_day(self.ali, self.gd)
        self.client.force_authenticate(self.simbi)
        resp = self.client.post(f'/api/game-days/{self.gd.pk}/release-cashier/', {'cashier': self.ali.pk})
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(CashierAssignment.objects.filter(user=self.ali).exists())

    def test_releasing_someone_not_on_the_game_is_refused(self):
        self.client.force_authenticate(self.owner)
        resp = self.client.post(f'/api/game-days/{self.gd.pk}/release-cashier/', {'cashier': self.ali.pk})
        self.assertEqual(resp.status_code, 400)

    def test_quiet_window_is_a_club_setting(self):
        from datetime import timedelta
        self._turn_on()
        services.assign_cashier_to_game_day(self.ali, self.gd)
        CashierAssignment.objects.filter(user=self.ali).update(last_seen_at=timezone.now() - timedelta(minutes=5))
        ClubSettings.objects.filter(pk=1).update(session_live_minutes=3)
        services.assign_cashier_to_game_day(self.simbi, self.gd)  # 5 min quiet > 3 min window: free
        self.assertEqual(CashierAssignment.objects.get(game_day=self.gd).user_id, self.simbi.pk)

    def test_window_must_be_2_to_120_minutes(self):
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.patch('/api/club-settings/', {'session_live_minutes': 1}).status_code, 400)
        self.assertEqual(self.client.patch('/api/club-settings/', {'session_live_minutes': 30}).status_code, 200)
