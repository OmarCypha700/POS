"""ADR-060: the shared cloud installed directly on Ubuntu by deploy/host.py, no Docker.
systemd, PostgreSQL, Caddy and apt can't run here, so a stand-in records the commands; the
files host.py writes, the release bundles it packs and checks, and the unpacking are real.
The first real run is on the staging server."""

import io
import json
import os
import secrets
import subprocess
import tarfile
import uuid
from pathlib import Path

import pytest

from .test_backup_script import _load
from .test_deploy_bundle import _env_file_values

host = _load("host")

SECRET_NAMES = host.SECRETS


def make_spec(**changes):
    spec = {
        "format": 1,
        "kind": "host",
        "issued_at": "2026-12-09T10:00:00Z",
        "issued_by": "ops1",
        "installation": {
            "id": str(uuid.uuid4()),
            "slug": "cloud",
            "domain": "pos.example.test",
            "deployment": "shared",
            "plan": "business",
            "version": "1.0.0",
        },
        "control_centre_url": "https://cc.example.test",
        "secrets": {
            **{name: secrets.token_urlsafe(48) for name in SECRET_NAMES},
            "check_in_token": "cci_" + secrets.token_urlsafe(32),
        },
    }
    for path, value in changes.items():
        target = spec
        *parents, last = path.split(".")
        for key in parents:
            target = target[key]
        target[last] = value
    return spec


@pytest.fixture
def where(tmp_path):
    return host.Settings(
        root=tmp_path / "srv",
        cron_dir=tmp_path / "cron",
        systemd_dir=tmp_path / "systemd",
        caddy_dir=tmp_path / "caddy",
    )


class FakeServer(host.HostRunner):
    """Records commands instead of running them. Switching the `current` link is played by
    a small file (symbolic links need extra rights on Windows); the API answers at once."""

    def __init__(self, hidden=(), fail_on=None, out=None):
        self.printed = []
        super().__init__(hidden, out=out or self.printed.append)
        self.commands, self.fail_on = [], fail_on

    def run_command(self, action):
        self.commands.append(action)
        argv = [str(a) for a in action.argv]
        if self.fail_on and self.fail_on in " ".join(argv):
            return subprocess.CompletedProcess(argv, 1, "", f"error from {self.fail_on}")
        if argv[:2] == ["mv", "-T"]:
            target = Path(argv[3])
            link = Path(argv[2])
            target.with_name("current.version").write_text(link.read_text(), encoding="utf-8")
        if argv[:2] == ["ln", "-sfn"]:
            Path(argv[3]).write_text(Path(argv[2]).name, encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0, "", "")

    def wait_local(self, action):
        self.commands.append(action)


@pytest.fixture(autouse=True)
def fake_link(monkeypatch):
    def current_version(root):
        path = Path(root) / "current.version"
        return path.read_text(encoding="utf-8") if path.is_file() else None

    monkeypatch.setattr(host, "current_version", current_version)


def commands(runner):
    return [
        " ".join(str(a) for a in c.argv) if hasattr(c, "argv") else c.describe()
        for c in runner.commands
    ]


def setup(spec, where, *, dry_run=False, **options):
    plan = host.setup_plan(spec, where, acme_email="ops@example.test", **options)
    runner = FakeServer(list(spec["secrets"].values()))
    ok = host.provision.execute(plan, dry_run=dry_run, runner=runner)
    return ok, runner


# ---- Jobs ------------------------------------------------------------------------------


def test_a_job_runs_as_the_service_user_with_only_the_settings_it_needs(tmp_path):
    argv = host.job(tmp_path, ["check_in"])
    assert argv[:5] == ["systemd-run", "--wait", "--pipe", "--quiet", "--collect"]
    assert "--uid=acpos" in argv and "--gid=acpos" in argv
    assert f"EnvironmentFile={tmp_path / 'config' / 'runtime.env'}" in argv
    assert not any("migrate.env" in a or "backup.env" in a for a in argv)
    assert "ProtectSystem=strict" in argv and "NoNewPrivileges=yes" in argv
    assert argv[-3:] == [
        str(tmp_path / "current" / "venv" / "bin" / "python"),
        "manage.py",
        "check_in",
    ]
    assert f"WorkingDirectory={tmp_path / 'current' / 'backend'}" in argv


