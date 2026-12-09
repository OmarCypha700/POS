"""Step 5.2 (doc 19 §5.4): approval rules. One screen over the rules, with how long a request
waits and how long an approval stays usable now stored per business; tills learn every rule
at their next sync, including whether a manager may approve there without internet; every
change is audited with before and after."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.approvals.models import ApprovalRequest
from apps.audit.models import AuditEvent
from apps.platform_core.context import tenant_context

from .sync_helpers import Till
from .test_approvals import ask
from .test_offline_approvals import flags, manager, offline_return, shop  # noqa: F401

pytestmark = pytest.mark.django_db


def policies(client):
    return {p["action"]: p for p in client.get("/api/v1/approvals/policies").json()}


def patch(client, action, **changes):
    return client.patch(f"/api/v1/approvals/policies/{action}", changes, format="json")


def test_each_rule_shows_its_waiting_times_and_who_approves(make_business):
    biz = make_business()
    rules = policies(biz.client)
    refund, stocktake = rules["sales.refund"], rules["inventory.stocktake"]
    assert (refund["pending_minutes"], refund["approved_minutes"]) == (10, 10)
    assert refund["pending_minutes_default"] == 10
    assert stocktake["pending_minutes"] == 7 * 24 * 60
    assert refund["approver_roles"] == [
        "Branch Manager",
        "Business Owner",
        "General Manager",
        "Supervisor",
    ]
    assert stocktake["approver_roles"] == ["Branch Manager", "Business Owner", "General Manager"]
    assert rules["sales.void"]["has_grace"] and not refund["has_grace"]


def test_waiting_times_apply_to_new_requests_and_are_audited(make_business):
    biz = make_business()
    resp = patch(biz.client, "sales.refund", pending_minutes=30, approved_minutes=2)
    assert resp.status_code == 200, resp.json()
    assert (resp.json()["pending_minutes"], resp.json()["approved_minutes"]) == (30, 2)
    cashier = biz.add_staff("cashier", "branch", [biz.branch_id])
    request_id = ask(cashier).json()["request"]["id"]
    with tenant_context(biz.tenant_id):
        waits = ApprovalRequest.objects.get(pk=request_id).expires_at - timezone.now()
    assert timedelta(minutes=29) < waits <= timedelta(minutes=30)
    decided = biz.client.post(
        f"/api/v1/approvals/requests/{request_id}/decide", {"decision": "approved"}, format="json"
    )
    assert decided.status_code == 200, decided.json()
    with tenant_context(biz.tenant_id):
        usable = ApprovalRequest.objects.get(pk=request_id).expires_at - timezone.now()
        event = AuditEvent.objects.filter(action="approval_policy.updated").latest("seq")
    assert timedelta(minutes=1) < usable <= timedelta(minutes=2)
    assert event.before is None or event.before.get("pending_minutes") is None
    assert (event.after["pending_minutes"], event.after["approved_minutes"]) == (30, 2)
    # Back to the default.
    reset = patch(biz.client, "sales.refund", pending_minutes=None)
    assert reset.json()["pending_minutes"] == 10


def test_bad_values_are_refused(make_business):
    biz = make_business()
    assert patch(biz.client, "sales.refund", pending_minutes=0).status_code == 400
    too_long = patch(biz.client, "sales.refund", approved_minutes=31 * 24 * 60)
    assert too_long.json()["code"] == "invalid_value"
    no_grace = patch(biz.client, "sales.refund", grace_minutes=5)
    assert no_grace.json()["code"] == "invalid_value"
    online_only = patch(biz.client, "inventory.stocktake", allow_offline=True)
    assert online_only.json()["code"] == "invalid_value"
    branch_manager = biz.add_staff("branch_manager", "branch", [biz.branch_id])
    assert patch(branch_manager, "sales.refund", pending_minutes=20).status_code == 403


def test_the_till_learns_every_rule_at_its_next_sync(make_business):
    biz = make_business()
    rules = biz.client.get("/api/v1/auth/me").json()["approval_rules"]
    assert set(rules) == {"sales.void", "sales.refund", "sales.discount"}
    assert rules["sales.discount"]["is_active"] and rules["sales.refund"]["allow_offline"]
    patch(biz.client, "sales.discount", is_active=False)
    patch(biz.client, "sales.refund", allow_offline=False, threshold_amount="50.00")
    rules = biz.client.get("/api/v1/auth/me").json()["approval_rules"]
    assert rules["sales.discount"] == {
        "is_active": False,
        "threshold_amount": None,
        "grace_minutes": None,
        "allow_offline": False,
    }
    assert rules["sales.refund"]["allow_offline"] is False
    assert rules["sales.refund"]["threshold_amount"] == "50.00"


def test_turning_offline_approval_off_takes_it_from_the_tills_keys(shop, manager):  # noqa: F811
    me = shop.till.get("/api/v1/auth/me").json()
    assert set(me["offline_approvers"][0]["actions"]) == {
        "sales.refund",
        "sales.void",
        "sales.discount",
    }
    assert patch(shop.client, "sales.refund", allow_offline=False).status_code == 200
    me = shop.till.get("/api/v1/auth/me").json()
    assert set(me["offline_approvers"][0]["actions"]) == {"sales.void", "sales.discount"}
    # A till that had not synced yet: its return is kept, and flagged for a manager.
    result = offline_return(shop, manager, Till(shop.till, shop.register_id))
    assert result["status"] == "accepted_with_conflict", result
    assert "approval_offline_not_allowed" in flags(shop).values(), flags(shop)
