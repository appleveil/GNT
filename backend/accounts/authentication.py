"""
Cashier sessions (2026-12-13).

A Cashier has exactly one live session: the token pair from their latest login.
Each pair carries that login's `sid`; StaffUser.session_id holds the current one,
so a session that someone took over from another device is refused at once
instead of lingering until its token expires. Everyone else is unaffected.
"""
from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication

# A Cashier who holds a game and was seen this recently is "live" on another device.
SESSION_LIVE_MINUTES = 10
TOUCH_EVERY_SECONDS = 60


def session_live_minutes():
    """How long a quiet Cashier session still holds its game (Owner setting; 10 by default)."""
    from gaming.models import ClubSettings
    return ClubSettings.load().session_live_minutes or SESSION_LIVE_MINUTES


def cashier_session_is_live(assignment, minutes=None):
    minutes = session_live_minutes() if minutes is None else minutes
    return assignment.last_seen_at >= timezone.now() - timedelta(minutes=minutes)


class SessionJWTAuthentication(JWTAuthentication):
    def authenticate(self, request):
        result = super().authenticate(request)
        if result is None:
            return None
        user, token = result
        if user.role == 'CASHIER':
            if not token.get('sid') or token.get('sid') != user.session_id:
                raise AuthenticationFailed('You were signed out because this account signed in on another device.')
            self._touch(user)
        return user, token

    @staticmethod
    def _touch(user):
        from django.db import connection
        # `add` succeeds once per window, so this is one write a minute, not one a request.
        if cache.add(f'seen:{connection.schema_name}:{user.pk}', 1, TOUCH_EVERY_SECONDS):
            from gaming.models import CashierAssignment
            CashierAssignment.objects.filter(user=user).update(last_seen_at=timezone.now())
