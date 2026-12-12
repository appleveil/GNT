"""
The platform portal (2026-12-12): Django admin served from the public schema
only (see lpc_backend/urls_public.py). Platform superusers are StaffUser rows
in the public schema; they are separate from every club's own staff.
"""

import re
import secrets
from datetime import timedelta

from django import forms
from django.contrib import admin, messages
from django.db.models import Max
from django.shortcuts import redirect, render
from django.urls import path, reverse
from django.utils import timezone
from django_tenants.utils import tenant_context

from .features import FEATURES, PLAN_CHOICES, club_features
from .models import Client, ClubDailyStats, Domain, ProvisionJob
from .tasks import migrate_club, provision_club

SLUG_RE = re.compile(r'^[a-z][a-z0-9_]{1,40}$')


def _temp_password():
    return ''.join(secrets.choice('abcdefghjkmnpqrstuvwxyz23456789') for _ in range(10))


class ProvisionForm(forms.Form):
    club_name = forms.CharField(max_length=200)
    schema_name = forms.CharField(
        max_length=41, help_text='Lowercase letters, digits and underscores, e.g. "acme_club". Cannot be changed later.',
    )
    domain = forms.CharField(max_length=253, help_text='Hostname that opens this club, e.g. acme.yourapp.com (no port).')
    owner_username = forms.CharField(max_length=150)
    owner_name = forms.CharField(max_length=150, required=False, help_text='Owner\'s first name (optional).')
    plan = forms.ChoiceField(choices=PLAN_CHOICES, initial='full')
    seed_demo = forms.BooleanField(required=False, label='Seed demo data (games, tables, sample players)')

    def clean_schema_name(self):
        value = self.cleaned_data['schema_name'].strip().lower()
        if not SLUG_RE.match(value) or value in ('public', 'pg_catalog', 'information_schema'):
            raise forms.ValidationError('Use lowercase letters, digits and underscores, starting with a letter.')
        if Client.objects.filter(schema_name=value).exists() or ProvisionJob.objects.filter(
            schema_name=value, status__in=['PENDING', 'RUNNING', 'DONE'],
        ).exists():
            raise forms.ValidationError('A club with this schema name already exists or is being created.')
        return value

    def clean_domain(self):
        value = self.cleaned_data['domain'].strip().lower()
        if Domain.objects.filter(domain=value).exists() or ProvisionJob.objects.filter(
            domain=value, status__in=['PENDING', 'RUNNING'],
        ).exists():
            raise forms.ValidationError('This domain is already in use.')
        return value


