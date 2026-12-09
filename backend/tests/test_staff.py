"""Staff screen (after step 4B.3): owners and managers add staff, give a new password to
someone who forgot theirs, and everyone can change their own password."""

import pytest
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.platform_core.context import tenant_context
from conftest import PASSWORD, authed_client, device_payload

NEW_PASSWORD = "a-brand-new-Passphrase"


def _login(identifier, password, organisation_id=None):
    body = {"identifier": identifier, "password": password, "device": device_payload()}
    if organisation_id:
        body["organisation_id"] = organisation_id
    return APIClient().post("/api/v1/auth/login", body, format="json")


@pytest.mark.django_db
def test_an_owner_adds_a_cashier_for_one_branch_who_can_then_sign_in(make_business):
    biz = make_business()
    resp = biz.client.post(
        "/api/v1/members",
        {
            "display_name": "Ama Mensah",
            "phone": "0241234567",
            "password": PASSWORD,
            "role": biz.role_id("cashier"),
            "scope_type": "branch",
            "scope_ids": [biz.branch_id],
        },
        format="json",
    )
    assert resp.status_code == 201, resp.json()
    member = resp.json()
    assert member["user"]["display_name"] == "Ama Mensah"
    assert (
        member["assignments"][0]["role_name"] and member["assignments"][0]["scope_type"] == "branch"
    )
    assert _login("0241234567", PASSWORD).status_code == 200


@pytest.mark.django_db
def test_weak_passwords_are_refused(make_business):
    biz = make_business()
    resp = biz.client.post(
        "/api/v1/members",
        {
            "display_name": "Kofi",
            "email": "kofi@example.test",
            "password": "1234567890",  # long enough, but only digits
            "role": biz.role_id("cashier"),
            "scope_type": "business",
        },
        format="json",
    )
    assert resp.status_code == 400
    assert "password" in resp.json()["errors"]
    cashier = biz.add_staff("cashier")
    reset = biz.client.post(
        f"/api/v1/members/{cashier.membership_id}/password",
        {"password": "password123"},
        format="json",
    )
    assert reset.status_code == 400


@pytest.mark.django_db
def test_a_manager_gives_a_forgetful_cashier_a_new_password(make_business):
    biz = make_business()
    manager = biz.add_staff("general_manager")
    cashier = biz.add_staff("cashier")
    assert cashier.get("/api/v1/auth/me").status_code == 200

    resp = manager.post(
        f"/api/v1/members/{cashier.membership_id}/password",
        {"password": NEW_PASSWORD},
        format="json",
    )
    assert resp.status_code == 204, resp.content
    # Signed out on every device; the old password no longer works, the new one does.
    assert cashier.get("/api/v1/auth/me").status_code == 401
    assert _login(cashier.email, PASSWORD).status_code == 401
    assert _login(cashier.email, NEW_PASSWORD).status_code == 200
    with tenant_context(biz.tenant_id):
        event = AuditEvent.objects.get(action="user.password_changed")
    assert NEW_PASSWORD not in str(event.after) and event.after["by_self"] is False


@pytest.mark.django_db
def test_who_may_give_a_new_password(make_business):
    biz = make_business()
    manager = biz.add_staff("general_manager")
    cashier = biz.add_staff("cashier")
    body = {"password": NEW_PASSWORD}

    # Not to yourself (use "change my password"), not to an owner unless you are one,
    # and never by a cashier.
    own = manager.post(f"/api/v1/members/{manager.membership_id}/password", body, format="json")
    assert own.json()["code"] == "self_change"
    owner = manager.post(f"/api/v1/members/{biz.membership_id}/password", body, format="json")
    assert owner.json()["code"] == "owner_only"
    by_cashier = cashier.post(
        f"/api/v1/members/{manager.membership_id}/password", body, format="json"
    )
    assert by_cashier.status_code == 403


@pytest.mark.django_db
def test_an_account_used_by_another_business_keeps_its_password(make_business):
    shop, other = make_business(), make_business()
    # The other business's owner also works at this shop, with the same account.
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
    refused = shop.client.post(
        f"/api/v1/members/{resp.json()['id']}/password",
        {"password": NEW_PASSWORD},
        format="json",
    )
    assert refused.status_code == 403 and refused.json()["code"] == "shared_account"
    assert _login(other.email, PASSWORD, other.organisation_id).status_code == 200


@pytest.mark.django_db
def test_changing_my_own_password_keeps_this_session_and_ends_the_others(make_business):
    biz = make_business()
    cashier = biz.add_staff("cashier")
    other_device = authed_client(_login(cashier.email, PASSWORD).json()["access_token"])

    wrong = cashier.post(
        "/api/v1/auth/me/password",
        {"current_password": "not-my-password", "new_password": NEW_PASSWORD},
        format="json",
    )
    assert wrong.status_code == 400 and wrong.json()["code"] == "wrong_password"
    weak = cashier.post(
        "/api/v1/auth/me/password",
        {"current_password": PASSWORD, "new_password": "short"},
        format="json",
    )
    assert weak.status_code == 400

    ok = cashier.post(
        "/api/v1/auth/me/password",
        {"current_password": PASSWORD, "new_password": NEW_PASSWORD},
        format="json",
    )
    assert ok.status_code == 204, ok.content
    assert cashier.get("/api/v1/auth/me").status_code == 200
    assert other_device.get("/api/v1/auth/me").status_code == 401
    assert _login(cashier.email, NEW_PASSWORD).status_code == 200


@pytest.mark.django_db
def test_turning_off_access_signs_the_person_out(make_business):
    biz = make_business()
    cashier = biz.add_staff("cashier")
    off = biz.client.patch(
        f"/api/v1/members/{cashier.membership_id}", {"status": "suspended"}, format="json"
    )
    assert off.status_code == 200 and off.json()["status"] == "suspended"
    assert cashier.get("/api/v1/auth/me").status_code == 401
    on = biz.client.patch(
        f"/api/v1/members/{cashier.membership_id}", {"status": "active"}, format="json"
    )
    assert on.json()["status"] == "active"
    assert _login(cashier.email, PASSWORD).status_code == 200
