"""Owner-only access for the dashboard endpoints (Phase 14).

identity.md is served to agents as the user's trusted instructions, so a
stranger who can write it controls every agent. These endpoints therefore do
not inherit the API's keyless-dev AllowAny default.
"""

import ipaddress

from django.conf import settings
from django.http.request import split_domain_port
from rest_framework.permissions import BasePermission

from .authentication import request_agent

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "[::1]"}


class OwnerOnly(BasePermission):
    """Owner key or session; agents never; keyless only on dev loopback."""

    message = "Owner access only."

    def has_permission(self, request, view):
        if request_agent(request) is not None:
            return False
        if request.user is not None and request.user.is_authenticated:
            return True
        if settings.REST_API_KEY or not settings.DASHBOARD_ALLOW_ANONYMOUS_LOOPBACK:
            return False
        return is_direct_loopback(request)


def is_direct_loopback(request) -> bool:
    """A same-machine request that no other website could have triggered."""
    try:
        address = ipaddress.ip_address(request.META.get("REMOTE_ADDR", ""))
    except ValueError:
        return False
    if not address.is_loopback:
        return False
    # The Host name check defeats DNS rebinding.
    host = request.get_host()
    if split_domain_port(host)[0] not in LOOPBACK_HOSTS:
        return False
    origin = request.META.get("HTTP_ORIGIN")
    return (
        origin is None
        or origin == f"{request.scheme}://{host}"
        or origin in settings.DASHBOARD_DEV_ORIGINS
    )
