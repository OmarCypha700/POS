"""Rules about the project as a whole (ADR-058)."""

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.contrib import admin
from django.db import connection

from cc.core.db import append_only_triggers_present
from cc.stafflog.admin import AuditedAdmin

ROOT = Path(__file__).resolve().parent.parent


def test_nothing_is_imported_from_the_pos_backend():
    for path in (ROOT / "cc").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            for name in names:
                assert name.split(".")[0] not in {"apps", "config"}, f"{path}: {name}"


def test_every_admin_page_that_can_change_something_is_logged():
    """A page that can add or change records must write the staff log; the others must be
    read-only or log by hand (support notes)."""
    logged_by_hand = {"registry.supportnote"}
    for model, model_admin in admin.site._registry.items():
        label = model._meta.label_lower
        if isinstance(model_admin, AuditedAdmin) or label in logged_by_hand:
            continue
        assert not type(model_admin).has_add_permission.__qualname__.startswith("ModelAdmin")
        assert not type(model_admin).has_change_permission.__qualname__.startswith("ModelAdmin")


@pytest.mark.django_db
@pytest.mark.parametrize("table", ["stafflog_staffevent", "registry_supportnote"])
def test_append_only_tables_have_their_triggers(table):
    assert append_only_triggers_present(connection, table)


def _production(**env):
    base = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "DJANGO_SETTINGS_MODULE": "cc.settings.production",
    }
    return subprocess.run(  # noqa: S603 - our own interpreter and settings, no shell
        [sys.executable, "-c", "import django; django.setup(); print('started')"],
        cwd=ROOT,
        env={**base, **env},
        capture_output=True,
        text=True,
        timeout=60,
    )


def _good(tmp_path):
    key = tmp_path / "vault.key"
    key.write_text("k1:" + "A" * 43 + "=\n", encoding="ascii")
    signing_key = tmp_path / "licence.key"
    signing_key.write_text("cc-1:" + "A" * 43 + "=\n", encoding="ascii")
    return {
        "LICENCE_KEY_FILE": str(signing_key),
        "SECRET_KEY": "".join(chr(65 + i % 26) + chr(97 + i % 23) for i in range(30)),
        "ALLOWED_HOSTS": "cc.example.com",
        "DATABASE_URL": "postgres://cc:example@localhost:5432/cc",
        "VAULT_KEY_FILE": str(key),
        "STATIC_ROOT": str(tmp_path / "static"),
        "PUBLIC_URL": "https://cc.example.com",
    }


def test_production_settings_start_with_everything_set(tmp_path):
    result = _production(**_good(tmp_path))
    assert result.stdout.strip().splitlines()[-1] == "started", result.stderr


@pytest.mark.parametrize(
    "change, message",
    [
        ({"SECRET_KEY": ""}, "SECRET_KEY must be set"),
        ({"SECRET_KEY": "a" * 60}, "too weak"),
        ({"ALLOWED_HOSTS": ""}, "ALLOWED_HOSTS"),
        ({"DATABASE_URL": "sqlite:///x"}, "DATABASE_URL"),
        ({"VAULT_KEY_FILE": "/nowhere/vault.key"}, "VAULT_KEY_FILE does not exist"),
        ({"LICENCE_KEY_FILE": "/nowhere/licence.key"}, "LICENCE_KEY_FILE does not exist"),
        ({"CONTRACTS_DIR": "/nowhere"}, "CONTRACTS_DIR"),
        ({"PUBLIC_URL": ""}, "PUBLIC_URL must be set"),
        ({"PUBLIC_URL": "http://cc.example.com"}, "https://"),
    ],
)
def test_production_settings_refuse_to_start_without_what_they_need(tmp_path, change, message):
    result = _production(**{**_good(tmp_path), **change})
    assert result.returncode != 0 and message in result.stderr


def test_production_settings_pass_the_deploy_check(tmp_path):
    env = _good(tmp_path)
    base = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "DJANGO_SETTINGS_MODULE": "cc.settings.production",
    }
    result = subprocess.run(  # noqa: S603 - our own interpreter and manage.py, no shell
        [sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"],
        cwd=ROOT,
        env={**base, **env},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
