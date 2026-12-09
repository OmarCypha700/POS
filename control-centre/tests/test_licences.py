"""Licences and check-ins in the control centre (ADR-057, ADR-058)."""

import base64
import io
import json
from datetime import timedelta
from pathlib import Path

import jsonschema
import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, connection
from django.test import Client
from django.utils import timezone

from cc.core import signing
from cc.licensing import services
from cc.licensing.models import CheckIn, CheckInToken, Licence, PlanTerms
from cc.registry.models import Customer, Installation, Vps
from cc.stafflog.models import AppendOnlyError, StaffEvent

GOOD = {
    "version": "1.4.0",
    "health": "ok",
    "backup_age_hours": 7.5,
    "licence_state": "valid",
    "devices": 4,
    "businesses": 1,
}


def schema(name):
    path = Path(settings.CONTRACTS_DIR) / "control-centre" / name
    return json.loads(path.read_text(encoding="utf-8"))


def decode(document):
    """Check a licence as the POS does: the public key alone, offline."""
    jsonschema.validate(document, schema("licence.v1.schema.json"))
    data = base64.urlsafe_b64decode(document["body"] + "==")
    public = base64.b64decode(signing.public_keys()[document["kid"]])
    sig = base64.urlsafe_b64decode(document["sig"] + "==")
    Ed25519PublicKey.from_public_bytes(public).verify(sig, data)  # raises if wrong
    body = json.loads(data)
    jsonschema.validate(body, schema("licence.v1.schema.json")["$defs"]["body"])
    return body


@pytest.fixture
def inst(db):
    vps = Vps.objects.create(name="vps-a", ipv4="203.0.113.10", cpus=4, memory_mb=8192, disk_gb=160)
    return Installation.objects.create(
        customer=Customer.objects.create(name="Kumasi Mart"),
        slug="kumasi-mart",
        domain="kumasi-mart.example.com",
        deployment="dedicated",
        vps=vps,
        plan="business",
        version="1.0.0",
        state="active",
    )


@pytest.fixture
def token(inst):
    return services.new_token(inst, by="test")


def post(token, payload=GOOD, **headers):
    return Client().post(
        "/api/check-in",
        json.dumps(payload),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
        **headers,
    )


def test_a_licence_is_signed_checks_with_the_public_key_and_carries_the_plan_terms(inst):
    licence = services.issue(inst, by="test")
    body = decode(licence.document)
    assert body["installation_id"] == str(inst.installation_id)
    assert body["deployment"] == "dedicated" and body["plan"] == "business"
    assert body["entitlements"] == PlanTerms.objects.get(plan="business").entitlements
    assert licence.valid_until - licence.issued_at == timedelta(days=services.VALID_DAYS)
    assert StaffEvent.objects.filter(action="licence.issued").exists()


def test_a_changed_licence_does_not_check(inst):
    document = dict(services.issue(inst, by="test").document)
    body = json.loads(base64.urlsafe_b64decode(document["body"] + "=="))
    body["plan"] = "enterprise"
    document["body"] = signing.b64url(signing.canonical(body))
    with pytest.raises(InvalidSignature):
        decode(document)


@pytest.mark.parametrize(
    "change, message",
    [
        ({"deployment": "shared"}, "reads plans directly"),
        ({"state": "suspended"}, "only planned or active"),
        ({"state": "leaving"}, "only planned or active"),
    ],
)
def test_only_active_local_or_dedicated_installations_get_licences(inst, change, message):
    Installation.objects.filter(pk=inst.pk).update(**change)
    inst.refresh_from_db()
    with pytest.raises(services.LicenceError, match=message):
        services.issue(inst, by="test")


def test_check_in_records_the_health_and_hands_back_a_licence(token, inst):
    resp = post(token)
    assert resp.status_code == 200
    reply = resp.json()
    jsonschema.validate(reply, schema("check-in.v1.schema.json")["$defs"]["reply"])
    assert decode(reply["licence"])["installation_id"] == str(inst.installation_id)
    stored = CheckIn.objects.get()
    assert stored.devices == 4 and stored.backup_age_hours == 7.5 and stored.version == "1.4.0"


def test_the_licence_is_renewed_only_once_a_day(token, inst, monkeypatch):
    post(token)
    post(token)
    assert Licence.objects.count() == 1
    later = timezone.now() + timedelta(hours=services.REFRESH_HOURS, minutes=1)
    monkeypatch.setattr(timezone, "now", lambda: later)
    post(token)
    assert Licence.objects.count() == 2


def test_a_suspended_installation_keeps_its_last_licence_but_gets_no_new_one(
    token, inst, monkeypatch
):
    first = post(token).json()["licence"]
    Installation.objects.filter(pk=inst.pk).update(state="suspended")
    later = timezone.now() + timedelta(days=2)
    monkeypatch.setattr(timezone, "now", lambda: later)
    assert post(token).json()["licence"] == first
    assert Licence.objects.count() == 1


def test_an_installation_never_licensed_and_not_active_gets_none(token, inst):
    Installation.objects.filter(pk=inst.pk).update(state="suspended")
    assert post(token).json()["licence"] is None


