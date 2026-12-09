"""Step 4B.3: installing the local server as Windows tasks (doc 17 §8).

The steps are built as data, so they are checked here on any PC; running them needs an
administrator on the server PC (tried there by hand, doc 17 §10)."""

import io
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from apps.onboarding import local_tls, windows

NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


def _layout(tmp_path):
    return windows.Layout(
        python=Path("C:/POS/backend/.venv/Scripts/python.exe"),
        backend=Path("C:/POS/backend"),
        caddy=Path("C:/POS/tools/caddy/caddy.exe"),
        tls_dir=tmp_path / "tls",
        log_dir=tmp_path / "logs",
        backup_dir=Path("E:/POS-backups"),
        app_port=8000,
        backup_at="02:30",
    )


def _parse(xml):
    # Our own generated XML; the first line (the UTF-16 declaration) is dropped.
    return ET.fromstring(xml.split("\n", 1)[1])  # noqa: S314


def test_the_server_and_https_run_at_start_up_as_local_service_and_restart(tmp_path):
    for name in windows.SERVICE_TASKS:
        task = _parse(windows.tasks(_layout(tmp_path))[name])
        assert task.find("t:Principals/t:Principal/t:UserId", NS).text == "S-1-5-19"
        assert task.find("t:Principals/t:Principal/t:RunLevel", NS).text == "LeastPrivilege"
        assert task.find("t:Triggers/t:BootTrigger", NS) is not None
        settings = task.find("t:Settings", NS)
        assert settings.find("t:ExecutionTimeLimit", NS).text == "PT0S"  # never stopped
        assert settings.find("t:RestartOnFailure/t:Interval", NS).text == "PT1M"
        assert settings.find("t:DisallowStartIfOnBatteries", NS).text == "false"
        assert settings.find("t:MultipleInstancesPolicy", NS).text == "IgnoreNew"

    app = _parse(windows.tasks(_layout(tmp_path))[windows.APP_TASK])
    exe = app.find("t:Actions/t:Exec", NS)
    assert exe.find("t:Command", NS).text.endswith("python.exe")
    assert exe.find("t:Arguments", NS).text == "localserver.py serve --port 8000"
    https = _parse(windows.tasks(_layout(tmp_path))[windows.HTTPS_TASK])
    args = https.find("t:Actions/t:Exec/t:Arguments", NS).text
    assert args.startswith("run --config") and "Caddyfile" in args


def test_the_backup_runs_nightly_and_keeps_its_output(tmp_path):
    task = _parse(windows.tasks(_layout(tmp_path))[windows.BACKUP_TASK])
    trigger = task.find("t:Triggers/t:CalendarTrigger", NS)
    assert trigger.find("t:StartBoundary", NS).text.endswith("T02:30:00")
    assert trigger.find("t:ScheduleByDay/t:DaysInterval", NS).text == "1"
    assert task.find("t:Settings/t:ExecutionTimeLimit", NS).text == "PT2H"
    args = task.find("t:Actions/t:Exec/t:Arguments", NS).text
    assert "localserver.py backup" in args and "backup-last.log" in args


def test_install_opens_https_to_the_shops_network_only(tmp_path):
    steps = windows.install_steps(_layout(tmp_path))
    rule = next(
        s.argv for s in steps if s.argv[:5] == ["netsh", "advfirewall", "firewall", "add", "rule"]
    )
    assert "profile=private" in rule and "remoteip=localsubnet" in rule
    assert "localport=80,443" in rule
    assert any(a.startswith("program=") and a.endswith("caddy.exe") for a in rule)
    # The app server itself is never opened to the network: it listens on this PC only.
    assert not any("8000" in a for a in rule)


def test_install_grants_local_service_only_what_it_needs(tmp_path):
    grants = {
        s.argv[1]: s.argv[3]
        for s in windows.install_steps(_layout(tmp_path))
        if s.argv[:1] == ["icacls"]
    }
    assert grants[str(Path("C:/POS"))].endswith(")RX")  # read the program
    assert grants[str(tmp_path / "tls")].endswith(")RX")  # read, not change, the certificates
    assert grants[str(tmp_path / "logs")].endswith(")M")
    assert grants[str(Path("E:/POS-backups"))].endswith(")M")
    assert all(g.startswith("*S-1-5-19:(OI)(CI)") for g in grants.values())


