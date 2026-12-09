"""M1 criterion 1: an owner can sign up, set up a business, log in and register a device."""

from datetime import timedelta

import pytest
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import DeviceToken
from apps.platform_core.context import tenant_context
from conftest import PASSWORD, authed_client, device_payload

pytestmark = pytest.mark.django_db


def test_signup_creates_business_branch_register_device_and_owner(make_business):
    biz = make_business(plan=None)
    me = biz.client.get("/api/v1/auth/me").json()
    assert me["tenant_id"] == biz.tenant_id
    assert me["organisation"]["currency"] == "GHS"
    assert me["device"]["register_id"] == biz.register_id
    assert me["device"]["branch_id"] == biz.branch_id
    assert (me["device"]["branch_code"], me["device"]["register_code"]) == ("MAIN", "R1")
    assert "organisations.branch.create" in me["permissions"]

    branches = biz.client.get("/api/v1/branches").json()["results"]
    assert [b["id"] for b in branches] == [biz.branch_id]
    registers = biz.client.get("/api/v1/registers").json()["results"]
    assert [r["id"] for r in registers] == [biz.register_id]
    devices = biz.client.get("/api/v1/devices").json()["results"]
    assert len(devices) == 1

    sub = biz.client.get("/api/v1/subscription").json()
    assert sub["plan_code"] == "free_mobile"


def test_signup_requires_email_or_phone_and_strong_password(api):
    resp = api.post(
        "/api/v1/auth/signup",
        {"business_name": "X", "owner_name": "Y", "password": "short", "device": device_payload()},
        format="json",
    )
    assert resp.status_code == 400
    assert resp["Content-Type"] == "application/problem+json"
    assert resp.json()["code"] == "validation_error"


def test_signup_with_existing_email_is_rejected(make_business, api):
    biz = make_business()
    resp = api.post(
        "/api/v1/auth/signup",
        {
            "business_name": "Other",
            "owner_name": "Z",
            "email": biz.email,
            "password": PASSWORD,
            "device": device_payload(),
        },
        format="json",
    )
    assert resp.status_code == 409
    assert resp.json()["code"] == "account_exists"


def test_login_with_email_and_with_local_phone_number(api):
    resp = api.post(
        "/api/v1/auth/signup",
        {
            "business_name": "Phone Shop",
            "owner_name": "Ama",
            "phone": "024 123 4567",
            "password": PASSWORD,
            "device": device_payload(),
        },
        format="json",
    )
    assert resp.status_code == 201
    device = device_payload()  # same phone both times (free plan allows 2 devices)
    for identifier in ("0241234567", "+233 24 123 4567"):
        login = api.post(
            "/api/v1/auth/login",
            {"identifier": identifier, "password": PASSWORD, "device": device},
            format="json",
        )
        assert login.status_code == 200, login.json()


def test_wrong_password_and_unknown_user_give_same_error(make_business, api):
    biz = make_business()
    for identifier, password in (
        (biz.email, "wrong-password-123"),
        ("nobody@example.test", PASSWORD),
    ):
        resp = api.post(
            "/api/v1/auth/login",
            {"identifier": identifier, "password": password, "device": device_payload()},
            format="json",
        )
        assert resp.status_code == 401
        assert resp.json()["code"] == "invalid_credentials"


def test_same_installation_reuses_device(make_business, api):
    biz = make_business()
    device = device_payload()
    for _ in range(2):
        resp = api.post(
            "/api/v1/auth/login",
            {"identifier": biz.email, "password": PASSWORD, "device": device},
            format="json",
        )
        assert resp.status_code == 200
    assert len(biz.client.get("/api/v1/devices").json()["results"]) == 2  # signup + this one


def test_protected_endpoint_requires_token(api):
    resp = api.get("/api/v1/branches")
    assert resp.status_code == 401
    assert resp.json()["code"] == "not_authenticated"


def test_invalid_token_is_rejected(api):
    resp = authed_client("acp_a_not-a-real-token").get("/api/v1/branches")
    assert resp.status_code == 401


