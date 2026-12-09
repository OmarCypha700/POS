"""Discounts (step 4.3, doc 16 §3, §4.3, D5; exit criterion 7).

The maths is in the golden vectors (test_sale_vectors.py). Here: what the server records,
each role's limit, and approval above it."""

from decimal import Decimal

import pytest

from apps.access_control.models import RolePermission
from apps.access_control.services import sync_template_roles
from apps.approvals.models import ApprovalRequest
from apps.audit.models import AuditEvent
from apps.platform_core.context import tenant_context
from apps.sales.models import Sale
from apps.sync.models import ConflictRecord

from .sync_helpers import Till, product

pytestmark = pytest.mark.django_db


@pytest.fixture
def shop(make_business):
    biz = make_business()
    biz.cashier = biz.add_staff("cashier", "branch", [biz.branch_id], name="Yaw Cashier")
    biz.supervisor = biz.add_staff("supervisor", "branch", [biz.branch_id], name="Ama Supervisor")
    biz.manager = biz.add_staff("branch_manager", "branch", [biz.branch_id], name="Kofi Manager")
    biz.milo = product(biz.client, "Milo", "35.00", stock=50, branch=biz.branch_id)
    biz.sugar = product(biz.client, "Sugar", "12.00", stock=50, branch=biz.branch_id)
    return biz


def percent(value):
    return {"discount": {"type": "percent", "value": value}}


def ask_discount(client, discount_percent="15.00", amount="5.25"):
    return client.post(
        "/api/v1/approvals/requests",
        {
            "action": "sales.discount",
            "summary": f"Discount {discount_percent}% on Milo",
            "amount": amount,
            "after": {"discount_percent": discount_percent},
            "reason": "Regular customer",
        },
        format="json",
    )


def test_each_role_has_its_limit_and_the_till_is_told_it(shop):
    limits = {
        client.get("/api/v1/auth/me").json()["limits"]["discount_percent"]
        for client in (shop.cashier,)
    }
    assert limits == {"5"}
    assert shop.supervisor.get("/api/v1/auth/me").json()["limits"]["discount_percent"] == "10"
    assert shop.manager.get("/api/v1/auth/me").json()["limits"]["discount_percent"] == "20"
    assert shop.client.get("/api/v1/auth/me").json()["limits"]["discount_percent"] is None  # owner

    rows = shop.client.get("/api/v1/approvals/discount-limits").json()
    by_role = {r["role_name"]: r["max_percent"] for r in rows}
    assert by_role["Cashier"] == "5.00"
    assert by_role["General Manager"] is None  # no limit
    assert "Business Owner" not in by_role


def test_a_discount_within_the_limit_is_recorded_line_by_line(shop):
    till = Till(shop.cashier, shop.register_id)
    result = till.push_one(
        till.sale(
            [(shop.milo, 2, percent("4")), (shop.sugar, 1)],
            sale_discount={"type": "amount", "value": "0.50"},
        )
    )
    assert result["status"] == "accepted", result
    with tenant_context(shop.tenant_id):
        sale = Sale.objects.get()
        lines = list(sale.lines.order_by("line_no"))
        # Milo 70.00 - 2.80 = 67.20; sugar 12.00; 0.50 off the sale split 67.20 : 12.00.
        # Milo's whole discount is (2.80 + 0.42) / 70 = 4.6%, within the cashier's 5%.
        assert (sale.subtotal, sale.discount_total, sale.total) == (
            Decimal("82.00"),
            Decimal("3.30"),
            Decimal("78.70"),
        )
        assert sale.sale_discount == {"type": "amount", "value": "0.50", "amount": "0.50"}
        assert lines[0].discount == {"type": "percent", "value": "4", "amount": "2.80"}
        assert [line.sale_discount_share for line in lines] == [Decimal("0.42"), Decimal("0.08")]
        assert [line.net_total for line in lines] == [Decimal("66.78"), Decimal("11.92")]
        assert not ConflictRecord.objects.exists()


def test_above_the_limit_without_approval_is_kept_and_flagged(shop):
    till = Till(shop.cashier, shop.register_id)
    result = till.push_one(till.sale([(shop.milo, 1, percent("15"))]))
    assert result["status"] == "accepted_with_conflict", result
    with tenant_context(shop.tenant_id):
        assert Sale.objects.get().total == Decimal("29.75")  # never refused
        conflict = ConflictRecord.objects.get(type="discount_over_limit")
        assert conflict.severity == "high"
        assert conflict.details["discount_percent"] == "15.00"
        assert conflict.details["limit_percent"] == "5"
        assert conflict.details["reason"] == "no_approval"


