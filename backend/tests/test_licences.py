"""Step 8.4: signed offline licences (ADR-057) and the daily check-in (ADR-058).

A licence never stops a sale. These tests make licences with a key made here, as the control
centre would, and check the shared test vector the control centre is tested against too.
"""

import base64
import io
import json
import uuid
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from apps.migration import check_in
from apps.onboarding import windows
from apps.subscriptions import licence, licence_keys
from apps.subscriptions.models import InstalledLicence, LicenceClock

from .sync_helpers import Till, product

INSTALLATION = "5d0c6a1e-3b7f-4c2d-8e9a-1f2b3c4d5e6f"
T0 = datetime(2027, 1, 1, 9, 0, tzinfo=UTC)
ENTITLEMENTS = {
    "limits.branches": 2,
    "limits.registers": 5,
    "limits.staff": 5,
    "limits.devices": 5,
    "limits.products": 100,
    "limits.customers": None,
    "features.cloud_sync": True,
}


def _vector():
    return json.loads(
        (Path(settings.CONTRACTS_DIR) / "test-vectors" / "licence.v1.json").read_text()
    )


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Signer:
    """Signs licences as the control centre does."""

    def __init__(self, kid="cc-test"):
        self.kid, self.key = kid, Ed25519PrivateKey.generate()

    @property
    def public(self):
        raw = self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        return base64.b64encode(raw).decode()

    def document(self, issued=T0, days=45, **body_changes):
        body = {
            "licence_id": str(uuid.uuid4()),
            "installation_id": INSTALLATION,
            "deployment": "dedicated",
            "plan": "business",
            "entitlements": ENTITLEMENTS,
            "issued_at": issued.isoformat().replace("+00:00", "Z"),
            "valid_until": (issued + timedelta(days=days)).isoformat().replace("+00:00", "Z"),
            "refresh_after": (issued + timedelta(days=1)).isoformat().replace("+00:00", "Z"),
            **body_changes,
        }
        data = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        return {
            "format": 1,
            "kid": self.kid,
            "body": _b64url(data),
            "sig": _b64url(self.key.sign(data)),
        }


@pytest.fixture
def signer():
    return Signer()


@pytest.fixture
def licensed(signer, settings):
    """This installation as a dedicated one whose licences are on."""
    settings.LICENCE_MODE = "required"
    settings.LICENCE_PUBLIC_KEYS = {signer.kid: signer.public}
    settings.INSTALLATION_ID = INSTALLATION
    settings.DEPLOYMENT_MODE = "dedicated"
    return signer


class Clock:
    """The licence module's clock only: sign-in tokens and everything else keep real time."""

    def __init__(self, monkeypatch, at):
        self.at = at
        monkeypatch.setattr(licence, "timezone", SimpleNamespace(now=lambda: self.at))


@pytest.fixture
def clock(monkeypatch):
    return Clock(monkeypatch, T0 + timedelta(hours=1))


# ---------------------------------------------------------------- checking a licence


def test_the_shared_test_vector_is_accepted(settings):
    vector = _vector()
    settings.LICENCE_PUBLIC_KEYS = {vector["kid"]: vector["public_key"]}
    settings.INSTALLATION_ID = vector["body"]["installation_id"]
    settings.DEPLOYMENT_MODE = vector["body"]["deployment"]
    assert licence.verify(vector["document"]) == vector["body"]


def test_the_test_vector_key_is_never_shipped():
    """Its private half is published, so its public half must never be trusted."""
    assert _vector()["public_key"] not in licence_keys.PUBLIC_KEYS.values()
    assert _vector()["kid"] not in licence_keys.PUBLIC_KEYS


def _tampered(document):
    body = json.loads(base64.urlsafe_b64decode(document["body"] + "=="))
    body["plan"] = "enterprise"
    data = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    return {**document, "body": _b64url(data)}