# ---- Setup -----------------------------------------------------------------------------


def test_a_managed_command_can_use_the_moves_folder_and_removal_runs_as_the_owner(tmp_path):
    (tmp_path / "moves").mkdir()
    plain = host.manage_job(tmp_path, ["export_business", "x", "y"])
    assert f"ReadWritePaths={tmp_path / 'moves'}" in plain
    assert not any("migrate.env" in part for part in plain)

    owner = host.manage_job(tmp_path, ["remove_business", "x"], as_owner=True)
    files = [part for part in owner if part.startswith("EnvironmentFile=")]
    # The migration role's DATABASE_URL comes second, so it wins.
    assert [Path(f.split("=", 1)[1]).name for f in files] == ["runtime.env", "migrate.env"]
    with pytest.raises(host.SpecError, match="database's owner"):
        host.manage_job(tmp_path, ["migrate"], as_owner=True)


def test_a_commands_own_options_reach_it_as_typed(where, monkeypatch):
    monkeypatch.setattr(host, "current_version", lambda root: "1.0.0")
    ran = []

    def run(argv, **kwargs):
        ran.append(argv[argv.index("manage.py") + 1 :])
        return subprocess.CompletedProcess(argv, 0)

    typed = ["remove_business", "abc", "--confirm", "Kofi Stores", "--dry-run"]
    assert host.main(["manage", "--as-owner", *typed], where=where, run=run) == 0
    typed_delta = ["export_business", "abc", "/srv/x.zip", "--since", "/srv/y.zip"]
    assert host.main(["manage", *typed_delta], where=where, run=run) == 0
    assert ran == [typed, typed_delta]

    said = []
    code = host.main(
        ["manage", "--dry-run", "remove_business"], where=where, run=run, out=said.append
    )
    assert code != 0 and len(ran) == 2


def test_a_dry_run_shows_every_step_and_writes_nothing(where):
    spec = make_spec()
    ok, runner = setup(spec, where, dry_run=True)
    text = "\n".join(runner.printed)
    assert ok and runner.commands == []
    assert not where.root.exists() and not where.systemd_dir.exists()
    for words in (
        "PostgreSQL 18",
        "service user",
        "acpos_cloud",
        "settings",
        "Caddy",
        "nightly backup",
    ):
        assert words in text
    assert "(input hidden)" in text and "values hidden" in text
    for value in spec["secrets"].values():
        assert value not in text