def test_expired_access_token_is_rejected(make_business):
    biz = make_business()
    with tenant_context(biz.tenant_id):
        expired = DeviceToken.objects.filter(kind="access").update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
    assert expired == 1
    assert biz.client.get("/api/v1/branches").status_code == 401


def test_refresh_rotates_tokens_and_old_access_stops_working(make_business, api):
    biz = make_business()
    resp = api.post(
        "/api/v1/auth/refresh", {"refresh_token": biz.tokens["refresh_token"]}, format="json"
    )
    assert resp.status_code == 200
    new = resp.json()
    assert new["refresh_token"] != biz.tokens["refresh_token"]
    assert biz.client.get("/api/v1/branches").status_code == 401
    assert authed_client(new["access_token"]).get("/api/v1/branches").status_code == 200


def test_refresh_token_reuse_revokes_the_session(make_business, api):
    biz = make_business()
    first = api.post(
        "/api/v1/auth/refresh", {"refresh_token": biz.tokens["refresh_token"]}, format="json"
    )
    assert first.status_code == 200
    reuse = api.post(
        "/api/v1/auth/refresh", {"refresh_token": biz.tokens["refresh_token"]}, format="json"
    )
    assert reuse.status_code == 401
    assert reuse.json()["code"] == "token_reused"
    # The legitimately rotated tokens are revoked too.
    assert authed_client(first.json()["access_token"]).get("/api/v1/branches").status_code == 401

    fresh = api.post(
        "/api/v1/auth/login",
        {"identifier": biz.email, "password": PASSWORD, "device": device_payload()},
        format="json",
    ).json()
    events = authed_client(fresh["access_token"]).get("/api/v1/audit-events").json()["results"]
    assert "auth.refresh_reuse_detected" in [e["action"] for e in events]


def test_logout_revokes_access_and_refresh(make_business, api):
    biz = make_business()
    assert biz.client.post("/api/v1/auth/logout").status_code == 204
    assert biz.client.get("/api/v1/branches").status_code == 401
    resp = api.post(
        "/api/v1/auth/refresh", {"refresh_token": biz.tokens["refresh_token"]}, format="json"
    )
    assert resp.status_code == 401


def test_revoked_device_cannot_refresh_or_log_in_again(make_business, api):
    biz = make_business()
    device = device_payload()
    login = api.post(
        "/api/v1/auth/login",
        {"identifier": biz.email, "password": PASSWORD, "device": device},
        format="json",
    ).json()
    resp = biz.client.post(f"/api/v1/devices/{login['device_id']}/revoke")
    assert resp.status_code == 200
    assert resp.json()["status"] == "revoked"
    assert authed_client(login["access_token"]).get("/api/v1/branches").status_code == 401
    refresh = api.post(
        "/api/v1/auth/refresh", {"refresh_token": login["refresh_token"]}, format="json"
    )
    assert refresh.status_code == 401
    again = api.post(
        "/api/v1/auth/login",
        {"identifier": biz.email, "password": PASSWORD, "device": device},
        format="json",
    )
    assert again.status_code == 403
    assert again.json()["code"] == "device_revoked"


@override_settings(SIGNUP_OPEN=False)
def test_dedicated_instance_accepts_only_the_first_business(api):
    payload = {
        "business_name": "Only",
        "owner_name": "O",
        "email": "first@example.test",
        "password": PASSWORD,
        "device": device_payload(),
    }
    assert api.post("/api/v1/auth/signup", payload, format="json").status_code == 201
    second = APIClient().post(
        "/api/v1/auth/signup",
        {**payload, "email": "second@example.test", "device": device_payload()},
        format="json",
    )
    assert second.status_code == 403
    assert second.json()["code"] == "signup_closed"


def test_health_endpoints_are_public(api):
    assert api.get("/healthz").json() == {"status": "ok"}
    assert api.get("/readyz").json() == {"status": "ready"}


def test_responses_carry_a_request_id(api):
    resp = api.get("/healthz", HTTP_X_REQUEST_ID="abc12345-test")
    assert resp["X-Request-ID"] == "abc12345-test"
