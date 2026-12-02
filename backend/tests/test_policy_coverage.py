"""M1 criterion 3 (part): every API view declares a permission for every action it serves,
and is guarded by HasPolicy. A new endpoint without a declaration fails here."""

from apps.platform_core.policy import AUTHENTICATED, PUBLIC, HasPolicy

from .routes import iter_routes

# Endpoints deliberately reachable without signing in.
PUBLIC_ALLOWLIST = {"healthz", "readyz", "auth-signup", "auth-login", "auth-refresh"}


def test_every_view_declares_permissions_for_every_action():
    missing = []
    for route in iter_routes():
        declared = getattr(route.view_class, "required_permissions", None) or {}
        assert HasPolicy in route.view_class.permission_classes, (
            f"{route.path}: HasPolicy must guard every view"
        )
        for method, action in route.methods.items():
            if action not in declared and method.upper() not in declared:
                missing.append(f"{method.upper()} {route.path} ({action})")
    assert not missing, "Views without a permission declaration: " + ", ".join(missing)


def test_only_allowlisted_views_are_public():
    public = set()
    for route in iter_routes():
        declared = getattr(route.view_class, "required_permissions", None) or {}
        for method, action in route.methods.items():
            if declared.get(action, declared.get(method.upper())) == PUBLIC:
                public.add(route.name)
    assert public == PUBLIC_ALLOWLIST


def test_declared_permission_codes_exist(db):
    from apps.access_control.models import Permission

    known = set(Permission.objects.values_list("code", flat=True))
    for route in iter_routes():
        for code in (getattr(route.view_class, "required_permissions", None) or {}).values():
            assert code in known | {PUBLIC, AUTHENTICATED}, f"{route.path}: unknown {code}"
