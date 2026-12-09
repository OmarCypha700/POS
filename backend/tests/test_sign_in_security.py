"""Step 5.6 (doc 19 §4, D-P9, D-P10): sign-ins and wrong passwords in the audit log, with the
device and no IP address; 10 wrong passwords in a row pause the account for 15 minutes; an owner
or general manager can lift the pause."""

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.platform_core.context import tenant_context
from conftest import PASSWORD, device_payload

pytestmark = pytest.mark.django_db

WRONG = "not-the-password-1"


def login(identifier, password=PASSWORD, device=None, organisation_id=None):
    body = {"identifier": identifier, "password": password, "device": device or device_payload()}
    if organisation_id:
        body["organisation_id"] = organisation_id
    return APIClient().post("/api/v1/auth/login", body, format="json")


def events(biz, action):
    with tenant_context(biz.tenant_id):
        return list(AuditEvent.objects.filter(action=action).order_by("seq"))


def sentences(client, action):
    results = client.get(f"/api/v1/audit-events?action={action}").json()["results"]
    return [e["sentence"] for e in results]


def test_a_sign_in_is_recorded_with_its_device_and_no_address(make_business):
    biz = make_business()
    device = device_payload("Front counter phone")
    assert login(biz.email, device=device).status_code == 200
    event = biz.client.get("/api/v1/audit-events?action=auth.signed_in").json()["results"][0]
    assert event["sentence"].endswith("signed in.")
    assert event["device_name"] == "Front counter phone"
    recorded = events(biz, "auth.signed_in")[-1]
    stored = str(recorded.after) + str(recorded.before) + recorded.reason
    assert "127.0.0.1" not in stored and "REMOTE_ADDR" not in stored


def test_wrong_passwords_are_recorded_only_for_real_accounts(make_business):
    biz = make_business()
    before = AuditEvent.all_tenants.count() if hasattr(AuditEvent, "all_tenants") else None
    assert login("nobody@example.test", WRONG).json()["code"] == "invalid_credentials"
    if before is not None:
        assert AuditEvent.all_tenants.count() == before
    device = device_payload("Owner phone again")
    # The device is named when the business already knows it.
    known = login(biz.email, device=device)
    assert known.status_code == 200
    assert login(biz.email, WRONG, device=device).json()["code"] == "invalid_credentials"
    assert login(biz.email, WRONG).status_code == 401
    failed = events(biz, "auth.sign_in_failed")
    assert [e.after["in_a_row"] for e in failed] == [1, 2]
    assert failed[0].device_id is not None and failed[1].device_id is None
    assert failed[0].actor_membership_id is None
    written = sentences(biz.client, "auth.sign_in_failed")
    assert written[0].endswith("(2 in a row).") and written[1].endswith("'s account.")


def test_ten_wrong_passwords_in_a_row_pause_the_account(make_business):
    biz = make_business()
    for _ in range(9):
        login(biz.email, WRONG)
    # The right password starts the count again.
    assert login(biz.email).status_code == 200
    for _ in range(9):
        assert login(biz.email, WRONG).json()["code"] == "invalid_credentials"
    tenth = login(biz.email, WRONG)
    assert tenth.status_code == 403
    body = tenth.json()
    assert body["code"] == "account_paused" and "15 more minutes" in body["detail"]
    assert body["paused_until"]
    # While paused even the right password is refused, and nothing more is counted.
    assert login(biz.email).json()["code"] == "account_paused"
    assert len(events(biz, "auth.paused")) == 1
    assert len(events(biz, "auth.sign_in_failed")) == 19
    assert sentences(biz.client, "auth.paused")[0].endswith(
        "account was paused for 15 minutes after 10 wrong passwords in a row."
    )
    # A till that is already signed in keeps working.
    assert biz.client.get("/api/v1/branches").status_code == 200

    # After the 15 minutes the right password works, with a fresh count.
    User.objects.filter(email=biz.email).update(paused_until=timezone.now())
    assert login(biz.email).status_code == 200
    user = User.objects.get(email=biz.email)
    assert user.failed_sign_ins == 0 and user.paused_until is None


def pause(email):
    for _ in range(10):
        login(email, WRONG)
    assert login(email).json()["code"] == "account_paused"


def test_an_owner_or_general_manager_can_lift_the_pause(make_business):
    biz = make_business()
    manager = biz.add_staff("general_manager")
    branch_manager = biz.add_staff("branch_manager", "branch", [biz.branch_id])
    cashier = biz.add_staff("cashier")
    pause(cashier.email)

    listed = {m["id"]: m["paused_until"] for m in manager.get("/api/v1/members").json()}
    assert listed[cashier.membership_id] and listed[manager.membership_id] is None

    def unpause(client, membership_id):
        return client.post(f"/api/v1/members/{membership_id}/unpause")

    assert unpause(branch_manager, cashier.membership_id).status_code == 403
    assert unpause(cashier, cashier.membership_id).status_code == 403
    assert unpause(manager, cashier.membership_id).status_code == 204
    assert login(cashier.email).status_code == 200
    lifted = sentences(biz.client, "auth.pause_lifted")[0]
    assert " let Staff " in lifted
    assert lifted.endswith("sign in again before the pause after wrong passwords ended.")

    # Not an owner's, unless you are one.
    pause(biz.email)
    refused = unpause(manager, biz.membership_id)
    assert refused.status_code == 403 and refused.json()["code"] == "owner_only"


def test_a_shared_account_is_recorded_in_each_business_and_lifted_by_neither(make_business):
    shop, other = make_business(), make_business()
    resp = shop.client.post(
        "/api/v1/members",
        {
            "display_name": "Shared",
            "email": other.email,
            "role": shop.role_id("cashier"),
            "scope_type": "business",
        },
        format="json",
    )
    assert resp.status_code == 201, resp.json()
    for _ in range(10):
        login(other.email, WRONG, organisation_id=other.organisation_id)
    assert len(events(shop, "auth.paused")) == 1
    assert len(events(other, "auth.paused")) == 1
    assert len(events(shop, "auth.sign_in_failed")) == 10
    refused = shop.client.post(f"/api/v1/members/{resp.json()['id']}/unpause")
    assert refused.status_code == 403 and refused.json()["code"] == "shared_account"
