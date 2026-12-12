from django.http import JsonResponse
from django.db import connection


class SuspendedClubMiddleware:
    """
    Blocks every request to a suspended club (Client.is_active = False) with
    a 403 — added 2026-12-12 now that the platform portal can suspend a club.
    Must sit right after TenantMainMiddleware (which sets connection.tenant).
    The public schema (the portal itself) is never blocked.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        tenant = getattr(connection, 'tenant', None)
        if tenant is not None and tenant.schema_name != 'public' and not getattr(tenant, 'is_active', True):
            return JsonResponse({'detail': 'This club is suspended. Contact support.'}, status=403)
        return self.get_response(request)