def test_setup_writes_the_settings_service_and_caddy_and_runs_the_steps_in_order(where):
    spec = make_spec()
    ok, runner = setup(spec, where)
    assert ok, runner.printed
    config = where.root / "config"
    runtime = _env_file_values((config / "runtime.env").read_text(encoding="utf-8"))
    assert runtime["DEPLOYMENT_MODE"] == "shared" and runtime["ALLOWED_HOSTS"] == "pos.example.test"
    assert runtime["DATABASE_URL"].startswith("postgres://cloud_app:")
    assert runtime["DATABASE_URL"].endswith("@127.0.0.1:5432/acpos_cloud")
    assert "BACKUP_KEY" not in runtime  # the API never holds it
    migrate = _env_file_values((config / "migrate.env").read_text(encoding="utf-8"))
    assert migrate["DATABASE_URL"].startswith("postgres://cloud_migrate:")
    assert migrate["DB_RUNTIME_ROLE"] == "cloud_app"
    assert _env_file_values((config / "backup.env").read_text(encoding="utf-8")) == {
        "BACKUP_KEY": spec["secrets"]["backup_key"]
    }
    if os.name == "posix":
        for name in ("runtime.env", "migrate.env", "backup.env"):
            assert (config / name).stat().st_mode & 0o777 == 0o600
    described = json.loads((where.root / "host.json").read_text(encoding="utf-8"))
    assert described == {
        "slug": "cloud",
        "domain": "pos.example.test",
        "installation": spec["installation"]["id"],
        "python": "python3",
    }
    for value in spec["secrets"].values():
        assert value not in (where.root / "host.json").read_text()

    unit = (where.systemd_dir / "acpos.service").read_text(encoding="utf-8")
    assert "User=acpos" in unit and "GUNICORN_BIND=127.0.0.1:8000" in unit
    assert f"InaccessiblePaths={where.root}/config" in unit and "ProtectSystem=strict" in unit
    assert (where.caddy_dir / "sites" / "cloud.caddy").is_file()
    cron = (where.cron_dir / "acpos-cloud").read_text(encoding="utf-8")
    assert (
        "check_in" in cron
        and "host.py manage --root" in cron
        and "backup.py run cloud" in cron
        and "drill-due" in cron
    )

    order = ["apt-get update", "pgdg", "useradd", "install -d", "psql", "daemon-reload",
             "enable acpos.service", "caddy validate", "restart caddy"]  # fmt: skip
    done = commands(runner)
    positions = [next(i for i, c in enumerate(done) if word in c) for word in order]
    assert positions == sorted(positions)
    sql = next(c.input for c in runner.commands if "psql" in c.argv)
    assert 'CREATE DATABASE "acpos_cloud" OWNER "cloud_migrate"' in sql
    assert next(c for c in runner.commands if "psql" in c.argv).argv[:4] == [
        "runuser",
        "-u",
        "postgres",
        "--",
    ]
    for value in spec["secrets"].values():
        assert value not in "\n".join(runner.printed)


def test_setup_can_skip_the_packages_and_serve_the_update_feed(where):
    ok, runner = setup(
        make_spec(), where, packages=False, updates_domain="updates.pos.example.test"
    )
    assert ok and not any("apt-get" in c for c in commands(runner))
    feed = (where.caddy_dir / "sites" / "updates.caddy").read_text(encoding="utf-8")
    assert f"root * {where.root}/updates" in feed


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"installation.deployment": "dedicated"}, "Only the shared cloud"),
        ({"kind": "provision"}, "not a shared-cloud spec"),
        ({"secrets.backup_key": "short"}, "backup_key is too weak"),
        ({"secrets.check_in_token": "nope"}, "check_in_token"),
        ({"control_centre_url": "http://cc.example.test"}, "https"),
    ],
)
def test_a_wrong_spec_is_refused(where, change, message):
    with pytest.raises(host.SpecError, match=message):
        host.setup_plan(make_spec(**change), where, acme_email="ops@example.test")


def test_the_same_secret_twice_is_refused(where):
    spec = make_spec()
    spec["secrets"]["mfa_key"] = spec["secrets"]["secret_key"]
    with pytest.raises(host.SpecError, match="different"):
        host.setup_plan(spec, where, acme_email="ops@example.test")


# ---- Release bundles --------------------------------------------------------------------


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    files = {
        "backend/manage.py": "print('manage')\n",
        "backend/requirements.lock": "django==5.2 --hash=sha256:00\n",
        "backend/tests/test_x.py": "left out\n",
        "backend/db.sqlite3": "left out\n",
        "contracts/a.json": "{}\n",
        "deploy/host.py": "# host\n",
        "frontend/out/index.html": "<html></html>\n",
        "frontend/out/_next/static/app.js": "js\n",
    }
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8")
    return repo


def listed(repo, part):
    return [p.relative_to(repo).as_posix() for p in (repo / part).rglob("*") if p.is_file()]


def bundle(repo, tmp_path, version="1.0.0"):
    target, _ = host.make_bundle(repo, version, tmp_path / "dist", list_files=listed)
    return target


