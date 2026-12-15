"""Step 8.1 (doc 24, ADR-055): the production settings, the package lock and the hosting
bundle in deploy/. Containers can't run on this PC, so this checks everything up to that
point; the first real run is on the staging VPS (step 8.5)."""

import importlib.util
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import pytest
import yaml

BACKEND = Path(__file__).resolve().parent.parent
REPO = BACKEND.parent
DEPLOY = REPO / "deploy"


def _load_render():
    spec = importlib.util.spec_from_file_location("acpos_deploy_render", DEPLOY / "render.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


render = _load_render()


def _secrets():
    return {k: secrets.token_urlsafe(48) for k in ("secret_key", "mfa_key", "payments_key")}


def _customer(**overrides):
    values = {
        "slug": "kumasi-mart",
        "domain": "kumasi-mart.pos.example.test",
        "backend_image": "registry.example.test/acpos-backend:0.8.1",
        "frontend_version": "0.8.1",
    }
    return {**values, **overrides}


def _env_file_values(text):
    pairs = {}
    for line in text.splitlines():
        if line and not line.startswith("#"):
            key, value = line.split("=", 1)
            pairs[key] = value
    return pairs


def _run_production(env_values, *args):
    """manage.py with the production settings in a clean process."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("DJANGO_", "ACPOS_", "DATABASE_", "POSTGRES_"))
    }
    env.update(env_values)
    env["DJANGO_SETTINGS_MODULE"] = "config.settings.production"
    return subprocess.run(  # noqa: S603  fixed arguments, our own manage.py
        [sys.executable, "manage.py", *args],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def _runtime_env(**overrides):
    text = render.customer_env(
        slug="kumasi-mart",
        domain="kumasi-mart.pos.example.test",
        deployment_mode="dedicated",
        installation_id="inst-0001",
        secrets=_secrets(),
        database_url="postgres://acpos_kumasi_mart_app:pw-only-for-tests@postgres:5432/acpos_kumasi_mart",
        control_centre_url="https://cc.example.test",
        check_in_token="cci_" + "t" * 43,
    )
    values = _env_file_values(text)
    # The cache folder is /tmp/... in the container; an absolute path that exists here.
    values["CACHE_DIR"] = str(BACKEND / ".pytest_cache" / "acpos-cache")
    values.update(overrides)
    return values


# ---------------------------------------------------------------- production settings


def test_production_settings_pass_the_deploy_checks_with_no_warnings():
    result = _run_production(_runtime_env(), "check", "--deploy", "--fail-level", "WARNING")
    assert result.returncode == 0, result.stderr + result.stdout
    assert "no issues" in result.stdout


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"SECRET_KEY": "short"}, "SECRET_KEY is too short"),
        ({"SECRET_KEY": "a" * 60}, "SECRET_KEY is too short or too simple"),
        ({"PAYMENTS_KEY": "short"}, "PAYMENTS_KEY must be at least 32"),
        ({"PAYMENTS_KEY": ""}, "PAYMENTS_KEY must be set"),
        ({"DATABASE_URL": "sqlite:///x.sqlite3"}, "needs PostgreSQL"),
        ({"DEPLOYMENT_MODE": "local"}, "DEPLOYMENT_MODE must be"),
        ({"ALLOWED_HOSTS": ""}, "ALLOWED_HOSTS must be set"),
        ({"INSTALLATION_ID": ""}, "INSTALLATION_ID must be set"),
    ],
)
def test_production_settings_refuse_to_start_when_unsafe(override, message):
    result = _run_production(_runtime_env(**override), "check")
    assert result.returncode != 0
    assert message in result.stderr


def test_production_never_uses_the_pretend_provider_and_keeps_live_payments_off():
    script = (
        "from django.conf import settings as s;"
        "print(s.PAYMENTS_FAKE_PROVIDER, s.PAYMENTS_LIVE_ALLOWED, s.DEBUG, s.SIGNUP_OPEN,"
        " s.SIGNUP_FIRST_BUSINESS, s.SECURE_SSL_REDIRECT)"
    )
    result = _run_production(
        _runtime_env(PAYMENTS_FAKE_PROVIDER="1", DEBUG="1"), "shell", "-c", script
    )
    assert result.returncode == 0, result.stderr
    # Dedicated: no sign-up screen at all; the business comes from provisioning (8.5).
    assert result.stdout.splitlines()[-1].split() == ["False"] * 5 + ["True"]


def test_the_shared_cloud_keeps_sign_up_open():
    result = _run_production(
        _runtime_env(DEPLOYMENT_MODE="shared"),
        "shell",
        "-c",
        "from django.conf import settings as s; print(s.SIGNUP_OPEN)",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1] == "True"


# ---------------------------------------------------------------- the package lock

_LOCK_LINE = re.compile(r"^([a-z0-9][a-z0-9._-]*)==([^\s;\\]+)")


def _lock():
    pins, current = {}, None
    for line in (BACKEND / "requirements.lock").read_text(encoding="utf-8").splitlines():
        match = _LOCK_LINE.match(line)
        if match:
            current = match.group(1)
            pins[current] = {"version": match.group(2), "hashes": 0}
        elif line.strip().startswith("--hash=sha256:") and current:
            pins[current]["hashes"] += 1
    return pins


def _normal(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def test_every_locked_package_is_pinned_with_checksums():
    pins = _lock()
    assert len(pins) >= 25
    assert all(p["hashes"] >= 1 for p in pins.values()), [
        n for n, p in pins.items() if not p["hashes"]
    ]
    assert pins["gunicorn"]["version"] == "27.0.1"
    assert "tzdata" not in pins  # Windows-only dependency of psycopg; not on Linux


def test_the_lock_covers_requirements_txt():
    pins = _lock()
    for line in (BACKEND / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name = _normal(re.split(r"[<>=!~;\[ ]", line, maxsplit=1)[0])
        assert name in pins, f"{name} is in requirements.txt but not in requirements.lock"


def test_the_image_installs_what_the_tests_run_on():
    """A package upgraded here must be re-locked (`python deploy_lock.py`), or the image
    would run something the tests never saw."""
    drift = {}
    for name, pin in _lock().items():
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue  # Linux-only (gunicorn)
        if installed != pin["version"]:
            drift[name] = (installed, pin["version"])
    assert not drift, f"installed vs locked: {drift}; run `python deploy_lock.py`"


# ---------------------------------------------------------------- image


def test_the_backend_image_is_pinned_locked_and_not_root():
    dockerfile = (DEPLOY / "images" / "backend" / "Dockerfile").read_text(encoding="utf-8")
    versions = render.versions()
    assert f"ARG PYTHON_IMAGE={versions['python_image']}" in dockerfile
    assert "pip install --require-hashes" in dockerfile
    assert "requirements.lock" in dockerfile
    assert re.search(r"^USER acpos$", dockerfile, re.M)
    assert "config.settings.production" in dockerfile
    for copied in re.findall(r"deploy/images/backend/(\S+\.py)", dockerfile):
        assert (DEPLOY / "images" / "backend" / copied).is_file()


def test_secrets_and_local_data_never_go_into_the_image():
    ignore = (DEPLOY / "images" / "backend" / "Dockerfile.dockerignore").read_text("utf-8")
    lines = {line.strip() for line in ignore.splitlines()}
    assert "*" in lines  # everything is left out unless listed
    for needed in ("backend/.env", "backend/.venv/", "backend/*.sqlite3*", "**/*.key"):
        assert needed in lines


def test_the_health_check_sends_the_allowed_host(monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "acpos_healthcheck", DEPLOY / "images" / "backend" / "healthcheck.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    seen = {}

    class FakeConnection:
        def __init__(self, host, port, timeout):
            seen["target"] = (host, port)

        def request(self, method, path, headers):
            seen.update(method=method, path=path, host=headers["Host"])

        def getresponse(self):
            return type("R", (), {"status": 200})()

    monkeypatch.setattr(module.http.client, "HTTPConnection", FakeConnection)
    monkeypatch.setenv("ALLOWED_HOSTS", "kumasi-mart.pos.example.test,other.example.test")
    assert module.main() == 0
    assert seen == {
        "target": ("127.0.0.1", 8000),
        "method": "GET",
        "path": "/readyz",
        "host": "kumasi-mart.pos.example.test",
    }


# ---------------------------------------------------------------- templates


def test_image_versions_are_exact():
    for name, image in render.versions().items():
        assert re.match(r"^[a-z0-9/._-]+:\d+\.\d+(\.\d+)?(-[a-z0-9]+)*$", image), (name, image)
        assert ":latest" not in image


def test_a_customer_stack_renders_isolated_and_limited():
    files = render.customer_files(**_customer())
    compose = yaml.safe_load(files["customers/kumasi-mart/compose.yml"])
    backend = compose["services"]["backend"]
    assert compose["name"] == "acpos-kumasi-mart"
    assert backend["image"] == "registry.example.test/acpos-backend:0.8.1"
    assert backend["cpus"] == 1.0 and backend["mem_limit"] == "768m"
    assert backend["pids_limit"] == 256
    assert backend["read_only"] is True and backend["cap_drop"] == ["ALL"]
    assert backend["user"] == "10001:10001"
    assert "ports" not in backend  # only Caddy reaches it
    assert backend["environment"]["DJANGO_SETTINGS_MODULE"] == "config.settings.production"
    # Its own network, shared only with Caddy and PostgreSQL.
    assert compose["networks"]["edge"] == {"external": True, "name": "acpos_kumasi-mart"}
    assert backend["networks"]["edge"]["aliases"] == ["acpos-kumasi-mart-backend"]
    # The migration role's settings reach only the one-off migrate job.
    assert backend["env_file"] == ["runtime.env"]
    migrate = compose["services"]["migrate"]
    assert migrate["env_file"] == ["runtime.env", "migrate.env"]
    assert migrate["profiles"] == ["jobs"]

    site = files["proxy/sites/kumasi-mart.caddy"]
    assert site.startswith("# kumasi-mart:")
    assert "kumasi-mart.pos.example.test {" in site
    assert "reverse_proxy acpos-kumasi-mart-backend:8000" in site
    assert "root * /srv/frontend/0.8.1" in site
    assert "{{" not in site and "}}" not in site


def test_limits_can_be_set_per_customer_within_bounds():
    files = render.customer_files(**_customer(), cpus="2", mem_limit="2g", workers=5)
    backend = yaml.safe_load(files["customers/kumasi-mart/compose.yml"])["services"]["backend"]
    assert backend["cpus"] == 2 and backend["mem_limit"] == "2g"
    assert backend["environment"]["GUNICORN_WORKERS"] == "5"
    with pytest.raises(render.RenderError):
        render.customer_files(**_customer(), cpus="64")
    with pytest.raises(render.RenderError):
        render.customer_files(**_customer(), swap="1g")


@pytest.mark.parametrize(
    "override",
    [
        {"slug": "Kumasi_Mart"},
        {"slug": "a"},
        {"slug": "x; rm -rf /"},
        {"domain": "kumasi mart.example.test"},
        {"domain": "localhost"},
        {"domain": "shop.example.test}\n:80 {"},
        {"backend_image": "acpos-backend"},  # no tag
        {"backend_image": "acpos-backend:0.8.1 && curl evil"},
        {"frontend_version": "../../etc"},
    ],
)
def test_bad_customer_values_are_refused_before_anything_is_written(override):
    with pytest.raises(render.RenderError):
        render.customer_files(**_customer(**override))


def test_a_missing_template_value_is_refused():
    with pytest.raises(render.RenderError, match="no value for domain"):
        render.render("customer.caddy.tmpl", {"slug": "kumasi-mart", "frontend_version": "1"})


def test_the_runtime_env_refuses_weak_or_repeated_secrets():
    base = {
        "slug": "kumasi-mart",
        "domain": "kumasi-mart.pos.example.test",
        "deployment_mode": "dedicated",
        "installation_id": "inst-0001",
        "database_url": "postgres://app_role:pw@postgres:5432/acpos_x",
        "control_centre_url": "https://cc.example.test",
        "check_in_token": "cci_" + "t" * 43,
    }
    weak = {**_secrets(), "mfa_key": "short"}
    with pytest.raises(render.RenderError, match="mfa_key"):
        render.customer_env(**base, secrets=weak)
    same = dict.fromkeys(("secret_key", "mfa_key", "payments_key"), secrets.token_urlsafe(48))
    with pytest.raises(render.RenderError, match="different"):
        render.customer_env(**base, secrets=same)
    with pytest.raises(render.RenderError, match="database_url"):
        render.customer_env(**{**base, "database_url": "sqlite:///x"}, secrets=_secrets())
    with pytest.raises(render.RenderError, match="https"):
        render.customer_env(
            **{**base, "control_centre_url": "http://cc.example.test"}, secrets=_secrets()
        )
    with pytest.raises(render.RenderError, match="token"):
        render.customer_env(**{**base, "check_in_token": "nope"}, secrets=_secrets())


def test_the_platform_services_render_without_published_database_ports():
    files = render.platform_files(acme_email="ops@example.test")
    compose = yaml.safe_load(files["platform/compose.yml"])
    versions = render.versions()
    assert compose["services"]["caddy"]["image"] == versions["caddy_image"]
    postgres = compose["services"]["postgres"]
    assert postgres["image"] == versions["postgres_image"]
    assert "ports" not in postgres
    assert "POSTGRES_PASSWORD" not in postgres["environment"]  # a secret file instead
    assert "--data-checksums" in postgres["environment"]["POSTGRES_INITDB_ARGS"]
    with pytest.raises(render.RenderError):
        render.platform_files(acme_email="not-an-email")
    assert "proxy/sites/updates.caddy" not in files  # only when an updates domain is given


def test_the_update_feed_is_served_read_only_as_plain_files():
    files = render.platform_files(
        acme_email="ops@example.test", updates_domain="updates.example.test"
    )
    site = files["proxy/sites/updates.caddy"]
    assert site.startswith("# The desktop app's update feed") and "updates.example.test {" in site
    assert "reverse_proxy" not in site and "hide .*" in site
    caddy = yaml.safe_load(files["platform/compose.yml"])["services"]["caddy"]
    assert "/srv/acpos/updates:/srv/updates:ro" in caddy["volumes"]
    with pytest.raises(render.RenderError, match="updates domain"):
        render.platform_files(acme_email="ops@example.test", updates_domain="bad domain")


CADDY = REPO / "tools" / "caddy" / ("caddy.exe" if sys.platform == "win32" else "caddy")


@pytest.mark.skipif(not CADDY.exists() and not shutil.which("caddy"), reason="no Caddy here")
def test_the_rendered_caddy_configuration_is_valid(tmp_path):
    caddy = str(CADDY) if CADDY.exists() else shutil.which("caddy")
    sites = tmp_path / "sites"
    sites.mkdir()
    platform = render.platform_files(
        acme_email="ops@example.test", updates_domain="updates.example.test"
    )
    (sites / "updates.caddy").write_text(platform["proxy/sites/updates.caddy"], "utf-8")
    caddyfile = platform["proxy/Caddyfile"].replace(
        "import /etc/caddy/sites/*.caddy", f"import {sites.as_posix()}/*.caddy"
    )
    (tmp_path / "Caddyfile").write_text(caddyfile, encoding="utf-8")
    for slug in ("kumasi-mart", "tema-pharmacy"):
        files = render.customer_files(**_customer(slug=slug, domain=f"{slug}.example.test"))
        (sites / f"{slug}.caddy").write_text(files[f"proxy/sites/{slug}.caddy"], "utf-8")
    # The shared cloud installed without Docker (ADR-060).
    shared = render.shared_files(
        slug="cloud", domain="pos.example.test", root="/srv/acpos", acme_email="ops@example.test"
    )
    (sites / "cloud.caddy").write_text(shared["caddy/sites/cloud.caddy"], "utf-8")
    result = subprocess.run(  # noqa: S603  our own config, local binary
        [caddy, "validate", "--config", str(tmp_path / "Caddyfile"), "--adapter", "caddyfile"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    assert "Valid configuration" in result.stdout + result.stderr


def test_versions_json_is_the_only_place_image_versions_live():
    data = json.loads((DEPLOY / "versions.json").read_text(encoding="utf-8"))
    for template in (DEPLOY / "templates").glob("*.tmpl"):
        text = template.read_text(encoding="utf-8")
        for image in (v for k, v in data.items() if k.endswith("_image")):
            assert f"image: {image.split(':')[0]}:" not in text, (template.name, image)


# ---------------------------------------------------------------- backups (step 8.6)


def test_the_backup_job_has_the_key_and_the_running_backend_does_not():
    compose = yaml.safe_load(
        render.customer_files(**_customer())["customers/kumasi-mart/compose.yml"]
    )
    job, backend = compose["services"]["backup"], compose["services"]["backend"]
    assert job["profiles"] == ["jobs"] and job["restart"] == "no"  # never left running
    assert job["env_file"] == ["runtime.env", "migrate.env", "backup.env"]
    assert "backup.env" not in backend["env_file"]
    assert job["volumes"] == ["/srv/acpos/backups/kumasi-mart/files:/backups"]
    assert backend["volumes"] == ["/srv/acpos/backups/kumasi-mart/status:/backup-status:ro"]
    assert job["read_only"] and job["user"] == "10001:10001"
    text = render.customer_backup_env(slug="kumasi-mart", backup_key=secrets.token_urlsafe(48))
    assert set(_env_file_values(text)) == {"BACKUP_KEY"}
    with pytest.raises(render.RenderError, match="backup_key"):
        render.customer_backup_env(slug="kumasi-mart", backup_key="short")


def test_the_restore_check_connects_to_the_scratch_database_only():
    script = "from django.conf import settings; print(settings.DATABASES['default']['NAME'])"
    plain = _run_production(_runtime_env(), "shell", "-c", script)
    drill = _run_production(_runtime_env(ACPOS_RESTORE_CHECK="1"), "shell", "-c", script)
    assert plain.stdout.split()[-1] == "acpos_kumasi_mart", plain.stderr
    assert drill.stdout.split()[-1] == "acpos_kumasi_mart_drill", drill.stderr


# ---------------------------------------------------------------- without Docker (ADR-060)


def test_the_shared_clouds_service_is_sandboxed_and_listens_only_locally():
    files = render.shared_files(
        slug="cloud", domain="pos.example.test", root="/srv/acpos", acme_email="ops@example.test"
    )
    unit = files["systemd/acpos.service"]
    for line in (
        "User=acpos",
        "EnvironmentFile=/srv/acpos/config/runtime.env",
        "Environment=GUNICORN_BIND=127.0.0.1:8000",
        "InaccessiblePaths=/srv/acpos/config /srv/acpos/backups/cloud/files",
        "ProtectSystem=strict",
        "NoNewPrivileges=yes",
        "PrivateTmp=yes",
        "CapabilityBoundingSet=",
        "MemoryMax=1G",
    ):
        assert line in unit.splitlines(), line
    assert "migrate.env" not in unit and "backup.env" not in unit
    site = files["caddy/sites/cloud.caddy"]
    assert "reverse_proxy 127.0.0.1:8000" in site and "root * /srv/acpos/current/frontend" in site


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"root": "srv/acpos"}, "absolute"),
        ({"root": "/srv/a b"}, "absolute"),
        ({"workers": "40"}, "workers"),
        ({"memory_max": "lots"}, "memory_max"),
        ({"cpu_quota": "2"}, "cpu_quota"),
        ({"swap": "1G"}, "unknown limit"),
    ],
)
def test_wrong_values_for_the_shared_cloud_are_refused(change, message):
    values = {"slug": "cloud", "domain": "pos.example.test", "root": "/srv/acpos"}
    with pytest.raises(render.RenderError, match=message):
        render.shared_files(**{**values, **change}, acme_email="ops@example.test")


def test_gunicorn_listens_where_it_is_told():
    conf = (DEPLOY / "images" / "backend" / "gunicorn.conf.py").read_text(encoding="utf-8")
    assert 'bind = os.environ.get("GUNICORN_BIND", "0.0.0.0:8000")' in conf