def test_install_registers_then_starts_and_stops_sleep(tmp_path):
    steps = windows.install_steps(_layout(tmp_path))
    argvs = [s.argv for s in steps]
    created = [a[3] for a in argvs if a[:2] == ["schtasks", "/Create"]]
    assert created == [
        "\\AlfaCalixPOS\\App",
        "\\AlfaCalixPOS\\HTTPS",
        "\\AlfaCalixPOS\\Backup",
        "\\AlfaCalixPOS\\CheckIn",  # step 8.4
    ]
    started = [a[3] for a in argvs if a[:2] == ["schtasks", "/Run"]]
    assert started == ["\\AlfaCalixPOS\\App", "\\AlfaCalixPOS\\HTTPS"]
    assert argvs.index(["schtasks", "/Run", "/TN", started[0]]) > max(
        i for i, a in enumerate(argvs) if a[:2] == ["schtasks", "/Create"]
    )
    assert ["powercfg", "/change", "standby-timeout-ac", "0"] in argvs
    xml_files = [p for s in steps for p in s.files]
    assert all(p.parent == tmp_path / "logs" for p in xml_files)


def test_uninstall_keeps_the_data():
    argvs = [s.argv for s in windows.uninstall_steps()]
    words = " ".join(" ".join(a) for a in argvs)
    assert "icacls" not in words and "dropdb" not in words and "del " not in words
    assert sum(a[:2] == ["schtasks", "/Delete"] for a in argvs) == 4  # with CheckIn (8.4)
    assert all(s.may_fail for s in windows.uninstall_steps())  # safe to run twice


def test_python_in_a_user_profile_is_detected(monkeypatch):
    monkeypatch.setenv("SystemDrive", "C:")
    assert windows.in_user_profile(Path("C:/Users/kofi/anaconda3")) is (sys.platform == "win32")
    assert windows.in_user_profile(Path("C:/Program Files/Python312")) is False


def test_the_network_report_says_what_to_fix():
    lines, warnings = windows.parse_network_report(
        "192.168.1.10|Wi-Fi|AA-BB-CC-DD-EE-FF|Dhcp|Public\npg|postgresql-x64-18|Manual\n"
    )
    assert "Wi-Fi: 192.168.1.10 (MAC AA-BB-CC-DD-EE-FF, Dhcp, Public network)" in lines
    text = " ".join(warnings)
    assert "Reserve 192.168.1.10 for MAC AA-BB-CC-DD-EE-FF" in text
    assert "Public" in text and "Private" in text
    assert "postgresql-x64-18" in text and "Automatically" in text
    _lines, none = windows.parse_network_report(
        "10.0.0.5|Ethernet|11-22|Manual|Private\npg|pg|Automatic\n"
    )
    assert none == []


def test_the_caddyfile_logs_errors_to_a_rolled_file(tmp_path):
    text = local_tls.caddyfile(tmp_path, app_port=8000, log_dir=tmp_path / "logs")
    assert f'output file "{(tmp_path / "logs" / "https.log").as_posix()}"' in text
    assert "roll_size 10MiB" in text and "roll_keep 5" in text
    assert "log {" not in local_tls.caddyfile(tmp_path, app_port=8000)


@pytest.mark.django_db
def test_install_dry_run_shows_the_steps_and_changes_nothing(make_business, tmp_path):
    make_business()
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("app")
    caddy = tmp_path / "caddy.exe"
    caddy.write_bytes(b"")
    local_tls.set_up(tmp_path / "tls", shop_name="Shop", names=["pos.local"], ips=["192.168.1.10"])
    with override_settings(
        DEPLOYMENT_MODE="local",
        FRONTEND_DIST=str(dist),
        LOCAL_TLS_DIR=tmp_path / "tls",
        LOCAL_LOG_DIR=tmp_path / "logs",
        BACKUP_DIR=str(tmp_path / "backups"),
        CADDY_EXE=caddy,
    ):
        out = io.StringIO()
        call_command("install_local", dry_run=True, allow_user_python=True, stdout=out)
        call_command("uninstall_local", dry_run=True, stdout=io.StringIO())
        call_command("update_local", dry_run=True, stdout=io.StringIO())
    text = out.getvalue()
    assert text.startswith("Would do:")
    assert "schtasks /Create /TN \\AlfaCalixPOS\\App" in text
    assert not (tmp_path / "logs").exists() and not (tmp_path / "backups").exists()


