from collections import defaultdict

from django.core.management.base import BaseCommand
from django_tenants.utils import get_tenant_model, schema_context


def find_duplicate_active_names():
    """{lowercased trimmed name: [Player, ...]} for active players sharing a name — current schema only."""
    from accounts.models import Player

    groups = defaultdict(list)
    # .only(): this runs BEFORE accounts.0011, so it must not select columns that migration adds (creation_key).
    qs = Player.objects.filter(is_active=True).only('id', 'display_name', 'account_code', 'created_at').order_by('id')
    for player in qs:
        groups[' '.join(player.display_name.lower().split())].append(player)
    return {name: players for name, players in groups.items() if len(players) > 1}


class Command(BaseCommand):
    help = (
        'Lists active players that share a name (case-insensitive) in every club. Run this BEFORE deploying '
        'accounts.0011 (unique player names): the migration refuses to run while any exist. Fix each by '
        'renaming a player (add an initial/nickname) or deactivating the extra.'
    )

    def handle(self, *args, **options):
        total = 0
        for client in get_tenant_model().objects.exclude(schema_name='public'):
            with schema_context(client.schema_name):
                dupes = find_duplicate_active_names()
                for name, players in dupes.items():
                    total += 1
                    self.stdout.write(self.style.WARNING(f'[{client.schema_name}] "{name}"'))
                    for p in players:
                        self.stdout.write(f'    id={p.id} code={p.account_code} name={p.display_name!r} created={p.created_at:%Y-%m-%d}')
        self.stdout.write(self.style.SUCCESS('No duplicate names.') if not total else f'{total} duplicate name(s).')
