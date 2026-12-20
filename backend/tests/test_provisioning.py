"""Step 8.5 (doc 24 §5.4, ADR-058): provisioning one dedicated customer on a VPS.

deploy/provision.py runs docker and psql on the VPS, which this PC can't do. These tests run
its plans with a stand-in for those commands and check what it would write and run, and that
no secret is ever printed. `setup_dedicated` (the POS side) runs for real. The first real run
is on the staging VPS."""

import importlib.util
import io
import json
import os
import secrets
import subprocess
import uuid

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from rest_framework.test import APIClient

from apps.organisations.models import Organisation, Tenant
from apps.platform_core.context import tenant_context
from apps.subscriptions.models import TenantSubscription

from .test_deploy_bundle import DEPLOY, _env_file_values


def _load_provision():
    spec = importlib.util.spec_from_file_location("acpos_provision", DEPLOY / "provision.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


provision = _load_provision()
# An example first password in the control centre's format (cc.provisioning.services).
FIRST_PASSWORD = "kmnpq-rstuv-wxyz2-34567"


def make_spec(**changes):
    spec = {
        "format": 1,
        "kind": "provision",
        "issued_at": "2026-12-08T10:00:00Z",
        "issued_by": "ops1",
        "installation": {
            "id": str(uuid.uuid4()),
            "slug": "kumasi-mart",
            "domain": "kumasi-mart.pos.example.test",
            "deployment": "dedicated",
            "plan": "business",
            "version": "1.4.0",
        },
        "backend_image": "registry.example.test/acpos-backend:1.4.0",
        "control_centre_url": "https://cc.example.test",
        "owner": {
            "business": "Kumasi Mart",
            "name": "Ama Mensah",
            "email": "owner@example.test",
            "phone": "",
        },
        "secrets": {
            **{
                name: secrets.token_urlsafe(48)
                for name in (
                    "secret_key",
                    "mfa_key",
                    "payments_key",
                    "db_migrate_password",
                    "db_runtime_password",
                    "backup_key",
                )
            },
            "check_in_token": "cci_" + secrets.token_urlsafe(32),
            "owner_first_password": FIRST_PASSWORD,
        },
        "licence": None,
    }
    for path, value in changes.items():
        target = spec
        *parents, last = path.split(".")
        for key in parents:
            target = target[key]
        target[last] = value
    return spec


class FakeDocker(provision.Runner):
    """Records commands instead of running them; the site answers at once."""

    def __init__(self, hidden=(), out=None, fail_on=None, stderr=""):
        self.printed = []
        super().__init__(hidden, out=self.printed.append)
        self.commands, self.fail_on, self.stderr = [], fail_on, stderr

    def run_command(self, action):
        self.commands.append(action)
        text = " ".join(action.argv)
        if self.fail_on and self.fail_on in text:
            return subprocess.CompletedProcess(action.argv, 1, "", self.stderr)
        return subprocess.CompletedProcess(action.argv, 0, "", "")

    def fetch(self, url):
        return 200


def run(spec, tmp_path, *, action="apply", dry_run=False, confirm=None, **fake):
    root, cron = tmp_path / "srv", tmp_path / "cron"
    if action == "apply":
        plan = provision.apply_plan(spec, root, cron)
    else:
        plan = provision.remove_plan(spec, confirm, root, cron)
    runner = FakeDocker(list(spec.get("secrets", {}).values()), **fake)
    ok = provision.execute(plan, dry_run=dry_run, runner=runner)
    return ok, runner, root, cron


def test_a_dry_run_shows_every_step_and_writes_nothing(tmp_path):
    spec = make_spec()
    ok, runner, root, cron = run(spec, tmp_path, dry_run=True)
    text = "\n".join(runner.printed)
    assert ok and runner.commands == []
    assert not root.exists() and not cron.exists()
    for words in ("Create the database", "Migrate", "Create the business", "HTTPS", "daily"):
        assert words in text
    assert "(input hidden)" in text and "values hidden" in text
    for value in spec["secrets"].values():
        assert value not in text


def test_the_command_line_dry_run_reads_the_spec_from_standard_input(tmp_path, capsys):
    stdin = io.StringIO(json.dumps(make_spec()))
    args = ["apply", "--dry-run", "--root", str(tmp_path), "--cron-dir", str(tmp_path), "-"]
    assert provision.main(args, stdin=stdin) == 0
    assert "Dry run: nothing was written or run." in capsys.readouterr().out


def test_apply_writes_the_customers_files_and_runs_the_steps_in_order(tmp_path):
    spec = make_spec()
    ok, runner, root, cron = run(spec, tmp_path)
    assert ok, runner.printed
    folder = root / "customers" / "kumasi-mart"
    runtime = _env_file_values((folder / "runtime.env").read_text(encoding="utf-8"))
    pw = spec["secrets"]["db_runtime_password"]
    assert (
        runtime["DATABASE_URL"]
        == f"postgres://kumasi_mart_app:{pw}@postgres:5432/acpos_kumasi_mart"
    )
    assert runtime["CONTROL_CENTRE_TOKEN"] == spec["secrets"]["check_in_token"]
    assert runtime["INSTALLATION_ID"] == spec["installation"]["id"]
    migrate = _env_file_values((folder / "migrate.env").read_text(encoding="utf-8"))
    assert migrate["DB_RUNTIME_ROLE"] == "kumasi_mart_app"
    assert migrate["DATABASE_URL"].startswith("postgres://kumasi_mart_migrate:")
    assert (root / "proxy/sites/kumasi-mart.caddy").is_file()
    cron_text = (cron / "acpos-kumasi-mart").read_text(encoding="utf-8")
    assert "check_in" in cron_text and "backup.py run kumasi-mart" in cron_text
    assert "drill-due" in (cron / "acpos-backup-drills").read_text(encoding="utf-8")
    backup_env = _env_file_values((folder / "backup.env").read_text(encoding="utf-8"))
    assert backup_env == {"BACKUP_KEY": spec["secrets"]["backup_key"]}
    assert "BACKUP_KEY" not in runtime  # the running app never holds it
    if os.name == "posix":
        assert (folder / "runtime.env").stat().st_mode & 0o777 == 0o600
        assert (folder / "migrate.env").stat().st_mode & 0o777 == 0o600
        assert (folder / "backup.env").stat().st_mode & 0o777 == 0o600

    texts = [" ".join(c.argv) for c in runner.commands]
    order = [
        "install -d",
        "network create",
        "psql",
        "pull",
        "migrate",
        "setup_dedicated",
        "up -d",
        "reload",
        "backup.py run",
        "backup.py drill",
        "check_in",
    ]
    positions = [next(i for i, t in enumerate(texts) if word in t) for word in order]
    assert positions == sorted(positions)
    sql = next(c.input for c in runner.commands if "psql" in c.argv)
    assert 'REVOKE ALL ON DATABASE "acpos_kumasi_mart" FROM PUBLIC' in sql
    assert 'CREATE DATABASE "acpos_kumasi_mart" OWNER "kumasi_mart_migrate"' in sql
    setup = next(c for c in runner.commands if "setup_dedicated" in c.argv)
    assert json.loads(setup.input)["password"] == FIRST_PASSWORD
    assert FIRST_PASSWORD not in " ".join(setup.argv)  # never on a command line
    for value in spec["secrets"].values():
        assert value not in "\n".join(runner.printed)


def test_running_apply_again_changes_nothing(tmp_path):
    spec = make_spec()
    run(spec, tmp_path)
    folder = tmp_path / "srv" / "customers" / "kumasi-mart"
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    ok, _, _, _ = run(spec, tmp_path, stderr="network with name acpos_kumasi-mart already exists")
    assert ok
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before


def test_already_done_is_not_a_failure(tmp_path):
    ok, runner, _, _ = run(
        make_spec(),
        tmp_path,
        fail_on="network create",
        stderr="Error response from daemon: network with name acpos_kumasi-mart already exists",
    )
    assert ok, runner.printed


def test_a_failure_stops_and_never_prints_a_secret(tmp_path):
    spec = make_spec()
    leaked = f"ERROR: syntax error at PASSWORD '{spec['secrets']['db_migrate_password']}'"
    ok, runner, _, _ = run(spec, tmp_path, fail_on="psql", stderr=leaked)
    text = "\n".join(runner.printed)
    assert not ok and "FAILED" in text and "[hidden]" in text
    assert spec["secrets"]["db_migrate_password"] not in text
    assert not any("pull" in c.argv for c in runner.commands)  # it stopped there


@pytest.mark.parametrize(
    "path, value, message",
    [
        ("kind", "remove", "not a provisioning spec"),
        ("installation.deployment", "shared", "Only dedicated"),
        ("installation.slug", "Bad Slug", "slug"),
        ("installation.id", "not-a-uuid", "UUID"),
        ("control_centre_url", "http://cc.example.test", "https"),
        ("secrets.mfa_key", "short", "mfa_key"),
        ("secrets.owner_first_password", "short", "owner_first_password"),
        ("owner.email", "", "email or phone"),
        ("backend_image", "no-tag", "backend image"),
    ],
)
def test_a_bad_spec_is_refused_before_anything_happens(tmp_path, capsys, path, value, message):
    stdin = io.StringIO(json.dumps(make_spec(**{path: value})))
    assert provision.main(["apply", "--root", str(tmp_path), "-"], stdin=stdin) == 2
    assert message in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def remove_spec(slug="kumasi-mart"):
    return {
        "format": 1,
        "kind": "remove",
        "issued_at": "2026-12-08T10:00:00Z",
        "issued_by": "ops2",
        "removal_id": 1,
        "installation": {"id": str(uuid.uuid4()), "slug": slug, "domain": f"{slug}.example.test"},
    }


def test_remove_needs_the_slug_typed_again(tmp_path):
    with pytest.raises(provision.SpecError, match="--confirm kumasi-mart"):
        provision.remove_plan(remove_spec(), None, tmp_path, tmp_path)
    with pytest.raises(provision.SpecError, match="not a removal spec"):
        provision.remove_plan(make_spec(), "kumasi-mart", tmp_path, tmp_path)


def test_remove_takes_away_what_apply_made(tmp_path):
    run(make_spec(), tmp_path)
    ok, runner, root, cron = run(remove_spec(), tmp_path, action="remove", confirm="kumasi-mart")
    assert ok, runner.printed
    assert not (root / "customers" / "kumasi-mart").exists()
    assert not (root / "proxy/sites/kumasi-mart.caddy").exists()
    assert not (cron / "acpos-kumasi-mart").exists()
    sql = next(c.input for c in runner.commands if "psql" in c.argv)
    assert 'DROP DATABASE IF EXISTS "acpos_kumasi_mart" WITH (FORCE)' in sql
    purge = next(c for c in runner.commands if "purge" in c.argv)
    assert purge.argv[-4:-2] == ["--confirm", "kumasi-mart"]
    # Running it again after a partial removal goes through.
    ok, runner, _, _ = run(remove_spec(), tmp_path, action="remove", confirm="kumasi-mart")
    assert ok, runner.printed


# ---- The POS side: setup_dedicated ------------------------------------------------------


def setup_dedicated(data):
    out = io.StringIO()
    stdin = io.StringIO(json.dumps(data))
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("sys.stdin", stdin)
        call_command("setup_dedicated", "-", stdout=out)
    return out.getvalue()


def owner_details(**changes):
    return {
        "business": "Kumasi Mart",
        "owner": "Ama Mensah",
        "email": "owner@example.test",
        "phone": "",
        "plan": "business",
        "password": FIRST_PASSWORD,
        "licence": None,
        **changes,
    }


@pytest.mark.django_db
@override_settings(DEPLOYMENT_MODE="dedicated", SIGNUP_OPEN=False, SIGNUP_FIRST_BUSINESS=False)
def test_setup_dedicated_makes_the_one_business_and_its_owner_once():
    out = setup_dedicated(owner_details())
    assert FIRST_PASSWORD not in out
    tenant = Tenant.objects.get()
    assert tenant.name == "Kumasi Mart"
    with tenant_context(tenant.id):
        assert TenantSubscription.objects.get().plan.code == "business"
    login = APIClient().post(
        "/api/v1/auth/login",
        {
            "identifier": "owner@example.test",
            "password": FIRST_PASSWORD,
            "device": {"installation_id": str(uuid.uuid4()), "platform": "pwa"},
        },
        format="json",
    )
    assert login.status_code == 200, login.json()
    # Provisioning again leaves it alone.
    assert "Already set up" in setup_dedicated(owner_details(business="Another"))
    assert Tenant.objects.count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize(
    "data, message",
    [
        (owner_details(email="", phone=""), "email or a phone"),
        (owner_details(password=""), "password is missing"),
        ({**owner_details(), "extra": 1}, "only"),
        (owner_details(plan="gold"), "Unknown plan"),
        (owner_details(business_type="bar"), "Unknown business type"),
    ],
)
@override_settings(DEPLOYMENT_MODE="dedicated")
def test_setup_dedicated_refuses_incomplete_details(data, message):
    with pytest.raises(CommandError, match=message):
        setup_dedicated(data)
    assert not Tenant.objects.exists()


@pytest.mark.django_db
@override_settings(DEPLOYMENT_MODE="dedicated", SIGNUP_OPEN=False, SIGNUP_FIRST_BUSINESS=False)
def test_setup_dedicated_takes_a_business_type():
    setup_dedicated(owner_details(business_type="pharmacy"))
    with tenant_context(Tenant.objects.get().id):
        organisation = Organisation.objects.get()
        assert organisation.business_type == "pharmacy"
        assert organisation.modules == {"credit": False, "pricing": False, "batches": True}


@pytest.mark.django_db
@override_settings(DEPLOYMENT_MODE="shared")
def test_setup_dedicated_is_only_for_dedicated_installations():
    with pytest.raises(CommandError, match="Only for a dedicated"):
        setup_dedicated(owner_details())