def test_a_bundle_holds_the_release_and_a_manifest_of_every_file(repo, tmp_path):
    manifest = host.read_bundle(bundle(repo, tmp_path))
    assert manifest["version"] == "1.0.0"
    assert set(manifest["files"]) == {
        "backend/manage.py", "backend/requirements.lock", "backend/VERSION", "contracts/a.json",
        "deploy/host.py", "frontend/index.html", "frontend/_next/static/app.js",
    }  # fmt: skip


def test_a_bundle_needs_a_built_web_app_and_a_version(repo, tmp_path):
    with pytest.raises(host.BundleError, match="version"):
        host.make_bundle(repo, "latest", tmp_path, list_files=listed)
    (repo / "frontend" / "out" / "index.html").unlink()
    with pytest.raises(host.BundleError, match="isn't built"):
        host.make_bundle(repo, "1.0.0", tmp_path, list_files=listed)


def _rewrite(path, entries):
    """A bundle with the given (name, data, type) entries, keeping the original manifest."""
    with tarfile.open(path, "r:gz") as tar:
        manifest = tar.extractfile("manifest.json").read()
    with tarfile.open(path, "w:gz") as tar:
        for name, data, kind in [("manifest.json", manifest, tarfile.REGTYPE), *entries]:
            info = tarfile.TarInfo(name)
            info.type = kind
            if kind == tarfile.SYMTYPE:
                info.linkname = "/etc/passwd"
                tar.addfile(info)
            else:
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))


@pytest.mark.parametrize(
    ("entries", "message"),
    [
        ([("backend/manage.py", b"changed", tarfile.REGTYPE)], "doesn't match its manifest"),
        ([("../evil.py", b"x", tarfile.REGTYPE)], "Refused entry"),
        ([("/etc/cron.d/evil", b"x", tarfile.REGTYPE)], "Refused entry"),
        ([("backend/link", b"", tarfile.SYMTYPE)], "Refused entry"),
    ],
)
def test_a_changed_or_dangerous_bundle_is_refused(repo, tmp_path, entries, message):
    path = bundle(repo, tmp_path)
    _rewrite(path, entries)
    with pytest.raises(host.BundleError, match=message):
        host.read_bundle(path)


def test_a_file_that_is_not_a_bundle_is_refused(tmp_path):
    (tmp_path / "x.tar.gz").write_bytes(b"not a tar file")
    with pytest.raises(host.BundleError, match="Can't open"):
        host.read_bundle(tmp_path / "x.tar.gz")


# ---- Releases and rollback --------------------------------------------------------------


@pytest.fixture
def server(where):
    ok, _ = setup(make_spec(), where, packages=False)
    assert ok
    return where


def release(server, repo, tmp_path, version, **fake):
    plan, _ = host.release_plan(bundle(repo, tmp_path, version), server)
    runner = FakeServer(**fake)
    ok = host.provision.execute(plan, dry_run=False, runner=runner)
    return ok, runner


def test_a_release_is_unpacked_installed_migrated_then_switched(server, repo, tmp_path):
    ok, runner = release(server, repo, tmp_path, "1.0.0")
    assert ok, runner.printed
    target = server.root / "releases" / "1.0.0"
    assert (target / "backend" / "manage.py").is_file() and (
        target / "frontend" / "index.html"
    ).is_file()
    assert (target / "backend" / "VERSION").read_text() == "1.0.0\n"
    assert (target / ".complete").is_file()
    done = commands(runner)
    order = ["-m venv", "--require-hashes", "compileall", "chown", "migrate --noinput",
             "ln -sfn", "mv -T", "restart acpos.service", "readyz"]  # fmt: skip
    positions = [next(i for i, c in enumerate(done) if word in c) for word in order]
    assert positions == sorted(positions)
    migrate = next(c for c in runner.commands if "migrate" in getattr(c, "argv", []))
    assert any(str(a).endswith("migrate.env") for a in migrate.argv)
    assert host.current_version(server.root) == "1.0.0"
    assert host.history(server.root) == ["1.0.0"]