class DomainInline(admin.TabularInline):
    model = Domain
    extra = 0


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ('name', 'schema_name', 'plan', 'is_active', 'domains', 'last_stats', 'created_on')
    list_filter = ('is_active', 'plan')
    search_fields = ('name', 'schema_name')
    readonly_fields = ('schema_name', 'effective_features')
    fields = ('name', 'schema_name', 'is_active', 'plan', 'feature_overrides', 'effective_features')
    inlines = [DomainInline]
    actions = ['suspend', 'reactivate', 'reset_owner_password', 'retry_migrations']

    def has_add_permission(self, request):
        return False  # clubs are created through the provisioning form below

    def has_delete_permission(self, request, obj=None):
        return False  # dropping a club's schema is never a button press

    def get_urls(self):
        return [
            path('provision/', self.admin_site.admin_view(self.provision_view), name='tenants_client_provision'),
            path('overview/', self.admin_site.admin_view(self.overview_view), name='tenants_client_overview'),
        ] + super().get_urls()

    def changelist_view(self, request, extra_context=None):
        extra_context = {
            **(extra_context or {}),
            'provision_url': reverse('admin:tenants_client_provision'),
            'overview_url': reverse('admin:tenants_client_overview'),
        }
        return super().changelist_view(request, extra_context)

    change_list_template = 'admin/tenants/client/change_list.html'

    @admin.display(description='Domains')
    def domains(self, obj):
        return ', '.join(d.domain for d in obj.domains.all())

    @admin.display(description='Last stats')
    def last_stats(self, obj):
        return obj.daily_stats.aggregate(m=Max('date'))['m'] or '—'

    @admin.display(description='Features in effect')
    def effective_features(self, obj):
        if not obj.pk:
            return ''
        return ', '.join(f'{k}: {"on" if v else "off"}' for k, v in club_features(obj).items())

    def save_model(self, request, obj, form, change):
        overrides = obj.feature_overrides or {}
        unknown = [k for k in overrides if k not in FEATURES]
        if unknown:
            messages.warning(request, f'Ignored unknown feature keys: {", ".join(unknown)}')
            obj.feature_overrides = {k: v for k, v in overrides.items() if k in FEATURES}
        super().save_model(request, obj, form, change)

    # --- provisioning ---------------------------------------------------
    def provision_view(self, request):
        form = ProvisionForm(request.POST or None)
        if request.method == 'POST' and form.is_valid():
            d = form.cleaned_data
            job = ProvisionJob.objects.create(
                club_name=d['club_name'], schema_name=d['schema_name'], domain=d['domain'],
                owner_username=d['owner_username'], owner_name=d['owner_name'], plan=d['plan'], seed_demo=d['seed_demo'],
            )
            password = _temp_password()
            try:
                provision_club.delay(job.pk, password)
            except Exception as exc:  # noqa: BLE001 — broker down: say so instead of a 500
                job.status = ProvisionJob.Status.FAILED
                job.error = f'Could not queue the task (is the Celery worker/Redis running?): {exc}'
                job.finished_at = timezone.now()
                job.save()
                messages.error(request, job.error)
            else:
                messages.success(
                    request,
                    f'Creating "{job.club_name}"… Owner login: {job.owner_username} / temporary password {password} '
                    f'(shown once — the Owner must change it at first login). Watch the status under Provision jobs.',
                )
            return redirect('admin:tenants_provisionjob_changelist')
        context = {**self.admin_site.each_context(request), 'form': form, 'title': 'Create a club', 'opts': self.model._meta}
        return render(request, 'admin/tenants/client/provision.html', context)

    # --- overview / analytics ------------------------------------------
    def overview_view(self, request):
        since = timezone.localdate() - timedelta(days=30)
        rows = []
        for client in Client.objects.exclude(schema_name='public').order_by('name'):
            stats = list(client.daily_stats.filter(date__gte=since))
            sum_ = lambda key: sum(float(s.metrics.get(key, 0) or 0) for s in stats)  # noqa: E731
            entries = sum_('entries')
            rows.append({
                'client': client,
                'days_with_stats': len(stats),
                'game_days': int(sum_('game_days_closed')),
                'new_players': int(sum_('players_new')),
                'entries': int(entries),
                'void_rate': round(sum_('voids') * 100 / entries, 1) if entries else 0,
                'payouts_failed': int(sum_('payouts_failed')),
                'logins': int(sum_('logins')),
                'chips_out': f'{sum_("chips_out"):,.0f}',
                'codes_free': stats[0].metrics.get('account_codes_free', '—') if stats else '—',
            })
        context = {**self.admin_site.each_context(request), 'rows': rows, 'since': since, 'title': 'Platform overview (last 30 days)'}
        return render(request, 'admin/tenants/client/overview.html', context)

    # --- actions ---------------------------------------------------------
    @admin.action(description='Suspend selected clubs')
    def suspend(self, request, queryset):
        n = queryset.update(is_active=False)
        self.message_user(request, f'Suspended {n} club(s). Their staff are blocked immediately.')

    @admin.action(description='Reactivate selected clubs')
    def reactivate(self, request, queryset):
        n = queryset.update(is_active=True)
        self.message_user(request, f'Reactivated {n} club(s).')

    @admin.action(description="Reset the Owner's password (new temporary password shown once)")
    def reset_owner_password(self, request, queryset):
        from accounts.models import StaffUser

        for client in queryset:
            with tenant_context(client):
                owner = StaffUser.objects.filter(role=StaffUser.Role.OWNER, is_active=True).order_by('id').first()
                if owner is None:
                    messages.error(request, f'{client.name}: no active Owner found.')
                    continue
                password = _temp_password()
                owner.set_password(password)
                owner.must_set_pin = True
                owner.failed_logins = 0
                owner.locked_until = None
                owner.save()
            messages.success(request, f'{client.name}: login "{owner.username}" / temporary password {password} (shown once).')

    @admin.action(description='Re-run migrations for selected clubs')
    def retry_migrations(self, request, queryset):
        for client in queryset:
            migrate_club.delay(client.schema_name)
        self.message_user(request, f'Queued migrations for {queryset.count()} club(s).')


@admin.register(ProvisionJob)
class ProvisionJobAdmin(admin.ModelAdmin):
    list_display = ('club_name', 'schema_name', 'domain', 'status', 'created_at', 'finished_at')
    list_filter = ('status',)
    readonly_fields = [f.name for f in ProvisionJob._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ClubDailyStats)
class ClubDailyStatsAdmin(admin.ModelAdmin):
    list_display = ('client', 'date', 'entries', 'game_days', 'new_players', 'voids_per_100')
    list_filter = ('client', 'date')
    readonly_fields = ('client', 'date', 'metrics')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description='Entries')
    def entries(self, obj):
        return obj.metrics.get('entries')

    @admin.display(description='Game-days closed')
    def game_days(self, obj):
        return obj.metrics.get('game_days_closed')

    @admin.display(description='New players')
    def new_players(self, obj):
        return obj.metrics.get('players_new')

    @admin.display(description='Voids / 100')
    def voids_per_100(self, obj):
        return obj.metrics.get('voids_per_100_entries')
