"""Optional limit to known networks (D8-7)."""

import ipaddress

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponseForbidden


def parse_networks(values):
    try:
        return [ipaddress.ip_network(v.strip(), strict=False) for v in values if v.strip()]
    except ValueError as exc:
        raise ImproperlyConfigured(f"STAFF_ALLOWED_NETWORKS: {exc}") from None


def client_ip(request):
    """The caller's address. Behind Caddy, Django sees Caddy's address in REMOTE_ADDR and the
    caller in X-Forwarded-For; only the last hop added by our own proxy is trusted."""
    if getattr(settings, "BEHIND_PROXY", False):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[-1].strip()
    return request.META.get("REMOTE_ADDR", "")


class AllowedNetworksMiddleware:
    """Refuse every request from outside STAFF_ALLOWED_NETWORKS, when it is set. The health
    check stays open for the proxy, and check-in for installations (they authenticate with
    their own token and can reach nothing else)."""

    OPEN_PATHS = ("/healthz", "/api/check-in")

    def __init__(self, get_response):
        self.get_response = get_response
        self.networks = parse_networks(getattr(settings, "STAFF_ALLOWED_NETWORKS", []))

    def __call__(self, request):
        if self.networks and request.path not in self.OPEN_PATHS:
            try:
                ip = ipaddress.ip_address(client_ip(request))
            except ValueError:
                ip = None
            if ip is None or not any(ip in net for net in self.networks):
                return HttpResponseForbidden("Not available from this network.")
        return self.get_response(request)