def test_above_the_limit_with_an_approval_is_accepted_once(shop):
    asked = ask_discount(shop.cashier)
    assert asked.status_code == 201, asked.json()
    assert asked.json()["required"] is True
    request_id = asked.json()["request"]["id"]

    # A supervisor (10%) may not approve 15%; the branch manager (20%) may.
    names = [
        a["name"]
        for a in shop.cashier.get(f"/api/v1/approvals/requests/{request_id}/approvers").json()
    ]
    assert "Ama Supervisor" not in names and "Kofi Manager" in names
    refused = shop.supervisor.post(
        f"/api/v1/approvals/requests/{request_id}/decide", {"decision": "approved"}, format="json"
    )
    assert refused.status_code == 403
    approved = shop.manager.post(
        f"/api/v1/approvals/requests/{request_id}/decide", {"decision": "approved"}, format="json"
    )
    assert approved.status_code == 200, approved.json()

    till = Till(shop.cashier, shop.register_id)
    ref = [{"request_id": request_id, "action": "sales.discount"}]
    first = till.push_one(till.sale([(shop.milo, 1, percent("15"))], approvals=ref))
    assert first["status"] == "accepted", first
    again = till.push_one(till.sale([(shop.milo, 1, percent("15"))], approvals=ref))
    assert again["status"] == "accepted_with_conflict"
    with tenant_context(shop.tenant_id):
        request = ApprovalRequest.objects.get(pk=request_id)
        assert request.status == "used"
        assert request.target_id == first["sale_id"]
        assert Sale.objects.get(pk=first["sale_id"]).approval_ids == [request_id]
        conflict = ConflictRecord.objects.get(type="discount_over_limit")
        assert conflict.details["reason"] == "approval_used"


def test_an_approval_for_less_does_not_cover_a_bigger_discount(shop):
    request_id = ask_discount(shop.cashier, "10.00", "3.50").json()["request"]["id"]
    shop.manager.post(
        f"/api/v1/approvals/requests/{request_id}/decide", {"decision": "approved"}, format="json"
    )
    till = Till(shop.cashier, shop.register_id)
    ref = [{"request_id": request_id, "action": "sales.discount"}]
    result = till.push_one(till.sale([(shop.milo, 1, percent("15"))], approvals=ref))
    with tenant_context(shop.tenant_id):
        conflict = ConflictRecord.objects.get(type="discount_over_limit")
        assert conflict.details["reason"] == "approval_mismatch"
        assert ApprovalRequest.objects.get(pk=request_id).status == "approved"  # still unused
    assert result["status"] == "accepted_with_conflict"


def test_no_approval_is_asked_within_ones_limit_or_with_the_rule_off(shop):
    within = ask_discount(shop.cashier, "5.00", "1.75")
    assert within.status_code == 200 and within.json()["required"] is False
    off = shop.client.patch(
        "/api/v1/approvals/policies/sales.discount", {"is_active": False}, format="json"
    )
    assert off.status_code == 200, off.json()
    assert ask_discount(shop.cashier).json()["required"] is False
    till = Till(shop.cashier, shop.register_id)
    assert till.push_one(till.sale([(shop.milo, 1, percent("50"))]))["status"] == "accepted"


def test_a_discount_bigger_than_the_line_is_refused_as_a_broken_event(shop):
    till = Till(shop.cashier, shop.register_id)
    event = till.sale([(shop.milo, 1, percent("1"))])
    event["payload"]["sale"]["lines"][0]["discount"] = {"type": "amount", "value": "40.00"}
    result = till.push_one(event)
    assert (result["status"], result["error_code"]) == ("rejected", "discount_too_large")


def test_the_general_manager_changes_a_roles_limit_within_their_own(shop):
    rows = shop.client.get("/api/v1/approvals/discount-limits").json()
    cashier_role = next(r["role_id"] for r in rows if r["role_name"] == "Cashier")
    url = f"/api/v1/approvals/discount-limits/{cashier_role}"
    changed = shop.client.patch(url, {"max_percent": "7.5"}, format="json")
    assert changed.status_code == 200, changed.json()
    assert shop.cashier.get("/api/v1/auth/me").json()["limits"]["discount_percent"] == "7.50"
    assert shop.manager.patch(url, {"max_percent": "50"}, format="json").status_code == 403
    assert shop.client.patch(url, {"max_percent": "101"}, format="json").status_code == 400
    with tenant_context(shop.tenant_id):
        event = AuditEvent.objects.get(action="role.limit_changed")
        assert event.before["conditions"] == {"max_percent": "5"}
        assert event.after["conditions"] == {"max_percent": "7.50"}


def test_existing_businesses_get_the_permission_with_the_templates_limit(shop):
    """A business created before step 4.3 gains sales.discount.give through the template
    sync, with the template's limit, not "no limit"."""
    with tenant_context(shop.tenant_id):
        rp = RolePermission.objects.get(
            role__template_code="cashier",
            role__tenant_id=shop.tenant_id,
            permission_id="sales.discount.give",
        )
        role = rp.role
        rp.delete()
        role.template_permissions_offered = [
            c for c in role.template_permissions_offered if c != "sales.discount.give"
        ]
        role.save()
    sync_template_roles()
    with tenant_context(shop.tenant_id):
        rp = RolePermission.objects.get(
            role__template_code="cashier",
            role__tenant_id=shop.tenant_id,
            permission_id="sales.discount.give",
        )
        assert rp.conditions == {"max_percent": "5"}
