"""The shared cloud's spec for deploy/host.py (ADR-060): the vault's secrets, no licence, no
owner, and the attention list now watching its backups."""

import importlib.util
import io
import json
from pathlib import Path

import jsonschema
import pytest
from django.conf import settings
from django.core.management import call_command

from cc.licensing import services as licensing
from cc.licensing.models import Licence
from cc.provisioning import services
from cc.registry.models import Customer, Installation, Vps
from cc.vault.models import Secret

REPO = Path(settings.BASE_DIR).parent


def _load_host():
    spec = importlib.util.spec_from_file_location("acpos_host", REPO / "deploy/host.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def schema():
    path = Path(settings.CONTRACTS_DIR) / "control-centre" / "host.v1.schema.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def cloud(db):
    vps = Vps.objects.create(
        name="cloud-1", ipv4="203.0.113.20", cpus=4, memory_mb=8192, disk_gb=160
    )
    return Installation.objects.create(
        customer=Customer.objects.create(name="Alfa Calix shared cloud"),
        slug="cloud",
        domain="pos.example.com",
        deployment="shared",
        vps=vps,
        plan="business",
        version="1.0.0",
    )


@pytest.fixture
def ops(make_staff):
    return make_staff("operations")


def spec_for(installation, staff):
    return services.host_spec(installation, by=staff.user, code=staff.code())


def test_the_spec_matches_the_contract_and_holds_the_vaults_secrets(cloud, ops):
    spec = spec_for(cloud, ops)
    jsonschema.validate(spec, schema())
    assert spec["kind"] == "host" and spec["installation"]["deployment"] == "shared"
    assert "licence" not in spec and "owner" not in spec
    stored = {s.name: s.value() for s in Secret.objects.filter(installation=cloud)}
    assert stored["backup_passphrase"] == spec["secrets"]["backup_key"]
    assert Secret.Name.OWNER_FIRST_PASSWORD not in stored  # businesses sign up themselves
    assert licensing.installation_for(spec["secrets"]["check_in_token"]) == cloud
    assert not Licence.objects.filter(installation=cloud).exists()
    # Running it again hands over the same secrets.
    assert spec_for(cloud, ops)["secrets"] == spec["secrets"]


def test_a_dedicated_installation_is_refused(cloud, ops):
    cloud.deployment = "dedicated"
    cloud.save()
    with pytest.raises(services.ProvisioningError, match="use provisioning_spec"):
        spec_for(cloud, ops)


def test_it_needs_a_fresh_code(cloud, ops):
    with pytest.raises(services.ProvisioningError, match="code"):
        services.host_spec(cloud, by=ops.user, code="000000")
    assert not Secret.objects.filter(installation=cloud).exists()


def test_host_py_accepts_it_and_its_dry_run_shows_no_secret(cloud, ops, tmp_path):
    host = _load_host()
    spec = spec_for(cloud, ops)
    where = host.Settings(
        root=tmp_path / "srv", cron_dir=tmp_path / "cron",
        systemd_dir=tmp_path / "systemd", caddy_dir=tmp_path / "caddy",
    )  # fmt: skip
    printed = []
    plan = host.setup_plan(spec, where, acme_email="ops@example.test")
    assert host.provision.execute(
        plan,
        dry_run=True,
        runner=host.HostRunner(list(spec["secrets"].values()), out=printed.append),
    )
    text = "\n".join(printed)
    assert "acpos_cloud" in text and "Dry run" in text
    for value in spec["secrets"].values():
        assert value not in text
    assert not (tmp_path / "srv").exists()


def test_the_command_prints_the_spec_after_asking_for_the_code(cloud, ops, monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt: ops.code())
    out = io.StringIO()
    call_command("host_spec", "cloud", "--staff", ops.username, stdout=out)
    jsonschema.validate(json.loads(out.getvalue()), schema())


def test_the_shared_cloud_must_report_its_backups_and_restore_checks(cloud):
    cloud.state = Installation.State.ACTIVE
    cloud.save()
    licensing.new_token(cloud, by="test")
    assert [p for _, p in licensing.attention()] == ["has never checked in"]
    cloud.check_ins.create(
        version="1.0.0",
        health="ok",
        backup_age_hours=None,
        licence_state="off",
        devices=3,
        businesses=40,
    )
    assert [p for _, p in licensing.attention()] == [
        "reports no backup",
        "no restore check in the last quarter",
    ]
    assert Installation.Deployment.SHARED in licensing.HOSTED
