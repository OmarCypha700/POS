"""Existing businesses receive permissions newly added to role templates, once."""

import pytest

from apps.access_control.models import Role, RolePermission
from apps.access_control.services import sync_template_roles
from apps.platform_core.context import platform_scope, tenant_context

pytestmark = pytest.mark.django_db

NEW = "audit.event.view"  # not in the cashier template today


def _cashier_codes(biz):
    with tenant_context(biz.tenant_id):
        role = Role.objects.get(template_code="cashier")
        return set(role.role_permissions.values_list("permission_id", flat=True))


def _add_to_cashier_template(code):
    with platform_scope():
        template = Role.all_tenants.get(tenant__isnull=True, template_code="cashier")
        RolePermission.objects.create(role=template, permission_id=code)


def test_new_template_permission_is_added_to_existing_copies_and_audited(make_business):
    biz = make_business()
    assert NEW not in _cashier_codes(biz)
    _add_to_cashier_template(NEW)
    sync_template_roles()
    assert NEW in _cashier_codes(biz)
    events = biz.client.get("/api/v1/audit-events?action=role.template_updated").json()["results"]
    assert events and NEW in events[0]["after"]["added_permissions"]


def test_permission_removed_by_owner_is_not_added_back(make_business):
    """Built-in roles are read-only since step 5.1, but a business may have removed one
    from its copy before then."""
    biz = make_business()
    _add_to_cashier_template(NEW)
    sync_template_roles()
    with tenant_context(biz.tenant_id):
        RolePermission.objects.filter(role__template_code="cashier", permission_id=NEW).delete()
    sync_template_roles()
    assert NEW not in _cashier_codes(biz)


def test_new_businesses_get_the_current_template(make_business):
    _add_to_cashier_template(NEW)
    biz = make_business()
    assert NEW in _cashier_codes(biz)