def test_only_the_last_three_releases_are_kept(server, repo, tmp_path):
    for version in ("1.0.0", "1.0.1", "1.0.2", "1.0.3"):
        assert release(server, repo, tmp_path, version)[0]
    kept = sorted(p.name for p in (server.root / "releases").iterdir() if p.is_dir())
    assert kept == ["1.0.1", "1.0.2", "1.0.3"]


def test_a_failed_migration_leaves_the_running_release_alone(server, repo, tmp_path):
    release(server, repo, tmp_path, "1.0.0")
    ok, runner = release(server, repo, tmp_path, "1.0.1", fail_on="migrate --noinput")
    assert not ok and "FAILED" in "\n".join(runner.printed)
    assert host.current_version(server.root) == "1.0.0"
    # Trying again skips the finished unpacking and installing.
    plan, _ = host.release_plan(bundle(repo, tmp_path, "1.0.1"), server)
    assert [s.title for s in plan][0].startswith("Update the database")


def test_the_release_in_use_is_not_released_again(server, repo, tmp_path):
    release(server, repo, tmp_path, "1.0.0")
    with pytest.raises(host.SpecError, match="already in use"):
        host.release_plan(bundle(repo, tmp_path, "1.0.0"), server)


def test_rollback_goes_back_one_release_or_to_a_named_one(server, repo, tmp_path):
    for version in ("1.0.0", "1.0.1", "1.0.2"):
        release(server, repo, tmp_path, version)
    plan, to = host.rollback_plan(server)
    assert to == "1.0.1"
    runner = FakeServer()
    assert host.provision.execute(plan, dry_run=False, runner=runner)
    assert host.current_version(server.root) == "1.0.1"
    assert "migrate" not in " ".join(commands(runner))  # database changes aren't undone
    assert host.rollback_plan(server, to="1.0.2")[1] == "1.0.2"
    with pytest.raises(host.SpecError, match="isn't a complete release"):
        host.rollback_plan(server, to="0.9.0")


def test_with_one_release_there_is_nothing_to_go_back_to(server, repo, tmp_path):
    release(server, repo, tmp_path, "1.0.0")
    with pytest.raises(host.SpecError, match="no earlier release"):
        host.rollback_plan(server)


def test_status_says_what_runs_and_how_the_backups_are(server, repo, tmp_path):
    release(server, repo, tmp_path, "1.0.0")
    status = server.root / "backups" / "cloud" / "status" / "status.json"
    status.parent.mkdir(parents=True)  # made by `install -d` on the server
    status.write_text(
        json.dumps(
            {
                "last_backup_at": "2026-12-09T01:40:00+00:00",
                "last_drill_at": "2026-12-01T04:10:00+00:00",
                "last_drill_ok": True,
            }
        )
    )
    text = "\n".join(host.status_lines(server.root))
    assert "In use: 1.0.0" in text and "release 1.0.0 (in use)" in text
    assert "Last backup: 2026-12-09T01:40" in text and "(passed)" in text


# ---- The command line ---------------------------------------------------------------------


def test_the_command_line_refuses_before_changing_anything(where, tmp_path):
    printed = []
    assert (
        host.main(["release", str(tmp_path / "missing.tar.gz")], out=printed.append, where=where)
        == 2
    )
    assert "isn't set up yet" in printed[-1]
    assert host.main(["manage", "check_in"], out=printed.append, where=where) == 2
    assert host.main(["setup", "-"], out=printed.append, where=where) == 2
    assert "--acme-email" in printed[-1]


def test_setup_from_the_command_line_as_a_dry_run(where):
    spec = make_spec()
    printed = []
    code = host.main(
        ["setup", "-", "--acme-email", "ops@example.test", "--dry-run"],
        stdin=io.StringIO(json.dumps(spec)), out=printed.append, where=where,
        runner_class=FakeServer,
    )  # fmt: skip
    assert code == 0
    assert not where.root.exists()
