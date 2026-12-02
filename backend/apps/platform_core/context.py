"""Request-scoped context: tenant, correlation id, actor (ADR-039).

The tenant is set only by the authentication layer (from the token) or explicitly by
platform services such as sign-up. It is never read from request bodies or URLs.
"""

import contextvars
import uuid
from contextlib import contextmanager

_tenant_id = contextvars.ContextVar("tenant_id", default=None)
_platform_scope = contextvars.ContextVar("platform_scope", default=False)
_correlation_id = contextvars.ContextVar("correlation_id", default=None)


class TenantContextMissing(RuntimeError):
    """A tenant-scoped query ran without a tenant in context. This is a bug, not a 4xx."""


def current_tenant_id():
    return _tenant_id.get()


def set_current_tenant(tenant_id):
    return _tenant_id.set(tenant_id)


def reset_current_tenant(token):
    _tenant_id.reset(token)


@contextmanager
def tenant_context(tenant):
    tenant_id = getattr(tenant, "pk", tenant)
    if isinstance(tenant_id, str):
        tenant_id = uuid.UUID(tenant_id)
    token = _tenant_id.set(tenant_id)
    try:
        yield
    finally:
        _tenant_id.reset(token)


def in_platform_scope():
    return _platform_scope.get()


@contextmanager
def platform_scope():
    """Explicitly allow unscoped access. Only for platform code (auth lookup, seeding)."""
    token = _platform_scope.set(True)
    try:
        yield
    finally:
        _platform_scope.reset(token)


def current_correlation_id():
    return _correlation_id.get()


def set_correlation_id(value):
    return _correlation_id.set(value)


def reset_correlation_id(token):
    _correlation_id.reset(token)