@pytest.mark.parametrize(
    "payload",
    [
        {**GOOD, "sales_today": 1200},  # anything beyond health is refused
        {**GOOD, "business_name": "Kumasi Mart"},
        {k: v for k, v in GOOD.items() if k != "devices"},
        {**GOOD, "health": "great"},
        [GOOD],
    ],
)
def test_a_check_in_with_anything_but_the_allowed_fields_is_refused(token, payload):
    resp = post(token, payload)
    assert resp.status_code == 400 and resp.json() == {"code": "not_a_check_in"}
    assert not CheckIn.objects.exists()


def test_the_stored_fields_are_exactly_the_contracts(db):
    allowed = set(schema("check-in.v1.schema.json")["properties"])
    stored = {f.name for f in CheckIn._meta.get_fields()} - {
        "id",
        "installation",
        "received_at",
        "ip",
    }
    assert stored == allowed


@pytest.mark.parametrize("header", ["", "Bearer ", "Bearer cci_unknown", "Basic abc"])
def test_check_in_needs_a_known_token(token, header):
    resp = Client().post(
        "/api/check-in",
        json.dumps(GOOD),
        content_type="application/json",
        HTTP_AUTHORIZATION=header,
    )
    assert resp.status_code == 401 and not CheckIn.objects.exists()


def test_a_new_token_stops_the_old_one_and_only_its_hash_is_kept(token, inst):
    assert token not in CheckInToken.objects.get().token_hash
    newer = services.new_token(inst, by="test")
    assert post(token).status_code == 401
    assert post(newer).status_code == 200


def test_a_removed_installation_cannot_check_in(token, inst):
    Installation.objects.filter(pk=inst.pk).update(state="removed")
    assert post(token).status_code == 401


def test_check_in_is_only_a_post_and_needs_no_session(token):
    assert Client().get("/api/check-in", HTTP_AUTHORIZATION=f"Bearer {token}").status_code == 405


def test_a_large_body_is_refused(token):
    resp = post(token, {**GOOD, "version": "x" * 5000})
    assert resp.status_code == 413


def test_check_in_stays_open_when_staff_pages_are_limited_to_known_networks(token, settings):
    from cc.core.network import AllowedNetworksMiddleware

    settings.STAFF_ALLOWED_NETWORKS = ["203.0.113.0/24"]
    middleware = AllowedNetworksMiddleware(lambda request: "passed")

    class Request:
        META, path = {"REMOTE_ADDR": "198.51.100.1"}, "/api/check-in"

    assert middleware(Request()) == "passed"


def test_licences_are_never_changed(inst):
    licence = services.issue(inst, by="test")
    with pytest.raises(AppendOnlyError):
        licence.save()
    with pytest.raises(DatabaseError), connection.cursor() as cursor:
        cursor.execute("UPDATE licensing_licence SET plan = 'enterprise'")


def test_a_new_key_signs_new_licences_and_both_public_keys_are_printed(inst, licence_key):
    call_command("licence_key", "add", stdout=io.StringIO())
    out = io.StringIO()
    call_command("licence_key", "public", stdout=out)
    assert out.getvalue().count('": "') == 2
    newest = list(signing.public_keys())[-1]
    assert services.issue(inst, by="test").document["kid"] == newest
    with pytest.raises(CommandError, match="already exists"):
        call_command("licence_key", "create", stdout=io.StringIO())


def test_issue_licence_writes_a_file_for_a_local_server(inst, tmp_path):
    Installation.objects.filter(pk=inst.pk).update(deployment="local", vps=None)
    out = tmp_path / "kumasi.licence"
    call_command("issue_licence", "kumasi-mart", out=str(out), stdout=io.StringIO())
    assert decode(json.loads(out.read_text()))["deployment"] == "local"


def test_installation_token_prints_a_working_token(inst):
    out = io.StringIO()
    call_command("installation_token", "kumasi-mart", stdout=out)
    token = next(w for w in out.getvalue().split() if w.startswith("cci_"))
    assert post(token).status_code == 200


def test_staff_issue_a_licence_from_the_installations_list(make_staff, inst):
    client = make_staff("operations").client()
    resp = client.post(
        "/admin/registry/installation/",
        {"action": "issue_now", "_selected_action": [inst.pk]},
    )
    assert resp.status_code == 302 and Licence.objects.filter(installation=inst).count() == 1


def test_plan_terms_start_from_the_placeholder_values(db):
    assert set(PlanTerms.objects.values_list("plan", flat=True)) == {
        "free_mobile",
        "paid_mobile",
        "business",
        "enterprise",
    }
    assert PlanTerms.objects.get(plan="business").entitlements["limits.branches"] == 5


def test_signing_matches_the_shared_test_vector(settings, tmp_path):
    """The POS checks the same file (backend tests): both sides agree on every byte."""
    vector = json.loads(
        (Path(settings.CONTRACTS_DIR) / "test-vectors" / "licence.v1.json").read_text()
    )
    key_file = tmp_path / "vector.key"
    key_file.write_text(f"{vector['kid']}:{vector['test_only_seed']}\n", encoding="ascii")
    settings.LICENCE_KEY_FILE = str(key_file)
    assert signing.sign(vector["body"]) == vector["document"]
    assert signing.public_keys() == {vector["kid"]: vector["public_key"]}
