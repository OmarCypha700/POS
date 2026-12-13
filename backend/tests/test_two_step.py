"""Step 5.5 (doc 19 §5.6, exit criterion 6): two-step sign-in. A password alone never signs in
an account with two-step; a recovery code works once; someone the business requires to use it
must set it up before doing anything else; a till already signed in keeps selling."""

import pytest
from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts import totp, two_step
from apps.accounts.models import Device, TwoStep
from apps.audit.models import AuditEvent
from apps.platform_core.context import tenant_context
from conftest import PASSWORD, authed_client, device_payload
from tests.sync_helpers import Till, product

pytestmark = pytest.mark.django_db

RFC_SECRET = b"12345678901234567890"

# Two-step sign-in is paused (6 Dec 2026): the feature tests run again when it is switched on.
when_on = pytest.mark.skipif(not two_step.ENABLED, reason="two-step sign-in is paused")


@pytest.fixture
def clock(monkeypatch):
    """Freeze the time the codes are worked out from."""

    class Clock:
        now = 1_800_000_000.0

        def time(self):
            return self.now

        def tick(self, steps=1):
            self.now += totp.STEP_SECONDS * steps

    fake = Clock()
    monkeypatch.setattr(totp, "time", fake)
    return fake


def code_now(secret, clock, offset=0):
    return totp.hotp(totp._key(secret), int(clock.now // 30) + offset)


def login(identifier, password=PASSWORD, device=None):
    return APIClient().post(
        "/api/v1/auth/login",
        {"identifier": identifier, "password": password, "device": device or device_payload()},
        format="json",
    )


def second_step(challenge, code):
    return APIClient().post(
        "/api/v1/auth/login/two-step", {"challenge": challenge, "code": code}, format="json"
    )


def turn_on(client, clock):
    """Set up two-step for the signed-in person; returns (secret, recovery codes)."""
    started = client.post("/api/v1/auth/me/two-step/setup", {"password": PASSWORD}, format="json")
    assert started.status_code == 200, started.json()
    secret = started.json()["secret"]
    done = client.post(
        "/api/v1/auth/me/two-step/confirm", {"code": code_now(secret, clock)}, format="json"
    )
    assert done.status_code == 200, done.json()
    clock.tick()  # the code just used cannot be used again
    return secret, done.json()["recovery_codes"]


def actions(biz, action):
    with tenant_context(biz.tenant_id):
        return list(AuditEvent.objects.filter(action=action).order_by("seq"))


# ---------------------------------------------------------------- the codes


@pytest.mark.parametrize(
    ("when", "expected"),
    [
        (59, "94287082"),
        (1111111109, "07081804"),
        (1111111111, "14050471"),
        (1234567890, "89005924"),
        (2000000000, "69279037"),
        (20000000000, "65353130"),
    ],
)
def test_codes_match_rfc_6238(when, expected):
    assert totp.hotp(RFC_SECRET, when // 30, digits=8) == expected


def test_one_step_of_drift_and_never_twice():
    secret = totp.new_secret()
    now = 1_700_000_000
    step = totp.step_at(now)
    key = totp._key(secret)
    assert totp.match(secret, totp.hotp(key, step), when=now) == step
    assert totp.match(secret, totp.hotp(key, step - 1), when=now) == step - 1
    assert totp.match(secret, totp.hotp(key, step + 1), when=now) == step + 1
    assert totp.match(secret, totp.hotp(key, step - 2), when=now) is None
    assert totp.match(secret, totp.hotp(key, step), when=now, after_step=step) is None
    assert totp.match(secret, "12345", when=now) is None
    uri = totp.provisioning_uri(secret, account="ama@example.test", issuer="Alfa Calix POS")
    assert uri.startswith("otpauth://totp/Alfa%20Calix%20POS%3Aama%40example.test?secret=")


# ---------------------------------------------------------------- set-up and sign-in


@when_on
def test_setting_up_needs_the_password_and_a_code_from_the_app(make_business, clock):
    biz = make_business()
    c = biz.client
    wrong = c.post("/api/v1/auth/me/two-step/setup", {"password": "nope"}, format="json")
    assert wrong.json()["code"] == "wrong_password"
    started = c.post("/api/v1/auth/me/two-step/setup", {"password": PASSWORD}, format="json")
    secret = started.json()["secret"]
    assert started.json()["otpauth_uri"].startswith("otpauth://totp/")
    # Not on until confirmed: the password alone still signs in.
    assert "access_token" in login(biz.email).json()
    bad = c.post("/api/v1/auth/me/two-step/confirm", {"code": "000000"}, format="json")
    assert bad.json()["code"] == "wrong_code"
    done = c.post(
        "/api/v1/auth/me/two-step/confirm", {"code": code_now(secret, clock)}, format="json"
    )
    codes = done.json()["recovery_codes"]
    assert len(codes) == 10 and len(set(codes)) == 10
    assert c.get("/api/v1/auth/me").json()["two_step"] == {
        "enabled": True,
        "required": False,
        "setup_required": False,
        "recovery_codes_left": 10,
    }
    # The secret is kept encrypted.
    assert secret not in TwoStep.objects.get().secret
    again = c.post("/api/v1/auth/me/two-step/setup", {"password": PASSWORD}, format="json")
    assert again.json()["code"] == "two_step_already_on"
    event = c.get("/api/v1/audit-events?action=two_step.enabled").json()["results"][0]
    assert event["sentence"].endswith("turned on two-step sign-in.")


@when_on
def test_a_password_alone_never_signs_in(make_business, clock):
    biz = make_business()
    secret, _ = turn_on(biz.client, clock)
    devices = Device.all_tenants.count()

    first = login(biz.email)
    assert first.status_code == 200
    body = first.json()
    assert body["two_step_required"] is True and "access_token" not in body
    assert Device.all_tenants.count() == devices  # nothing is registered before the code

    wrong = second_step(body["challenge"], "000000")
    assert wrong.status_code == 401 and wrong.json()["code"] == "wrong_code"
    code = code_now(secret, clock)
    ok = second_step(body["challenge"], code)
    assert ok.status_code == 200, ok.json()
    assert authed_client(ok.json()["access_token"]).get("/api/v1/branches").status_code == 200
    # The challenge is used, and the same code does not work for another sign-in.
    assert second_step(body["challenge"], code).json()["code"] == "challenge_expired"
    reused = second_step(login(biz.email).json()["challenge"], code)
    assert reused.json()["code"] == "wrong_code"

    # A wrong password is still just a wrong password.
    assert login(biz.email, "wrong-password-123").json()["code"] == "invalid_credentials"


@when_on
def test_five_wrong_codes_end_the_challenge_and_it_expires(make_business, clock):
    biz = make_business()
    secret, _ = turn_on(biz.client, clock)
    challenge = login(biz.email).json()["challenge"]
    for _ in range(4):
        assert second_step(challenge, "000000").json()["code"] == "wrong_code"
    assert second_step(challenge, "000000").json()["code"] == "challenge_expired"
    assert second_step(challenge, code_now(secret, clock)).json()["code"] == "challenge_expired"

    late = login(biz.email).json()["challenge"]
    clock.tick(11)  # five and a half minutes
    from django.utils import timezone

    from apps.accounts.models import SignInChallenge

    SignInChallenge.objects.filter(used_at__isnull=True).update(expires_at=timezone.now())
    assert second_step(late, code_now(secret, clock)).json()["code"] == "challenge_expired"


@when_on
def test_a_recovery_code_works_once(make_business, clock):
    biz = make_business()
    _, codes = turn_on(biz.client, clock)
    used = codes[3]
    ok = second_step(login(biz.email).json()["challenge"], used.upper().replace("-", " "))
    assert ok.status_code == 200, ok.json()
    me = authed_client(ok.json()["access_token"]).get("/api/v1/auth/me").json()
    assert me["two_step"]["recovery_codes_left"] == 9
    again = second_step(login(biz.email).json()["challenge"], used)
    assert again.status_code == 401 and again.json()["code"] == "wrong_code"
    event = biz.client.get("/api/v1/audit-events?action=two_step.recovery_code_used").json()
    assert event["results"][0]["sentence"].endswith(
        "signed in with a recovery code instead of the authenticator app."
    )


@when_on
def test_new_recovery_codes_replace_the_old(make_business, clock):
    biz = make_business()
    secret, old = turn_on(biz.client, clock)
    resp = biz.client.post(
        "/api/v1/auth/me/two-step/recovery-codes",
        {"password": PASSWORD, "code": code_now(secret, clock)},
        format="json",
    )
    assert resp.status_code == 200
    new = resp.json()["recovery_codes"]
    assert not set(new) & set(old)
    assert second_step(login(biz.email).json()["challenge"], old[0]).status_code == 401
    assert second_step(login(biz.email).json()["challenge"], new[0]).status_code == 200


@when_on
def test_turning_it_off_needs_a_code_and_a_lost_key_means_setting_it_up_again(make_business, clock):
    biz = make_business()
    secret, _ = turn_on(biz.client, clock)
    no_code = biz.client.post(
        "/api/v1/auth/me/two-step/disable", {"password": PASSWORD, "code": "000000"}, format="json"
    )
    assert no_code.json()["code"] == "wrong_code"
    with override_settings(MFA_KEY="a-different-key"):
        # The secret cannot be read with another key: app codes stop working.
        assert second_step(login(biz.email).json()["challenge"], code_now(secret, clock)).json()[
            "code"
        ] == ("wrong_code")
    off = biz.client.post(
        "/api/v1/auth/me/two-step/disable",
        {"password": PASSWORD, "code": code_now(secret, clock)},
        format="json",
    )
    assert off.status_code == 204
    assert "access_token" in login(biz.email).json()
    assert actions(biz, "two_step.disabled")


# ---------------------------------------------------------------- requiring it


@when_on
def test_a_required_manager_must_set_it_up_first(make_business, clock):
    biz = make_business()
    manager = biz.add_staff("general_manager")
    cashier = biz.add_staff("cashier")
    resp = biz.client.put(
        "/api/v1/two-step/requirement",
        {"permissions": biz.client.get("/api/v1/two-step/requirement").json()["suggested"]},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    names = {m["display_name"]: m["set_up"] for m in resp.json()["members"]}
    assert len(names) == 2 and not any(names.values())  # the owner and the manager

    # Cashiers are never forced.
    assert login(cashier.email).json()["two_step_setup_required"] is False

    first = login(manager.email).json()
    assert first["two_step_setup_required"] is True
    limited = authed_client(first["access_token"])
    refused = limited.get("/api/v1/products")
    assert refused.status_code == 403 and refused.json()["code"] == "two_step_setup_required"
    me = limited.get("/api/v1/auth/me").json()
    assert me["permissions"] == [] and me["two_step"]["setup_required"] is True
    assert limited.post("/api/v1/auth/me/password", {}, format="json").status_code == 403
    # Refreshing keeps it limited.
    rotated = APIClient().post(
        "/api/v1/auth/refresh", {"refresh_token": first["refresh_token"]}, format="json"
    )
    assert rotated.json()["two_step_setup_required"] is True
    limited = authed_client(rotated.json()["access_token"])
    assert limited.get("/api/v1/products").status_code == 403

    turn_on(limited, clock)
    assert limited.get("/api/v1/products").status_code == 200
    me = limited.get("/api/v1/auth/me").json()["two_step"]
    assert me["required"] is True and me["setup_required"] is False
    # Required: it cannot be turned off.
    secret_less = limited.post(
        "/api/v1/auth/me/two-step/disable", {"password": PASSWORD, "code": "1"}, format="json"
    )
    assert secret_less.json()["code"] == "two_step_is_required"
    listed = biz.client.get("/api/v1/two-step/requirement").json()["members"]
    assert sorted(m["set_up"] for m in listed) == [False, True]


@when_on
def test_a_till_already_signed_in_keeps_selling(make_business, clock):
    biz = make_business()
    item = product(biz.client, stock=10, branch=biz.branch_id)
    manager = biz.add_staff("general_manager")
    till = Till(manager, biz.register_id)
    sale = till.sale([(item, 1)])
    biz.client.put(
        "/api/v1/two-step/requirement",
        {"permissions": ["access_control.member.edit"]},
        format="json",
    )
    # Sales made offline before or after the change are accepted when the till syncs...
    assert till.push_one(sale)["status"] == "accepted"
    assert till.push_one(till.sale([(item, 2)]))["status"] == "accepted"
    # ...and its session stays a full session when it renews.
    rotated = APIClient().post(
        "/api/v1/auth/refresh", {"refresh_token": manager.tokens["refresh_token"]}, format="json"
    )
    assert rotated.json()["two_step_setup_required"] is False
    renewed = Till(authed_client(rotated.json()["access_token"]), biz.register_id)
    renewed.seq = till.seq
    assert renewed.push_one(renewed.sale([(item, 1)]))["status"] == "accepted"
    # Only a new sign-in asks for the set-up.
    assert login(manager.email).json()["two_step_setup_required"] is True


@when_on
def test_who_may_require_it(make_business):
    biz = make_business()
    manager = biz.add_staff("general_manager")
    body = {"permissions": ["access_control.member.edit"]}
    assert manager.get("/api/v1/two-step/requirement").status_code == 403
    assert manager.put("/api/v1/two-step/requirement", body, format="json").status_code == 403
    bad = biz.client.put(
        "/api/v1/two-step/requirement", {"permissions": ["no.such.thing"]}, format="json"
    )
    assert bad.json()["code"] == "invalid_value"
    assert biz.client.put("/api/v1/two-step/requirement", body, format="json").status_code == 200
    off = biz.client.put("/api/v1/two-step/requirement", {"permissions": []}, format="json")
    assert off.json()["members"] == []
    sentences = [
        e["sentence"]
        for e in biz.client.get("/api/v1/audit-events?action=two_step.requirement_changed").json()[
            "results"
        ]
    ]
    assert sentences[0].endswith("stopped requiring two-step sign-in.")
    assert sentences[1].endswith("changed who must use two-step sign-in.")


# ---------------------------------------------------------------- a lost phone


@when_on
def test_turning_it_off_for_someone_else(make_business, clock):
    biz = make_business()
    manager = biz.add_staff("general_manager")
    cashier = biz.add_staff("cashier")
    branch_manager = biz.add_staff("branch_manager", "branch", [biz.branch_id])
    turn_on(cashier, clock)
    turn_on(biz.client, clock)

    def reset(client, membership_id):
        return client.post(f"/api/v1/members/{membership_id}/two-step-reset")

    assert reset(branch_manager, cashier.membership_id).status_code == 403
    assert reset(cashier, cashier.membership_id).status_code == 403
    assert reset(manager, biz.membership_id).json()["code"] == "owner_only"
    assert reset(manager, manager.membership_id).json()["code"] == "self_change"
    members = {m["id"]: m["two_step"] for m in manager.get("/api/v1/members").json()}
    assert members[cashier.membership_id] is True

    assert reset(manager, cashier.membership_id).status_code == 204
    assert "access_token" in login(cashier.email).json()
    members = {m["id"]: m["two_step"] for m in manager.get("/api/v1/members").json()}
    assert members[cashier.membership_id] is False
    event = biz.client.get("/api/v1/audit-events?action=two_step.reset").json()["results"][0]
    assert "turned off two-step sign-in for" in event["sentence"]


@when_on
def test_the_server_pc_can_turn_it_off_for_the_last_owner(make_business, clock, capsys):
    biz = make_business()
    turn_on(biz.client, clock)
    call_command("reset_two_step", biz.email)
    assert "Two-step sign-in is off" in capsys.readouterr().out
    assert "access_token" in login(biz.email).json()
    event = biz.client.get("/api/v1/audit-events?action=two_step.reset").json()["results"][0]
    assert event["sentence"].endswith("was turned off on the server PC.")


# ---------------------------------------------------------------- while it is paused


@pytest.mark.skipif(two_step.ENABLED, reason="two-step sign-in is switched on")
def test_while_paused_it_is_off_everywhere(make_business):
    from apps.access_control.services import collect_permission_catalogue
    from apps.accounts.models import TwoStep as Model
    from apps.accounts.models import User

    biz = make_business()
    manager = biz.add_staff("general_manager")
    for path in (
        "/api/v1/auth/me/two-step",
        "/api/v1/two-step/requirement",
        f"/api/v1/members/{manager.membership_id}/two-step-reset",
    ):
        assert biz.client.post(path, {}, format="json").status_code == 404, path
    assert APIClient().post("/api/v1/auth/login/two-step", {}).status_code == 404
    catalogue = collect_permission_catalogue()
    assert "access_control.two_step.require" not in catalogue
    assert "access_control.member.two_step_reset" not in catalogue

    # Even with a requirement or an authenticator left over, the password signs in fully.
    from apps.accounts.two_step import _encrypt

    with tenant_context(biz.tenant_id):
        from apps.organisations.models import Organisation

        Organisation.objects.update(two_step_for=["access_control.member.edit"])
    Model.objects.create(
        user=User.objects.get(email=biz.email),
        secret=_encrypt(totp.new_secret()),
        confirmed_at="2026-12-06T00:00:00Z",
    )
    body = login(biz.email).json()
    assert "access_token" in body and body["two_step_setup_required"] is False
    assert login(manager.email).json()["two_step_setup_required"] is False
    me = authed_client(body["access_token"]).get("/api/v1/auth/me").json()["two_step"]
    assert me == {
        "enabled": False,
        "required": False,
        "setup_required": False,
        "recovery_codes_left": 0,
    }


# A first password (step 9.2) together with a requirement to use two-step. These run while
# two-step is paused too, because they guard what the two kinds of limited session may do.


def _required_owner(make_business, monkeypatch, *, first_password):
    from apps.accounts.models import User
    from apps.organisations.models import Organisation

    monkeypatch.setattr(two_step, "ENABLED", True)
    biz = make_business()
    with tenant_context(biz.tenant_id):
        Organisation.objects.update(two_step_for=["access_control.member.edit"])
    User.objects.filter(email=biz.email).update(must_change_password=first_password)
    body = login(biz.email).json()
    assert body["two_step_setup_required"] is True
    return authed_client(body["access_token"])


def _change_password(client):
    return client.post(
        "/api/v1/auth/me/password",
        {"current_password": PASSWORD, "new_password": PASSWORD + " new"},
        format="json",
    )


@pytest.mark.django_db
def test_a_first_password_is_replaced_before_two_step_is_set_up(make_business, monkeypatch):
    client = _required_owner(make_business, monkeypatch, first_password=True)
    assert client.get("/api/v1/products").json()["code"] == "password_change_required"
    assert _change_password(client).status_code == 204
    assert client.get("/api/v1/products").json()["code"] == "two_step_setup_required"


@pytest.mark.django_db
def test_a_session_waiting_for_two_step_cannot_change_the_password(make_business, monkeypatch):
    client = _required_owner(make_business, monkeypatch, first_password=False)
    refused = _change_password(client)
    assert refused.status_code == 403 and refused.json()["code"] == "two_step_setup_required"