@pytest.mark.parametrize(
    "make, code",
    [
        (lambda s: _tampered(s.document()), "bad_signature"),
        (lambda s: Signer("cc-other").document(), "unknown_key"),
        (lambda s: Signer(s.kid).document(), "bad_signature"),  # right kid, wrong key
        (lambda s: s.document(installation_id="another-installation"), "other_installation"),
        (lambda s: s.document(deployment="local"), "other_deployment"),
        (lambda s: {**s.document(), "extra": 1}, "malformed"),
        (lambda s: s.document(plan="Gold Plan!"), "malformed"),
        (lambda s: [], "malformed"),
    ],
)
def test_a_licence_that_is_not_genuine_or_not_ours_is_refused(licensed, make, code):
    with pytest.raises(licence.LicenceError) as caught:
        licence.verify(make(licensed))
    assert caught.value.code == code


@pytest.mark.django_db
def test_only_a_newer_licence_replaces_the_one_in_force(licensed, clock):
    first, installed = licence.install(licensed.document(), source="file")
    assert installed
    older, installed = licence.install(
        licensed.document(issued=T0 - timedelta(days=1)), source="file"
    )
    assert not installed and older == first
    newer, installed = licence.install(
        licensed.document(issued=T0 + timedelta(hours=1)), source="file"
    )
    assert installed and InstalledLicence.objects.count() == 2
    assert licence.current().valid_until == newer.valid_until


# ---------------------------------------------------------------- states and the clock


@pytest.mark.django_db
@pytest.mark.parametrize(
    "day, state",
    [(10, "valid"), (44, "valid"), (50, "grace"), (74, "grace"), (76, "admin_paused")],
)
def test_valid_then_thirty_days_grace_then_admin_paused(licensed, clock, day, state):
    licence.install(licensed.document(), source="file")
    clock.at = T0 + timedelta(days=day)
    assert licence.current().state == state


@pytest.mark.django_db
def test_setting_the_clock_back_does_not_bring_a_licence_back(licensed, clock):
    licence.install(licensed.document(), source="file")
    clock.at = T0 + timedelta(days=80)
    assert licence.current().state == "admin_paused"
    clock.at = T0 + timedelta(days=5)  # someone sets the computer's clock back
    assert licence.current().state == "admin_paused"
    assert LicenceClock.objects.get().latest_seen >= T0 + timedelta(days=80)


@pytest.mark.django_db
def test_a_licence_issued_in_the_future_moves_the_clock_on(licensed, clock):
    licence.install(licensed.document(issued=T0 + timedelta(days=100)), source="file")
    clock.at = T0  # this computer is behind: the licence's own time counts
    assert licence.effective_now() >= T0 + timedelta(days=100)


@pytest.mark.django_db
def test_with_licences_off_nothing_changes(settings):
    settings.LICENCE_MODE = "off"
    assert licence.current().state == "off" and licence.current().admin_allowed


# ---------------------------------------------------------------- what pauses and what never does


@pytest.fixture
def biz(make_business):
    return make_business()


def _register(biz):
    return biz.client.post(
        "/api/v1/registers",
        {"branch": biz.branch_id, "code": "R9", "name": "Till 9"},
        format="json",
    )


@pytest.mark.django_db
@pytest.mark.parametrize("state", ["missing", "admin_paused"])
def test_adding_branches_tills_and_staff_pauses_but_selling_never_does(biz, licensed, clock, state):
    milo = product(biz.client, "Milo", "35.00", stock=20, branch=biz.branch_id)
    if state == "admin_paused":
        licence.install(licensed.document(), source="file")
        clock.at = T0 + timedelta(days=80)
    branch = biz.client.post("/api/v1/branches", {"code": "B2", "name": "Second"}, format="json")
    assert branch.status_code == 403 and branch.json()["code"] == "licence_admin_paused"
    assert "Selling" in branch.json()["detail"]
    assert _register(biz).json()["code"] == "licence_admin_paused"
    staff = biz.client.post(
        "/api/v1/members",
        {
            "display_name": "New cashier",
            "email": "new.cashier@example.test",
            "password": "a long example password 2",
            "role": str(biz.role_id("cashier")),
            "scope_type": "business",
            "scope_ids": [],
        },
        format="json",
    )
    assert staff.status_code == 403 and staff.json()["code"] == "licence_admin_paused"

    till = Till(biz.client, biz.register_id)
    assert till.push_one(till.sale([(milo, 2)], tendered="100.00"))["status"] == "accepted"
    assert product(biz.client, "Sugar", "12.00")["id"]  # catalogue work carries on


