from django.db import models

from .features import PLAN_CHOICES
from django_tenants.models import DomainMixin, TenantMixin


class Client(TenantMixin):
    """
    One row per club — this IS the tenant. `django_tenants` creates and
    migrates a real Postgres schema for each row on save() (see
    `auto_create_schema` below), and every TENANT_APPS table (accounts,
    gaming, payments, ...) then lives entirely inside that schema: a
    club's players, transactions, staff logins, etc. are physically
    separate from every other club's, not just filtered by a foreign key.

    This model itself lives in the `public` schema (it's in SHARED_APPS),
    since a club has to be identifiable before its own schema can be
    switched into.
    """

    name = models.CharField(max_length=200)
    created_on = models.DateField(auto_now_add=True)
    # On/off switch for suspending a club without deleting its schema/data —
    # enforced by tenants.middleware.SuspendedClubMiddleware (2026-12-12).
    is_active = models.BooleanField(default=True)

    # Plan + per-feature overrides (2026-12-12) — see tenants/features.py.
    # A missing override key falls back to what the plan includes.
    plan = models.CharField(max_length=20, choices=PLAN_CHOICES, default='full')
    feature_overrides = models.JSONField(default=dict, blank=True)

    # django_tenants' default — spelled out because it's the whole point:
    # saving a new Client automatically creates and migrates its schema.
    auto_create_schema = True

    def __str__(self):
        return self.name


class Domain(DomainMixin):
    """
    Maps a hostname to a Client — e.g. `acme-club.yourapp.com` -> the
    "Acme Club" tenant. `TenantMainMiddleware` reads the request's Host
    header and looks it up here to decide which schema to run the request
    against. A Client can have more than one Domain row (useful later for
    a custom domain alongside the default one); `is_primary` marks which
    one is canonical.
    """


class ProvisionJob(models.Model):
    """
    One "create a club" request from the platform portal (2026-12-12).
    Creating a tenant runs the whole migration set for its new schema, far
    too slow for a web request, so the portal saves one of these and a
    Celery task (tenants.tasks.provision_club) does the work. The temporary
    owner password is NOT stored here — it is generated in the portal view,
    shown once, and handed to the task as an argument.
    """

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        RUNNING = 'RUNNING', 'Running'
        DONE = 'DONE', 'Done'
        FAILED = 'FAILED', 'Failed'

    club_name = models.CharField(max_length=200)
    schema_name = models.CharField(max_length=63)
    domain = models.CharField(max_length=253)
    owner_username = models.CharField(max_length=150)
    owner_name = models.CharField(max_length=150, blank=True)
    plan = models.CharField(max_length=20, choices=PLAN_CHOICES, default='full')
    seed_demo = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.club_name} ({self.status})'


class ClubDailyStats(models.Model):
    """
    One row per club per day, written by tenants.tasks.collect_daily_stats
    (2026-12-12). Lives in the public schema so the portal can chart every
    club without switching schemas on each page load. Counts and totals
    only — never player names.
    """

    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name='daily_stats')
    date = models.DateField()
    metrics = models.JSONField(default=dict)

    class Meta:
        unique_together = [('client', 'date')]
        ordering = ['-date']
        verbose_name_plural = 'club daily stats'

    def __str__(self):
        return f'{self.client} {self.date}'
