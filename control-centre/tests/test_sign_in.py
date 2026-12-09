"""Staff sign-in: password and authenticator code together, always (D8-7, ADR-058)."""

import pytest
from django.test import Client

from cc.core import totp
from cc.staff import services
from cc.staff.models import StaffCode
from cc.stafflog.models import StaffEvent

GENERIC = "That name, password and code don&#x27;t match."


def post(client, staff, **overrides):
    data = {"username": staff.username, "password": staff.password, "code": staff.code()}
    data.update(overrides)
    return client.post("/sign-in/", data)


def test_password_and_code_reach_the_admin(make_staff):
    staff = make_staff()
    client = Client()
    resp = post(client, staff)
    assert resp.status_code == 302 and resp["Location"] == "/"
    assert client.get("/admin/").status_code == 200
    assert StaffEvent.objects.filter(actor=staff.username, action="staff.signed_in").exists()


@pytest.mark.parametrize("wrong", ["password", "code", "username"])
def test_any_wrong_part_gets_the_same_answer(make_staff, wrong):
    staff = make_staff()
    bad = {"password": "not the password", "code": "000000", "username": "nobody"}[wrong]
    resp = post(Client(), staff, **{wrong: bad})
    assert resp.status_code == 200 and GENERIC in resp.content.decode()
    assert StaffEvent.objects.filter(action="staff.sign_in_failed").count() == 1


def test_a_password_alone_never_signs_in(make_staff):
    staff = make_staff()
    client = Client()
    resp = client.post("/sign-in/", {"username": staff.username, "password": staff.password})
    assert resp.status_code == 200 and "Fill in all three." in resp.content.decode()
    assert client.get("/admin/").status_code == 302


def test_a_code_can_be_used_only_once(make_staff, clock):
    staff = make_staff()
    code = staff.code()
    assert post(Client(), staff, code=code).status_code == 302
    resp = post(Client(), staff, code=code)  # same 30 seconds, same code
    assert GENERIC in resp.content.decode()


def test_an_account_whose_code_was_never_confirmed_cannot_sign_in(make_staff):
    staff = make_staff(confirm=False)
    assert GENERIC in post(Client(), staff).content.decode()


def test_five_failures_lock_the_account_for_fifteen_minutes(make_staff):
    staff = make_staff()
    for _ in range(services.MAX_FAILURES):
        post(Client(), staff, password="wrong")
    resp = post(Client(), staff)  # now right, but locked
    assert "Too many attempts" in resp.content.decode()
    code = StaffCode.objects.get(user=staff.user)
    code.locked_until = None
    code.save()
    assert post(Client(), staff).status_code == 302


def test_the_admins_own_login_page_sends_people_to_ours(db):
    resp = Client().get("/admin/login/?next=/admin/registry/")
    assert resp.status_code == 302
    assert resp["Location"] == "/sign-in/?next=%2Fadmin%2Fregistry%2F"


def test_a_session_that_skipped_the_code_is_ended(make_staff):
    staff = make_staff()
    client = Client()
    client.force_login(staff.user)  # as any other way of logging in would
    assert client.get("/admin/").status_code == 302
    assert "_auth_user_id" not in client.session


def test_sign_in_does_not_redirect_to_other_sites(make_staff):
    staff = make_staff()
    resp = post(Client(), staff, next="https://evil.example/")
    assert resp["Location"] == "/"


def test_signing_out_ends_the_session(make_staff):
    client = make_staff().client()
    client.post("/sign-out/")
    assert client.get("/admin/").status_code == 302


def test_a_lost_phone_gets_a_new_secret_and_the_old_one_stops(make_staff, clock):
    staff = make_staff()
    old = staff.secret
    staff.secret = services.new_code(staff.user, by="test")
    assert old != staff.secret
    clock.next_code()
    old_code = totp.code_at(old, totp.step_of())
    assert GENERIC in post(Client(), staff, code=old_code).content.decode()
    assert services.confirm_code(staff.user, staff.code(), by="test")
    assert post(Client(), staff).status_code == 302


def test_staff_passwords_must_be_long(db):
    from django.core.exceptions import ValidationError

    with pytest.raises(ValidationError):
        services.create_staff("kofi", "kofi@example.test", "short", "support", by="test")
    with pytest.raises(services.StaffError, match="Role"):
        services.create_staff("kofi", "kofi@example.test", "x" * 20, "owner", by="test")


def test_the_secret_is_stored_sealed(make_staff):
    staff = make_staff()
    code = StaffCode.objects.get(user=staff.user)
    assert staff.secret not in code.sealed and code.key_id == "k1"


def test_restricted_networks_refuse_other_addresses(make_staff, settings):
    from cc.core.network import AllowedNetworksMiddleware, parse_networks

    settings.STAFF_ALLOWED_NETWORKS = ["203.0.113.0/24"]
    middleware = AllowedNetworksMiddleware(lambda request: "passed")
    assert middleware.networks == parse_networks(["203.0.113.0/24"])

    class Request:
        def __init__(self, ip, path="/admin/"):
            self.META, self.path = {"REMOTE_ADDR": ip}, path

    assert middleware(Request("203.0.113.9")) == "passed"
    assert middleware(Request("198.51.100.1")).status_code == 403
    assert middleware(Request("198.51.100.1", "/healthz")) == "passed"
