"""Approval engine and manager PIN (step 4.2, doc 16 §3, D4, D13; exit criterion 2).

Refunds and voids arrive in step 4.4; here the engine is driven through its API and through
``services.use``, the call those actions will make."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts import selectors as accounts
from apps.approvals import services
from apps.approvals.models import ApprovalDecision, ApprovalRequest, ManagerPin
from apps.audit.models import AuditEvent
from apps.platform_core.context import tenant_context
from apps.platform_core.errors import DomainError
from conftest import PASSWORD

pytestmark = pytest.mark.django_db

PIN = "4829"


def ask(client, amount="30.00", action="sales.refund", **extra):
    return client.post(
        "/api/v1/approvals/requests",
        {
            "action": action,
            "summary": f"Refund GHS {amount} on receipt MAIN-R1-0001",
            "amount": amount,
            "target_type": "sale",
            "target_id": "sale-1",
            "before": {"refunded": "0.00"},
            "after": {"refunded": amount},
            "reason": "Wrong size",
            **extra,
        },
        format="json",
    )


def set_pin(client, pin=PIN, password=PASSWORD):
    return client.put("/api/v1/approvals/my-pin", {"pin": pin, "password": password}, format="json")


def pin_approve(client, request_id, approver_id, pin=PIN):
    return client.post(
        f"/api/v1/approvals/requests/{request_id}/approve-with-pin",
        {"approver_id": approver_id, "pin": pin, "reason": "Checked the item"},
        format="json",
    )


@pytest.fixture
def shop(make_business):
    biz = make_business()
    biz.cashier = biz.add_staff("cashier", "branch", [biz.branch_id], name="Yaw Cashier")
    biz.supervisor = biz.add_staff("supervisor", "branch", [biz.branch_id], name="Ama Supervisor")
    return biz


def test_policies_default_to_every_refund_and_void_needing_approval(shop):
    policies = {p["action"]: p for p in shop.client.get("/api/v1/approvals/policies").json()}
    assert policies["sales.refund"]["threshold_amount"] == "0.0000"
    assert policies["sales.void"]["grace_minutes"] == 5
    assert policies["sales.refund"]["approver_permission"] == "approvals.request.approve"


def test_a_cashier_must_ask_but_a_supervisor_or_owner_need_not(shop):
    asked = ask(shop.cashier)
    assert asked.status_code == 201, asked.json()
    assert asked.json()["required"] is True
    assert asked.json()["request"]["status"] == "pending"
    for client in (shop.supervisor, shop.client):
        resp = ask(client)
        assert resp.status_code == 200
        assert resp.json() == {"required": False, "request": None}


def test_remote_approval_records_who_how_why_and_the_before_and_after_values(shop):
    request_id = ask(shop.cashier).json()["request"]["id"]
    pending = shop.supervisor.get("/api/v1/approvals/requests?status=pending").json()["results"]
    assert [r["id"] for r in pending] == [request_id]

    resp = shop.supervisor.post(
        f"/api/v1/approvals/requests/{request_id}/decide",
        {"decision": "approved", "reason": "Receipt checked"},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    body = resp.json()
    assert body["status"] == "approved"
    [decision] = body["decisions"]
    assert decision["channel"] == "remote"
    assert decision["approver_name"] == "Ama Supervisor"
    with tenant_context(shop.tenant_id):
        event = AuditEvent.objects.get(action="approval.approved")
        assert str(event.actor_membership_id) == shop.supervisor.membership_id
        assert str(event.approval_request_id) == request_id
        assert event.before["requested"] == {"refunded": "0.00"}
        assert event.after["requested"] == {"refunded": "30.00"}
        assert event.after["requested_by"] == shop.cashier.membership_id
        assert event.after["channel"] == "remote"
        assert event.reason == "Receipt checked"
    # The cashier's till sees the decision when it checks.
    assert (
        shop.cashier.get(f"/api/v1/approvals/requests/{request_id}").json()["status"] == "approved"
    )


def test_a_declined_request_cannot_be_used(shop):
    request_id = ask(shop.cashier).json()["request"]["id"]
    shop.supervisor.post(
        f"/api/v1/approvals/requests/{request_id}/decide", {"decision": "declined"}, format="json"
    )
    with tenant_context(shop.tenant_id), pytest.raises(DomainError) as err:
        services.use(
            request_id,
            action="sales.refund",
            amount="30.00",
            target_type="sale",
            target_id="sale-1",
        )
    assert err.value.code == "approval_not_approved"


def test_a_cashier_cannot_approve(shop):
    other = shop.add_staff("cashier", "branch", [shop.branch_id])
    request_id = ask(shop.cashier).json()["request"]["id"]
    resp = other.post(
        f"/api/v1/approvals/requests/{request_id}/decide", {"decision": "approved"}, format="json"
    )
    assert resp.status_code == 403


def test_setting_a_pin_needs_the_password_and_a_pin_that_is_hard_to_guess(shop):
    assert shop.supervisor.get("/api/v1/approvals/my-pin").json() == {
        "has_pin": False,
        "locked_until": None,
        "can_approve": True,
    }
    assert set_pin(shop.supervisor, password="not-it").json()["code"] == "wrong_password"
    assert set_pin(shop.supervisor, pin="12a4").json()["code"] == "invalid_pin"
    assert set_pin(shop.supervisor, pin="1234").json()["code"] == "weak_pin"
    assert set_pin(shop.supervisor, pin="7777").json()["code"] == "weak_pin"
    assert set_pin(shop.cashier).status_code == 403  # cashiers don't approve
    resp = set_pin(shop.supervisor)
    assert resp.status_code == 200, resp.json()
    assert resp.json()["has_pin"] is True
    with tenant_context(shop.tenant_id):
        record = ManagerPin.objects.get()
        assert PIN not in record.pin_hash
        assert AuditEvent.objects.filter(action="manager_pin.set").count() == 1


def test_a_manager_approves_with_their_pin_on_the_cashiers_till(shop):
    set_pin(shop.supervisor)
    request_id = ask(shop.cashier).json()["request"]["id"]
    approvers = shop.cashier.get(f"/api/v1/approvals/requests/{request_id}/approvers").json()
    names = {a["name"]: a for a in approvers}
    assert names["Ama Supervisor"]["has_pin"] is True
    assert names[next(n for n in names if n.startswith("Owner"))]["has_pin"] is False
    assert "Yaw Cashier" not in names  # never yourself, never a cashier

    resp = pin_approve(shop.cashier, request_id, shop.supervisor.membership_id)
    assert resp.status_code == 200, resp.json()
    assert resp.json()["status"] == "approved"
    assert resp.json()["decisions"][0]["channel"] == "same_till_pin"

    with tenant_context(shop.tenant_id):
        used = services.use(
            request_id,
            action="sales.refund",
            amount="30.00",
            target_type="sale",
            target_id="sale-1",
        )
        assert used.status == ApprovalRequest.Status.USED


def test_wrong_pins_are_counted_and_lock_the_pin_for_15_minutes(shop):
    set_pin(shop.supervisor)
    request_id = ask(shop.cashier).json()["request"]["id"]
    for left in (4, 3, 2, 1):
        resp = pin_approve(shop.cashier, request_id, shop.supervisor.membership_id, pin="0000")
        assert resp.status_code == 400
        assert resp.json()["code"] == "wrong_pin"
        assert resp.json()["attempts_left"] == left
    resp = pin_approve(shop.cashier, request_id, shop.supervisor.membership_id, pin="0000")
    assert resp.status_code == 423
    assert resp.json()["code"] == "pin_locked"
    # Even the right PIN is refused while locked; the manager can still approve remotely.
    resp = pin_approve(shop.cashier, request_id, shop.supervisor.membership_id)
    assert resp.json()["code"] == "pin_locked"
    assert shop.supervisor.get("/api/v1/approvals/my-pin").json()["locked_until"] is not None
    with tenant_context(shop.tenant_id):
        assert AuditEvent.objects.filter(action="manager_pin.locked").count() == 1
        assert not ApprovalDecision.objects.exists()
        record = ManagerPin.objects.get()
        record.locked_until = timezone.now() - timedelta(seconds=1)  # 15 minutes later
        record.save()
    resp = pin_approve(shop.cashier, request_id, shop.supervisor.membership_id)
    assert resp.status_code == 200, resp.json()


def test_a_pin_approves_only_on_the_till_that_asked(shop):
    set_pin(shop.supervisor)
    request_id = ask(shop.cashier).json()["request"]["id"]
    resp = pin_approve(shop.supervisor, request_id, shop.supervisor.membership_id)
    assert resp.json()["code"] == "wrong_device"


def test_an_approver_at_another_branch_cannot_approve(shop):
    other_branch = shop.client.post(
        "/api/v1/branches", {"code": "KSI", "name": "Kumasi"}, format="json"
    ).json()["id"]
    far = shop.add_staff("supervisor", "branch", [other_branch], name="Kofi Kumasi")
    set_pin(far)
    request_id = ask(shop.cashier, branch_id=shop.branch_id).json()["request"]["id"]
    names = [
        a["name"]
        for a in shop.cashier.get(f"/api/v1/approvals/requests/{request_id}/approvers").json()
    ]
    assert "Kofi Kumasi" not in names
    assert (
        pin_approve(shop.cashier, request_id, far.membership_id).json()["code"]
        == "approver_not_allowed"
    )
    resp = far.post(
        f"/api/v1/approvals/requests/{request_id}/decide", {"decision": "approved"}, format="json"
    )
    assert resp.json()["code"] == "approver_not_allowed"
    assert far.get("/api/v1/approvals/requests?status=pending").json()["results"] == []


def test_an_approval_is_used_once_for_exactly_what_was_approved(shop):
    """Exit criterion 2: blocked until approved, then once only."""
    request_id = ask(shop.cashier, amount="30.00").json()["request"]["id"]
    with tenant_context(shop.tenant_id):
        with pytest.raises(DomainError) as err:
            services.use(
                request_id,
                action="sales.refund",
                amount="30.00",
                target_type="sale",
                target_id="sale-1",
            )
        assert err.value.code == "approval_not_approved"  # still pending: blocked
    shop.supervisor.post(
        f"/api/v1/approvals/requests/{request_id}/decide", {"decision": "approved"}, format="json"
    )
    with tenant_context(shop.tenant_id):
        for kwargs in (
            {
                "action": "sales.void",
                "amount": "30.00",
                "target_type": "sale",
                "target_id": "sale-1",
            },
            {
                "action": "sales.refund",
                "amount": "30.01",
                "target_type": "sale",
                "target_id": "sale-1",
            },
            {
                "action": "sales.refund",
                "amount": "30.00",
                "target_type": "sale",
                "target_id": "sale-2",
            },
        ):
            with pytest.raises(DomainError) as err:
                services.use(request_id, **kwargs)
            assert err.value.code == "approval_mismatch"
        services.use(
            request_id,
            action="sales.refund",
            amount="20.00",
            target_type="sale",
            target_id="sale-1",
        )
        with pytest.raises(DomainError) as err:
            services.use(
                request_id,
                action="sales.refund",
                amount="20.00",
                target_type="sale",
                target_id="sale-1",
            )
        assert err.value.code == "approval_used"
        assert AuditEvent.objects.filter(action="approval.used").count() == 1


def test_requests_and_approvals_expire(shop):
    pending_id = ask(shop.cashier).json()["request"]["id"]
    approved_id = ask(shop.cashier).json()["request"]["id"]
    shop.supervisor.post(
        f"/api/v1/approvals/requests/{approved_id}/decide", {"decision": "approved"}, format="json"
    )
    with tenant_context(shop.tenant_id):
        ApprovalRequest.objects.filter(pk__in=[pending_id, approved_id]).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        with pytest.raises(DomainError) as err:
            services.use(
                approved_id,
                action="sales.refund",
                amount="30.00",
                target_type="sale",
                target_id="sale-1",
            )
        assert err.value.code == "approval_expired"
    assert shop.supervisor.get("/api/v1/approvals/requests?status=pending").json()["results"] == []
    resp = shop.supervisor.post(
        f"/api/v1/approvals/requests/{pending_id}/decide", {"decision": "approved"}, format="json"
    )
    assert resp.json()["code"] == "approval_expired"
    assert (
        shop.cashier.get(f"/api/v1/approvals/requests/{pending_id}").json()["status"] == "expired"
    )


def test_the_asker_can_cancel_and_nobody_else_can_see_their_requests(shop):
    request_id = ask(shop.cashier).json()["request"]["id"]
    other = shop.add_staff("cashier", "branch", [shop.branch_id])
    assert other.get(f"/api/v1/approvals/requests/{request_id}").status_code == 404
    assert other.post(f"/api/v1/approvals/requests/{request_id}/cancel").status_code == 403
    resp = shop.cashier.post(f"/api/v1/approvals/requests/{request_id}/cancel")
    assert resp.json()["status"] == "cancelled"


def test_threshold_and_void_grace_come_from_the_business_settings(shop):
    assert (
        shop.supervisor.patch(
            "/api/v1/approvals/policies/sales.refund", {"threshold_amount": "50.00"}, format="json"
        ).status_code
        == 403
    )
    resp = shop.client.patch(
        "/api/v1/approvals/policies/sales.refund", {"threshold_amount": "50.00"}, format="json"
    )
    assert resp.status_code == 200, resp.json()
    assert ask(shop.cashier, amount="50.00").json()["required"] is False
    assert ask(shop.cashier, amount="50.01").json()["required"] is True
    with tenant_context(shop.tenant_id):
        event = AuditEvent.objects.get(action="approval_policy.updated")
        assert event.after["threshold_amount"] == "50.0000"

        cashier = accounts.get_membership(shop.cashier.membership_id)
        # D4: a cashier voids their own sale within 5 minutes without asking.
        assert services.needs_approval(cashier, "sales.void", own_minutes_ago=3) is None
        assert services.needs_approval(cashier, "sales.void", own_minutes_ago=6) is not None
        assert services.needs_approval(cashier, "sales.void") is not None  # someone else's sale
        assert services.policy_for("sales.refund").threshold_amount == Decimal("50.0000")

    shop.client.patch(
        "/api/v1/approvals/policies/sales.refund", {"is_active": False}, format="json"
    )
    assert ask(shop.cashier, amount="900.00").json()["required"] is False


def test_unknown_action_and_bad_values_are_refused(shop):
    assert ask(shop.cashier, action="sales.teleport").status_code == 400
    resp = shop.client.patch(
        "/api/v1/approvals/policies/sales.void", {"grace_minutes": 500}, format="json"
    )
    assert resp.json()["code"] == "invalid_value"
    assert (
        shop.client.patch(
            "/api/v1/approvals/policies/sales.teleport", {"is_active": False}, format="json"
        ).json()["code"]
        == "unknown_action"
    )
