"""
Per-club feature switches ("plans"), added 2026-12-12.

The platform decides which features a club has (via its plan, plus
per-feature overrides); the Owner's own ClubSettings are a separate thing
and can only tune features the club already has. A missing key means ON,
so every existing club — and any feature added later — keeps working
until the platform deliberately turns it off.
"""

from django.db import connection
from rest_framework.permissions import BasePermission

# key -> label shown in the portal
FEATURES = {
    'deals': 'Deals (transfers, profit split, deals ledger)',
    'tips': 'Tips (service staff, masseuse, others)',
    'club_banks': 'Club receiving banks (Transfer/POS bank picker)',
    'activity_log': 'Activity log',
    'multi_table': 'Several games open at once (tables, slots, chip moves)',
}

# plan -> features it includes. 'full' is the default for every club.
PLANS = {
    'full': set(FEATURES),
    'standard': {'tips', 'club_banks', 'activity_log'},
    'basic': {'tips'},
}
PLAN_CHOICES = [('full', 'Full'), ('standard', 'Standard'), ('basic', 'Basic')]


def club_features(client):
    """{key: bool} for one Client — plan first, then per-feature overrides."""
    included = PLANS.get(client.plan, PLANS['full'])
    overrides = client.feature_overrides or {}
    return {key: bool(overrides.get(key, key in included)) for key in FEATURES}


def feature_enabled(key, client=None):
    client = client or getattr(connection, 'tenant', None)
    if client is None or not hasattr(client, 'plan'):
        return True
    return club_features(client).get(key, True)


def RequiresFeature(key):
    """DRF permission class factory: `permission_classes = [IsOwner, RequiresFeature('deals')]`."""

    class _RequiresFeature(BasePermission):
        message = 'This feature is not included in your club\'s plan.'

        def has_permission(self, request, view):
            return feature_enabled(key)

    _RequiresFeature.__name__ = f'RequiresFeature_{key}'
    return _RequiresFeature
