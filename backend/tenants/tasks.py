"""
Platform tasks (2026-12-12): club provisioning, re-running a club's
migrations, and the nightly per-club stats rollup. All run against the
public schema and switch into a club with `tenant_context` when they need
its data.
"""

import logging
from datetime import date, timedelta
from decimal import Decimal

from celery import shared_task
from django.core.management import call_command
from django.db.models import Count, Q, Sum
from django.utils import timezone
from django_tenants.utils import schema_context, tenant_context

from .models import Client, ClubDailyStats, Domain, ProvisionJob

logger = logging.getLogger(__name__)


@shared_task
def provision_club(job_id, owner_password):
    """Create the Client (and its schema), its Domain and its first Owner."""
    from accounts.models import StaffUser

    job = ProvisionJob.objects.get(pk=job_id)
    job.status = ProvisionJob.Status.RUNNING
    job.save(update_fields=['status'])
    try:
        client = Client(schema_name=job.schema_name, name=job.club_name, plan=job.plan)
        client.save()  # creates and migrates the schema
        Domain.objects.create(domain=job.domain, tenant=client, is_primary=True)
        with tenant_context(client):
            StaffUser.objects.create_user(
                username=job.owner_username, password=owner_password, role=StaffUser.Role.OWNER,
                first_name=job.owner_name, must_set_pin=True,
            )
            if job.seed_demo:
                call_command('seed_demo_data')
        job.status = ProvisionJob.Status.DONE
    except Exception as exc:  # noqa: BLE001 — surfaced in the portal, not swallowed
        logger.exception('Club provisioning failed for %s', job.schema_name)
        job.status = ProvisionJob.Status.FAILED
        job.error = f'{type(exc).__name__}: {exc}'[:2000]
    job.finished_at = timezone.now()
    job.save(update_fields=['status', 'error', 'finished_at'])


@shared_task
def migrate_club(schema_name):
    """Retry migrations for one club — for a club whose migration failed on deploy."""
    call_command('migrate_schemas', schema_name=schema_name, interactive=False)


def compute_club_metrics(day):
    """Counts/totals for one calendar day, inside the *current* tenant schema. No names."""
    from accounts.models import AccountCode, Player, StaffUser
    from gaming.models import ActivityLog, GameDay, Transaction

    def total(qs):
        return str(qs.aggregate(t=Sum('amount'))['t'] or Decimal('0'))

    tx = Transaction.objects.filter(created_at__date=day)
    live = tx.filter(is_voided=False)
    entries = tx.count()
    voids = Transaction.objects.filter(voided_at__date=day).count()
    T = Transaction.Type
    return {
        'game_days_opened': GameDay.objects.filter(started_at__date=day).count(),
        'game_days_closed': GameDay.objects.filter(ended_at__date=day).count(),
        'players_active_total': Player.objects.filter(is_active=True).count(),
        'players_new': Player.objects.filter(created_at__date=day).count(),
        'entries': entries,
        'voids': voids,
        'voids_per_100_entries': round(voids * 100 / entries, 1) if entries else 0,
        'chips_out': total(live.filter(type=T.CHIPS_OUT)),
        'payments_cash': total(live.filter(type=T.PAYMENT_CASH)),
        'payments_transfer': total(live.filter(type=T.PAYMENT_TRANSFER)),
        'payments_pos': total(live.filter(type=T.PAYMENT_POS)),
        'payouts': total(live.filter(type=T.PAYOUT)),
        'rake': total(live.filter(type=T.RAKE)),
        'tips': total(live.filter(type=T.TIP)),
        'payouts_failed': tx.filter(type=T.PAYOUT, status=Transaction.Status.TRANSFER_FAILED).count(),
        'logins': ActivityLog.objects.filter(action=ActivityLog.Action.LOGIN, created_at__date=day).count(),
        'staff_active': StaffUser.objects.filter(is_active=True).count(),
        'account_codes_free': AccountCode.objects.filter(linked_player__isnull=True).count(),
    }


@shared_task
def collect_daily_stats(day_iso=None):
    """Nightly: write yesterday's (or `day_iso`'s) metrics for every active club."""
    day = timezone.localdate() - timedelta(days=1) if day_iso is None else date.fromisoformat(day_iso)
    for client in Client.objects.exclude(schema_name='public'):
        try:
            with tenant_context(client):
                metrics = compute_club_metrics(day)
            with schema_context('public'):
                ClubDailyStats.objects.update_or_create(client=client, date=day, defaults={'metrics': metrics})
        except Exception:  # noqa: BLE001 — one broken club must not stop the rest
            logger.exception('Stats failed for %s', client.schema_name)
