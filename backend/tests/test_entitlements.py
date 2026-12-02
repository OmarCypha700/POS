"""M1 criterion 5: plan limits come from data, not code."""

import pytest

from apps.platform_core.context import tenant_context
from apps.subscriptions.models import Entitlement, TenantSubscription

pytestmark = pytest.mark.django_db


def _add_branch(biz, code):
    return biz.client.post("/api/v1/branches", {"code": code, "name": code}, format="json")


def test_free_plan_branch_limit_is_enforced(make_business):
    biz = make_business(plan=None)  # free_mobile: 1 branch (seed placeholder)
    resp = _add_branch(biz, "B2")
    assert resp.status_code == 403
    body = resp.json()
    assert body["code"] == "entitlement_exceeded"
    assert body["entitlement"] == "limits.branches"


def test_changing_plan_data_changes_the_limit(make_business):
    biz = make_business(plan=None)
    assert _add_branch(biz, "B2").status_code == 403
    Entitlement.objects.filter(plan__code="free_mobile", key="limits.branches").update(value=3)
    assert _add_branch(biz, "B2").status_code == 201
    assert _add_branch(biz, "B3").status_code == 201
    assert _add_branch(biz, "B4").status_code == 403


def test_per_tenant_override_applies_only_to_that_tenant(make_business):
    a, b = make_business(plan=None), make_business(plan=None)
    with tenant_context(a.tenant_id):
        sub = TenantSubscription.objects.get()
        sub.overrides = {"limits.branches": 2}
        sub.save()
    assert _add_branch(a, "B2").status_code == 201
    assert _add_branch(b, "B2").status_code == 403


def test_unlimited_plan(make_business):
    biz = make_business(plan="enterprise")
    for i in range(6):
        assert _add_branch(biz, f"E{i}").status_code == 201


def test_staff_and_device_limits(make_business):
    biz = make_business(plan=None)  # free: 2 staff, 2 devices
    biz.add_staff("cashier", "business")  # 2nd member, 2nd device
    resp = biz.client.post(
        "/api/v1/members",
        {
            "display_name": "Third",
            "email": "third@example.test",
            "password": "correct-horse-battery",
            "role": biz.role_id("cashier"),
            "scope_type": "business",
        },
        format="json",
    )
    assert resp.status_code == 403
    assert resp.json()["entitlement"] == "limits.staff"


def test_subscription_endpoint_reports_effective_entitlements(make_business):
    biz = make_business(plan=None)
    data = biz.client.get("/api/v1/subscription").json()
    assert data["plan_code"] == "free_mobile"
    assert data["entitlements"]["limits.branches"] == 1
