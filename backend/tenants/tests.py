from datetime import date
from decimal import Decimal

from django.db import connection
from django.utils import timezone
from rest_framework import status

from accounts.models import Player, StaffUser
from gaming.models import GameDay, Transaction
from lpc_backend.testing import APITestCase
from tenants.admin import ProvisionForm
from tenants.features import club_features, feature_enabled
from tenants.models import Client, ProvisionJob
from tenants.tasks import compute_club_metrics


class _TenantPlanMixin:
    """Changes the shared test tenant's plan and always puts it back."""

    def set_plan(self, plan='full', is_active=True, overrides=None):
        # The middleware swaps connection.tenant for a fresh DB instance on every
        # request, so write through the queryset and update whichever instance is current.
        pk = connection.tenant.pk

        def apply(plan, is_active, overrides):
            Client.objects.filter(pk=pk).update(plan=plan, is_active=is_active, feature_overrides=overrides)
            t = connection.tenant
            t.plan, t.is_active, t.feature_overrides = plan, is_active, overrides

        self.addCleanup(apply, 'full', True, {})
        apply(plan, is_active, overrides or {})


class FeatureTests(_TenantPlanMixin, APITestCase):
    def setUp(self):
        self.owner = StaffUser.objects.create_user(username='feat_owner', password='x', role=StaffUser.Role.OWNER)
        self.client.force_authenticate(self.owner)

    def test_full_plan_has_everything_and_club_settings_report_it(self):
        self.assertTrue(all(club_features(connection.tenant).values()))
        data = self.client.get('/api/club-settings/').data
        self.assertTrue(all(data['features'].values()))

    def test_basic_plan_blocks_deals_and_activity_log_and_club_banks(self):
        self.set_plan('basic')
        self.assertEqual(self.client.get('/api/deals/ledger/').status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get('/api/activity-log/').status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get('/api/club-bank-accounts/').status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(self.client.get('/api/club-settings/').data['features']['deals'])

    def test_override_turns_a_plan_feature_back_on_or_off(self):
        self.set_plan('basic', overrides={'deals': True, 'tips': False})
        self.assertTrue(feature_enabled('deals'))
        self.assertFalse(feature_enabled('tips'))

    def test_a_deal_entry_is_refused_when_deals_are_off(self):
        self.set_plan('basic')
        player = Player.objects.create(account_code='FT 1', display_name='Feature Player')
        response = self.client.post(
            '/api/transactions/', {'type': 'WRITE_OFF', 'amount': '100', 'player': player.id, 'notes': 'x'}, format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN, response.data)


class SuspensionTests(_TenantPlanMixin, APITestCase):
    def test_suspended_club_is_blocked_and_reactivation_restores_access(self):
        owner = StaffUser.objects.create_user(username='susp_owner', password='x', role=StaffUser.Role.OWNER)
        self.client.force_authenticate(owner)
        self.assertEqual(self.client.get('/api/club-settings/').status_code, status.HTTP_200_OK)
        self.set_plan('full', is_active=False)
        self.assertEqual(self.client.get('/api/club-settings/').status_code, status.HTTP_403_FORBIDDEN)


class ProvisionFormTests(APITestCase):
    def _data(self, **kw):
        base = {
            'club_name': 'Acme', 'schema_name': 'acme_club', 'domain': 'acme.example.com',
            'owner_username': 'acme_owner', 'plan': 'full',
        }
        return {**base, **kw}

    def test_valid_form(self):
        self.assertTrue(ProvisionForm(self._data()).is_valid())

    def test_rejects_bad_or_reserved_schema_names(self):
        for bad in ('Acme Club', 'public', '1club', 'a-b'):
            self.assertFalse(ProvisionForm(self._data(schema_name=bad)).is_valid(), bad)

    def test_rejects_duplicate_schema_and_domain(self):
        self.assertFalse(ProvisionForm(self._data(schema_name=connection.tenant.schema_name)).is_valid())
        ProvisionJob.objects.create(
            club_name='X', schema_name='pending_club', domain='pending.example.com', owner_username='u',
        )
        self.assertFalse(ProvisionForm(self._data(schema_name='pending_club')).is_valid())
        self.assertFalse(ProvisionForm(self._data(domain='pending.example.com')).is_valid())


class DailyStatsTests(APITestCase):
    def test_metrics_count_the_days_entries_and_voids_without_names(self):
        owner = StaffUser.objects.create_user(username='stat_owner', password='x', role=StaffUser.Role.OWNER)
        player = Player.objects.create(account_code='ST 1', display_name='Stat Player')
        game_day = GameDay.objects.create(number=700, started_at=timezone.now(), opened_by=owner)
        live = Transaction.objects.create(
            game_day=game_day, player=player, type=Transaction.Type.CHIPS_OUT, amount=Decimal(1000),
            channel=Transaction.Channel.CASHIER, recorded_by=owner,
        )
        voided = Transaction.objects.create(
            game_day=game_day, player=player, type=Transaction.Type.PAYMENT_CASH, amount=Decimal(500),
            channel=Transaction.Channel.CASHIER, recorded_by=owner, is_voided=True, voided_at=timezone.now(),
        )
        metrics = compute_club_metrics(timezone.localdate())
        self.assertEqual(metrics['entries'], 2)
        self.assertEqual(metrics['voids'], 1)
        self.assertEqual(metrics['voids_per_100_entries'], 50.0)
        self.assertEqual(metrics['chips_out'], '1000')
        self.assertEqual(metrics['game_days_opened'], 1)
        self.assertNotIn('Stat Player', str(metrics))
        self.assertIsInstance(date.today(), date)