@pytest.mark.django_db
def test_during_grace_admin_changes_still_work(biz, licensed, clock):
    licence.install(licensed.document(), source="file")
    clock.at = T0 + timedelta(days=50)
    resp = biz.client.post("/api/v1/branches", {"code": "B2", "name": "Second"}, format="json")
    assert resp.status_code == 201, resp.json()


@pytest.mark.django_db
def test_the_plan_limits_come_from_the_licence(biz, licensed, clock):
    licence.install(
        licensed.document(entitlements={**ENTITLEMENTS, "limits.branches": 1}), source="file"
    )
    resp = biz.client.post("/api/v1/branches", {"code": "B2", "name": "Second"}, format="json")
    assert resp.status_code == 403 and resp.json()["code"] == "entitlement_exceeded"
    sub = biz.client.get("/api/v1/subscription").json()
    assert sub["plan_code"] == "business" and sub["entitlements"]["limits.branches"] == 1


@pytest.mark.django_db
def test_the_app_is_told_the_licence_state(biz, licensed, clock, settings):
    settings.LICENCE_MODE = "off"
    assert biz.client.get("/api/v1/auth/me").json()["licence"] is None
    settings.LICENCE_MODE = "required"
    assert biz.client.get("/api/v1/auth/me").json()["licence"]["state"] == "missing"
    licence.install(licensed.document(), source="file")
    clock.at = T0 + timedelta(days=50)
    me = biz.client.get("/api/v1/auth/me").json()["licence"]
    assert me["state"] == "grace" and me["plan"] == "business"
    assert me["grace_until"].startswith("2027-03-17")


# ---------------------------------------------------------------- check-in


def _schema():
    path = Path(settings.CONTRACTS_DIR) / "control-centre" / "check-in.v1.schema.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.django_db
def test_the_check_in_sends_only_what_the_contract_allows(biz, settings, tmp_path):
    settings.BACKUP_DIR = str(tmp_path)
    sent = check_in.payload()
    jsonschema.validate(sent, _schema())
    # Everything required; the restore-check fields only where a VPS reports them (8.6).
    assert set(_schema()["required"]) <= set(sent) <= set(_schema()["properties"])
    assert "drill_ok" not in sent
    assert sent["businesses"] == 1 and sent["devices"] >= 1 and sent["licence_state"] == "off"
    assert sent["backup_age_hours"] is None  # no backups in that folder


@pytest.fixture
def control_centre(licensed, settings, monkeypatch):
    settings.CONTROL_CENTRE_URL = "https://cc.example.test"
    settings.CONTROL_CENTRE_TOKEN = "cci_example-token"
    calls = []

    class Fake:
        reply, date, error = None, None, None

        def __call__(self, url, token, body):
            calls.append((url, token, body))
            if self.error:
                raise check_in.CheckInError(self.error)
            return self.reply, self.date

    fake = Fake()
    fake.calls = calls
    monkeypatch.setattr(check_in, "_post", fake)
    return fake


@pytest.mark.django_db
def test_check_in_installs_the_licence_it_gets_back(biz, control_centre, licensed, clock):
    control_centre.reply = {"licence": licensed.document(), "server_time": "2027-01-01T10:00:00Z"}
    control_centre.date = format_datetime(T0 + timedelta(days=3), usegmt=True)
    out = io.StringIO()
    call_command("check_in", stdout=out)
    assert "New licence installed" in out.getvalue()
    url, token, body = control_centre.calls[0]
    assert url == "https://cc.example.test/api/check-in" and token == "cci_example-token"
    jsonschema.validate(body, _schema())
    assert licence.current().state == "valid"
    # The control centre's clock was noted: three days on, even if this computer is behind.
    assert LicenceClock.objects.get().latest_seen >= T0 + timedelta(days=3)


