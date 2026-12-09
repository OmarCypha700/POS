"""Provisioning and two-person removal of dedicated installations (step 8.5, ADR-058)."""

import importlib.util
import io
import json
from datetime import timedelta
from pathlib import Path

import jsonschema
import pytest
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import Client
from django.utils import timezone

from cc.licensing import services as licensing
from cc.licensing.models import CheckInToken, Licence
from cc.provisioning import services
from cc.provisioning.models import Removal
from cc.registry.models import Customer, Installation, Vps
from cc.stafflog.models import StaffEvent
from cc.vault.models import Secret

REPO = Path(settings.BASE_DIR).parent


def _load_provision():
    spec = importlib.util.spec_from_file_location("acpos_provision", REPO / "deploy/provision.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def schema():
    path = Path(settings.CONTRACTS_DIR) / "control-centre" / "provisioning.v1.schema.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def inst(db):
    vps = Vps.objects.create(name="vps-a", ipv4="203.0.113.10", cpus=4, memory_mb=8192, disk_gb=160)
    customer = Customer.objects.create(
        name="Kumasi Mart", contact_name="Ama Mensah", contact_email="owner@example.test"
    )
    return Installation.objects.create(
        customer=customer,
        slug="kumasi-mart",
        domain="kumasi-mart.example.com",
        deployment="dedicated",
        vps=vps,
        plan="business",
        version="1.4.0",
    )


@pytest.fixture
def ops(make_staff):
    return make_staff("operations")


def spec_for(inst, staff):
    return services.provisioning_spec(inst, by=staff.user, code=staff.code())


def secret_values(spec):
    return [v for v in spec["secrets"].values()]


def test_the_spec_has_everything_the_vps_needs_and_matches_the_contract(inst, ops):
    spec = spec_for(inst, ops)
    jsonschema.validate(spec, schema())
    assert spec["installation"]["id"] == str(inst.installation_id)
    assert spec["backend_image"] == "registry.example.test/acpos-backend:1.4.0"
    assert spec["owner"] == {
        "business": "Kumasi Mart",
        "name": "Ama Mensah",
        "email": "owner@example.test",
        "phone": "",
    }
    # Every secret is sealed in the vault, and the token is the installation's.
    stored = {s.name: s.value() for s in Secret.objects.filter(installation=inst)}
    assert stored["django_secret_key"] == spec["secrets"]["secret_key"]
    assert stored["check_in_token"] == spec["secrets"]["check_in_token"]
    assert licensing.installation_for(spec["secrets"]["check_in_token"]) == inst
    assert len(set(secret_values(spec))) == len(spec["secrets"])
    # A planned installation gets its first licence, for the plan it was set up with.
    assert spec["licence"] == Licence.objects.get(installation=inst).document


def test_running_it_again_hands_over_the_same_secrets(inst, ops):
    first = spec_for(inst, ops)
    second = spec_for(inst, ops)
    assert first["secrets"] == second["secrets"]
    assert Secret.objects.filter(installation=inst).count() == 7


def test_a_replaced_check_in_token_is_replaced_in_the_vault_too(inst, ops):
    first = spec_for(inst, ops)
    licensing.new_token(inst, by="test")  # e.g. `installation_token` after a leak
    second = spec_for(inst, ops)
    assert second["secrets"]["check_in_token"] != first["secrets"]["check_in_token"]
    assert licensing.installation_for(second["secrets"]["check_in_token"]) == inst
    assert second["secrets"]["secret_key"] == first["secrets"]["secret_key"]


def test_the_log_says_what_was_done_but_holds_no_secret(inst, ops):
    spec = spec_for(inst, ops)
    actions = list(StaffEvent.objects.values_list("action", flat=True))
    assert "secrets.generated" in actions and "provisioning.spec_issued" in actions
    logged = json.dumps(list(StaffEvent.objects.values()), default=str)
    for value in secret_values(spec):
        assert value not in logged


def test_each_spec_needs_a_fresh_code(inst, ops):
    code = ops.code()
    services.provisioning_spec(inst, by=ops.user, code=code)
    with pytest.raises(services.ProvisioningError, match="code"):
        services.provisioning_spec(inst, by=ops.user, code=code)  # already used
    with pytest.raises(services.ProvisioningError, match="code"):
        services.provisioning_spec(inst, by=ops.user, code="000000")


def test_support_staff_cannot_provision(inst, make_staff):
    support = make_staff("support")
    with pytest.raises(services.ProvisioningError, match="allowed"):
        spec_for(inst, support)
    assert not Secret.objects.exists()


@pytest.mark.parametrize(
    "change, message",
    [
        ({"deployment": "shared"}, "not dedicated"),
        ({"state": "leaving"}, "leaving"),
        ({"vps": None}, "Choose a VPS"),
    ],
)
def test_only_ready_dedicated_installations_are_provisioned(inst, ops, change, message):
    Installation.objects.filter(pk=inst.pk).update(**change)
    inst.refresh_from_db()
    with pytest.raises(services.ProvisioningError, match=message):
        spec_for(inst, ops)


def test_the_owner_must_have_an_email_or_phone_entered_by_staff(inst, ops):
    Customer.objects.filter(pk=inst.customer_id).update(contact_email="")
    inst.refresh_from_db()
    with pytest.raises(services.ProvisioningError, match="email or phone"):
        spec_for(inst, ops)


def test_provision_py_accepts_the_spec_and_its_dry_run_shows_no_secret(inst, ops, tmp_path):
    provision = _load_provision()
    spec = spec_for(inst, ops)
    printed = []
    plan = provision.apply_plan(spec, tmp_path / "srv", tmp_path / "cron")
    runner = provision.Runner(secret_values(spec), out=printed.append)
    assert provision.execute(plan, dry_run=True, runner=runner)
    text = "\n".join(printed)
    assert "kumasi-mart" in text and "Dry run" in text
    for value in secret_values(spec):
        assert value not in text
    assert not (tmp_path / "srv").exists()


def test_the_command_prints_the_spec_after_asking_for_the_code(inst, ops, monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt: ops.code())
    out = io.StringIO()
    call_command("provisioning_spec", "kumasi-mart", "--staff", ops.username, stdout=out)
    jsonschema.validate(json.loads(out.getvalue()), schema())
    with pytest.raises(CommandError, match="No installation"):
        call_command("provisioning_spec", "nowhere", "--staff", ops.username, stdout=out)


# ---- Removal: two people ----------------------------------------------------------------


@pytest.fixture
def leaving(inst, ops):
    spec_for(inst, ops)
    inst.state = Installation.State.LEAVING
    inst.save()
    return inst


def past_the_hold(installation):
    Installation.objects.filter(pk=installation.pk).update(
        hold_until=timezone.localdate() - timedelta(days=1)
    )
    installation.refresh_from_db()


def test_only_a_leaving_installation_can_be_asked_for_removal(inst, ops):
    with pytest.raises(services.ProvisioningError, match="leaving first"):
        services.request_removal(inst, by=ops.user, code=ops.code(), reason="Customer has left us")


def test_the_person_who_asked_cannot_confirm(leaving, ops):
    removal = services.request_removal(
        leaving, by=ops.user, code=ops.code(), reason="Customer has left us"
    )
    past_the_hold(leaving)
    with pytest.raises(services.ProvisioningError, match="second person"):
        services.confirm_removal(removal, by=ops.user, code=ops.code())
    # And the database refuses it too, whatever the code path.
    with pytest.raises(IntegrityError), transaction.atomic():
        Removal.objects.filter(pk=removal.pk).update(confirmed_by=ops.user)


def test_nothing_is_confirmed_while_the_data_is_held(leaving, ops, make_staff):
    second = make_staff("operations")
    removal = services.request_removal(
        leaving, by=ops.user, code=ops.code(), reason="Customer has left us"
    )
    with pytest.raises(services.ProvisioningError, match="held until"):
        services.confirm_removal(removal, by=second.user, code=second.code())


def test_two_people_remove_an_installation_and_its_secrets_go(leaving, ops, make_staff):
    second = make_staff("operations")
    token = Secret.objects.get(installation=leaving, name="check_in_token").value()
    removal = services.request_removal(
        leaving, by=ops.user, code=ops.code(), reason="Customer has left us"
    )
    with pytest.raises(services.ProvisioningError, match="needs confirming"):
        services.removal_spec(removal, by=second.user, code=second.code())
    with pytest.raises(services.ProvisioningError, match="already has"):
        services.request_removal(leaving, by=ops.user, code=ops.code(), reason="Asked once more")
    past_the_hold(leaving)
    services.confirm_removal(removal, by=second.user, code=second.code())
    spec = services.removal_spec(removal, by=second.user, code=second.code())
    jsonschema.validate(spec, schema())
    assert "secrets" not in spec
    services.finish_removal(removal, by=second.user, code=second.code(), note="provision.py ran")
    leaving.refresh_from_db()
    assert leaving.state == Installation.State.REMOVED
    assert not Secret.objects.filter(installation=leaving).exists()
    assert not CheckInToken.objects.filter(installation=leaving).exists()
    assert Licence.objects.filter(installation=leaving).exists()  # the history stays
    resp = Client().post(
        "/api/check-in",
        data="{}",
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    assert resp.status_code == 401
    actions = list(StaffEvent.objects.values_list("action", flat=True))
    for action in ("removal.requested", "removal.confirmed", "removal.finished"):
        assert action in actions


def test_provision_py_needs_the_slug_typed_again_to_remove(leaving, ops, make_staff, tmp_path):
    provision = _load_provision()
    second = make_staff("operations")
    removal = services.request_removal(
        leaving, by=ops.user, code=ops.code(), reason="Customer has left us"
    )
    past_the_hold(leaving)
    services.confirm_removal(removal, by=second.user, code=second.code())
    spec = services.removal_spec(removal, by=second.user, code=second.code())
    with pytest.raises(provision.SpecError, match="--confirm kumasi-mart"):
        provision.remove_plan(spec, "wrong", tmp_path, tmp_path)
    assert provision.remove_plan(spec, "kumasi-mart", tmp_path, tmp_path)


def test_a_request_can_be_cancelled_and_another_made(leaving, ops):
    removal = services.request_removal(
        leaving, by=ops.user, code=ops.code(), reason="Customer has left us"
    )
    services.cancel_removal(removal, by=ops.user, reason="They came back")
    assert Removal.objects.get().state == Removal.State.CANCELLED
    services.request_removal(leaving, by=ops.user, code=ops.code(), reason="Left after all")


def test_the_removal_command_walks_through_with_two_people(leaving, ops, make_staff, monkeypatch):
    second = make_staff("operations")
    who = {}
    monkeypatch.setattr("getpass.getpass", lambda prompt: who["staff"].code())
    out = io.StringIO()
    who["staff"] = ops
    call_command(
        "removal", "request", "kumasi-mart", "--staff", ops.username,
        "--reason", "Customer has left us", stdout=out,
    )  # fmt: skip
    removal = Removal.objects.get()
    past_the_hold(leaving)
    with pytest.raises(CommandError, match="second person"):
        call_command("removal", "confirm", str(removal.pk), "--staff", ops.username, stdout=out)
    who["staff"] = second
    for action in ("confirm", "spec", "finish"):
        call_command("removal", action, str(removal.pk), "--staff", second.username, stdout=out)
    assert Removal.objects.get().state == Removal.State.DONE
    call_command("removal", "list", stdout=out)
    assert "done" in out.getvalue()
    with pytest.raises(CommandError, match="No removal request"):
        call_command("removal", "confirm", "x", "--staff", second.username, stdout=out)
