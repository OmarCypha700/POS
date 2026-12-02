from datetime import timedelta

from django.utils import timezone
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from apps.platform_core.context import set_current_tenant

from . import services

LAST_SEEN_RESOLUTION = timedelta(minutes=5)


class DeviceTokenAuthentication(BaseAuthentication):
    """`Authorization: Bearer <opaque token>`. Sets the tenant context from the token —
    the only place a request's tenant is decided (ADR-039)."""

    keyword = b"bearer"

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts or parts[0].lower() != self.keyword:
            return None
        if len(parts) != 2:
            raise AuthenticationFailed("Invalid authorization header.")
        token = services.resolve_access_token(parts[1].decode("ascii", errors="ignore"))
        if token is None:
            raise AuthenticationFailed("Invalid or expired token.")
        set_current_tenant(token.tenant_id)  # reset by RequestContextMiddleware
        device = token.device
        now = timezone.now()
        if device.last_seen_at is None or now - device.last_seen_at > LAST_SEEN_RESOLUTION:
            type(device).all_tenants.filter(pk=device.pk).update(last_seen_at=now)
        return token.membership.user, token

    def authenticate_header(self, request):
        return 'Bearer realm="api"'


class DeviceTokenScheme(OpenApiAuthenticationExtension):
    target_class = "apps.accounts.authentication.DeviceTokenAuthentication"
    name = "deviceToken"

    def get_security_definition(self, auto_schema):
        return {"type": "http", "scheme": "bearer", "bearerFormat": "opaque"}