@pytest.mark.django_db
def test_install_refuses_until_the_server_is_ready(tmp_path):
    with override_settings(
        DEPLOYMENT_MODE="local",
        FRONTEND_DIST=str(tmp_path),
        LOCAL_TLS_DIR=tmp_path / "tls",
        LOCAL_LOG_DIR=tmp_path / "logs",
        BACKUP_DIR=str(tmp_path / "backups"),
        CADDY_EXE=tmp_path / "caddy.exe",
    ):
        with pytest.raises(CommandError) as refused:
            call_command("install_local", dry_run=True, allow_user_python=True)
    message = str(refused.value)
    for need in ("setup", "npm run build", "certificates", "Caddy"):
        assert need in message


def test_install_outside_local_mode_is_refused():
    with pytest.raises(CommandError, match="Local server settings"):
        call_command("install_local", dry_run=True)


def test_the_served_app_also_logs_to_a_rotated_file(tmp_path):
    import logging

    from apps.onboarding.management.commands.serve_local import Command as Serve

    with override_settings(LOCAL_LOG_DIR=tmp_path):
        path = Serve()._log_to_file()
    handler = logging.getLogger().handlers[-1]
    try:
        assert path == tmp_path / "app.log"
        assert handler.maxBytes == 10 * 1024**2 and handler.backupCount == 5
        logging.getLogger("acpos.test").warning("to the file")
        assert "to the file" in path.read_text(encoding="utf-8")
    finally:
        logging.getLogger().removeHandler(handler)
        handler.close()


def _updatable(monkeypatch, tmp_path):
    from apps.onboarding import windows as win

    monkeypatch.setattr(win, "is_admin", lambda: True)
    monkeypatch.setattr(win, "task_states", lambda: {})
    monkeypatch.setattr(sys, "platform", "win32")
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("app")
    return override_settings(
        DEPLOYMENT_MODE="local", FRONTEND_DIST=str(dist), BACKUP_DIR=str(tmp_path)
    )


@pytest.mark.postgres
@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("rls_unforced")
def test_update_backs_up_then_migrates(make_business, monkeypatch, tmp_path):
    from django.db import connection

    if connection.vendor != "postgresql":
        pytest.skip("pg_dump needs PostgreSQL")
    make_business()
    with _updatable(monkeypatch, tmp_path):
        out = io.StringIO()
        call_command("update_local", skip_packages=True, stdout=out)
    assert "Updated." in out.getvalue()
    assert len(list(tmp_path.glob("acpos-before-update-*.dump"))) == 1


@pytest.mark.postgres
@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("rls_unforced")
def test_a_failed_database_update_puts_the_data_back(make_business, monkeypatch, tmp_path):
    from django.db import connection

    from apps.migration.package import database_totals
    from apps.platform_core.context import tenant_context

    from .sync_helpers import Till, product

    if connection.vendor != "postgresql":
        pytest.skip("pg_dump needs PostgreSQL")
    biz = make_business()
    milo = product(biz.client, "Milo", "35.00", stock=20, branch=biz.branch_id)
    till = Till(biz.client, biz.register_id)
    assert till.push_one(till.sale([(milo, 2)], tendered="100.00"))["status"] == "accepted"
    with tenant_context(biz.tenant_id):
        before = database_totals(biz.tenant_id)

    from apps.migration.management.commands import update_local

    real = update_local.call_command

    def broken_migrate(name, *args, **kwargs):
        if name == "migrate":
            # A half-applied update: a sale is lost before the migration fails.
            till.push_one(till.sale([(milo, 1)], tendered="50.00"))
            raise RuntimeError("migration 0042 failed")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(update_local, "call_command", broken_migrate)
    with _updatable(monkeypatch, tmp_path), pytest.raises(CommandError, match="back as it was"):
        call_command("update_local", skip_packages=True, stdout=io.StringIO(), stderr=io.StringIO())
    with tenant_context(biz.tenant_id):
        assert database_totals(biz.tenant_id) == before