@pytest.mark.django_db
def test_a_failed_or_bad_check_in_keeps_the_licence_in_force(biz, control_centre, licensed, clock):
    good, _ = licence.install(licensed.document(), source="file")
    control_centre.error = "The control centre could not be reached: timed out."
    with pytest.raises(CommandError, match="could not be reached"):
        call_command("check_in", stdout=io.StringIO())
    control_centre.error = None
    control_centre.reply = {"licence": _tampered(licensed.document(issued=T0 + timedelta(days=1)))}
    with pytest.raises(CommandError, match="refused"):
        call_command("check_in", stdout=io.StringIO())
    assert InstalledLicence.objects.get() == good


@pytest.mark.django_db
def test_check_in_needs_its_settings_and_https(settings):
    settings.CONTROL_CENTRE_URL = ""
    with pytest.raises(check_in.CheckInError, match="not both set"):
        check_in.check_in()
    settings.CONTROL_CENTRE_URL, settings.CONTROL_CENTRE_TOKEN = "http://cc.example.test", "t"
    settings.DEBUG = False
    with pytest.raises(check_in.CheckInError, match="https"):
        check_in.check_in()


# ---------------------------------------------------------------- commands and set-up


@pytest.mark.django_db
def test_install_licence_from_a_file(licensed, clock, tmp_path):
    path = tmp_path / "shop.licence"
    path.write_text(json.dumps(licensed.document()))
    out = io.StringIO()
    call_command("install_licence", str(path), stdout=out)
    assert "Installed" in out.getvalue()
    path.write_text(json.dumps(_tampered(licensed.document())))
    with pytest.raises(CommandError, match="Not installed"):
        call_command("install_licence", str(path), stdout=io.StringIO())


@pytest.mark.django_db
@override_settings(SIGNUP_OPEN=False, SIGNUP_FIRST_BUSINESS=False)
def test_a_local_server_takes_its_plan_from_the_licence(licensed, clock, tmp_path, monkeypatch):
    from apps.organisations.models import Tenant
    from apps.platform_core.context import tenant_context
    from apps.subscriptions.models import TenantSubscription

    settings.DEPLOYMENT_MODE = "local"
    monkeypatch.setenv("LOCAL_OWNER_PASSWORD", "a long example password 1")
    args = dict(
        business="Kofi Stores", owner="Kofi Owusu", email="kofi@example.test", no_migrate=True
    )
    with pytest.raises(CommandError, match="Give the licence"):
        call_command("setup_local", stdout=io.StringIO(), **args)
    path = tmp_path / "kofi.licence"
    path.write_text(json.dumps(licensed.document(deployment="local", plan="enterprise")))
    with pytest.raises(CommandError, match="enterprise plan, not business"):
        call_command(
            "setup_local", licence=str(path), plan="business", stdout=io.StringIO(), **args
        )
    call_command("setup_local", licence=str(path), stdout=io.StringIO(), **args)
    with tenant_context(Tenant.objects.get().id):
        assert TenantSubscription.objects.get().plan.code == "enterprise"


@pytest.mark.django_db
def test_where_licences_are_off_setup_refuses_a_licence_file(tmp_path, settings):
    settings.LICENCE_MODE = "off"
    with pytest.raises(CommandError, match="give --plan"):
        call_command(
            "setup_local",
            business="B",
            owner="X",
            email="x@example.test",
            licence=str(tmp_path / "x"),
            no_migrate=True,
            stdout=io.StringIO(),
        )


def test_a_local_server_checks_in_daily(tmp_path):
    layout = windows.Layout(
        python=tmp_path / "python.exe",
        backend=tmp_path / "backend",
        caddy=tmp_path / "caddy.exe",
        tls_dir=tmp_path / "tls",
        log_dir=tmp_path / "logs",
        backup_dir=tmp_path / "backups",
    )
    task = windows.tasks(layout)[windows.CHECK_IN_TASK]
    assert "localserver.py check-in" in task and "check-in-last.log" in task
    assert windows.CHECK_IN_TASK in windows.DAILY_TASKS


def test_licences_stay_off_until_the_app_ships_a_key():
    """Until the production key is made (step 8.5) nothing changes for local servers."""
    assert licence_keys.PUBLIC_KEYS == {} or all(
        len(base64.b64decode(v)) == 32 for v in licence_keys.PUBLIC_KEYS.values()
    )
