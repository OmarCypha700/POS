"""Authorisation hook used by every API view (doc 05 §7, ADR-024).

platform_core is the lowest module layer, so it cannot import access_control. Instead,
access_control registers its evaluator here at start-up (dependency inversion), and views in
any module declare which permission each action needs.

Every API view must declare ``required_permissions``: a dict mapping the viewset action
(``list``, ``create``, ...) or HTTP method (``GET``, ``POST``, ...) to a permission code, or
to ``PUBLIC``. An action without a declaration is denied. A test enforces that every view
declares its permissions (tests/test_policy_coverage.py).
"""

from decimal import Decimal

from rest_framework.exceptions import NotAuthenticated
from rest_framework.permissions import BasePermission

from .errors import PermissionDeniedError

PUBLIC = "__public__"  # no authentication (health, sign-up, login)
AUTHENTICATED = "__authenticated__"  # any signed-in member, about themselves (me, logout)

_evaluator = None


def register_evaluator(evaluator):
    global _evaluator
    _evaluator = evaluator


def _require_evaluator():
    if _evaluator is None:
        raise RuntimeError("No policy evaluator registered; is apps.access_control installed?")
    return _evaluator


def check(actor, permission_code, *, branch_id=None, register_id=None) -> bool:
    """True if the actor holds the permission in a scope covering the target."""
    if actor is None:
        return False
    return _require_evaluator().check(
        actor, permission_code, branch_id=branch_id, register_id=register_id
    )


def permission_limit(actor, permission_code, key, *, branch_id=None, register_id=None):
    """The limit a condition puts on a permission here, e.g. the largest discount percentage
    (step 4.3): None = no limit, Decimal("0") = not held here."""
    if actor is None:
        return Decimal("0")
    return _require_evaluator().limit(
        actor, permission_code, key, branch_id=branch_id, register_id=register_id
    )


def scope_branch_ids(actor, permission_code):
    """Branch ids the actor may act on for this permission; None means all branches."""
    return _require_evaluator().scope_branch_ids(actor, permission_code)


def scope_targets(actor, permission_code):
    """Finer than scope_branch_ids: None means everything; otherwise (branch_ids,
    register_ids) where branch-scoped grants cover whole branches and register-scoped grants
    cover only their registers. Use for records that belong to a register (sales)."""
    return _require_evaluator().scope_targets(actor, permission_code)


def effective_permissions(actor) -> set:
    return _require_evaluator().effective_permissions(actor)


def get_actor(request):
    """The acting Membership, set by the device-token authentication class."""
    auth = getattr(request, "auth", None)
    return getattr(auth, "membership", None)


def required_permission(view, request):
    mapping = getattr(view, "required_permissions", None)
    if not mapping:
        return None
    action = getattr(view, "action", None)
    if action and action in mapping:
        return mapping[action]
    method = "GET" if request.method == "HEAD" else request.method
    if method == "OPTIONS":
        return PUBLIC
    return mapping.get(method)


class HasPolicy(BasePermission):
    """Deny by default; allow only if the view's declared permission is held."""

    def has_permission(self, request, view):
        code = required_permission(view, request)
        if code is None:
            return False
        if code == PUBLIC:
            return True
        actor = get_actor(request)
        if actor is None:
            raise NotAuthenticated()
        if getattr(request.auth, "setup_only", False) and not getattr(
            view, "allowed_during_two_step_setup", False
        ):
            # Step 5.5: someone who must use two-step sign-in and has not set it up yet.
            raise PermissionDeniedError(
                "Set up two-step sign-in first.", code="two_step_setup_required"
            )
        if code == AUTHENTICATED:
            return True
        return check(actor, code)

    def has_object_permission(self, request, view, obj):
        code = required_permission(view, request)
        if code in (PUBLIC, AUTHENTICATED):
            return True
        return check(
            get_actor(request),
            code,
            branch_id=getattr(obj, "policy_branch_id", None),
            register_id=getattr(obj, "policy_register_id", None),
        )
