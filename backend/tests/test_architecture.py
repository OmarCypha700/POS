"""Structural rules from the ADRs, checked automatically (M1 criterion 7 and others)."""

import re
import uuid
from pathlib import Path

import pytest
from django.apps import apps
from django.conf import settings
from django.db import models

from apps.platform_core.context import TenantContextMissing, platform_scope, tenant_context
from apps.platform_core.ids import uuid7
from apps.platform_core.models import TenantScopedManager

REPO_ROOT = Path(settings.REPO_ROOT)
SKIP_DIRS = {"node_modules", ".next", "out", ".venv", ".git", "dist", "build"}


def _project_models():
    return [m for m in apps.get_models() if m.__module__.startswith("apps.")]


def test_no_typescript_files_in_the_repository():
    """ADR-002: JavaScript only."""
    offenders = []
    for path in REPO_ROOT.rglob("*"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix in {".ts", ".tsx", ".mts", ".cts"} or path.name == "tsconfig.json":
            offenders.append(str(path.relative_to(REPO_ROOT)))
    assert not offenders, offenders


@pytest.mark.parametrize("module", ["base", "dev", "demo", "test"])
def test_sqlite_settings_queue_writers_instead_of_failing(module, monkeypatch, tmp_path):
    """Concurrent requests that read then write must not fail with "database is locked"
    (found in step 2.4 with four parallel page requests on the demo server)."""
    import importlib

    monkeypatch.setenv("DEMO_SECRET_FILE", str(tmp_path / "secret"))
    settings_module = importlib.import_module(f"config.settings.{module}")
    db = settings_module.DATABASES["default"]
    assert db["ATOMIC_REQUESTS"] is True
    if module != "demo" and "postgres" in db["ENGINE"]:
        return  # ACPOS_DB=postgres (step 4.0): the SQLite options do not apply. The demo
        # always stays on SQLite.
    assert "sqlite" in db["ENGINE"]
    assert db["OPTIONS"]["transaction_mode"] == "IMMEDIATE"
    assert db["OPTIONS"]["timeout"] >= 10
    assert "journal_mode=WAL" in db["OPTIONS"]["init_command"]


def test_no_float_fields_anywhere():
    """ADR-031: money and quantities are Decimal, never floating point."""
    floats = [
        f"{m.__name__}.{f.name}"
        for m in _project_models()
        for f in m._meta.get_fields()
        if isinstance(f, models.FloatField)
    ]
    assert not floats, floats


def test_primary_keys_are_uuids():
    """ADR-010/042: portable identifiers, no auto-increment ids."""
    exempt = {"Permission", "AuditChainHead", "ChangeCounter"}  # natural key; per tenant; singleton
    bad = [
        m.__name__
        for m in _project_models()
        if m.__name__ not in exempt and not isinstance(m._meta.pk, models.UUIDField)
    ]
    assert not bad, bad


def test_tenant_owned_models_use_the_scoped_manager():
    """ADR-039: every model with a tenant FK is filtered by tenant by default."""
    exempt = {"AuditChainHead"}  # internal, accessed only by audit.services
    bad = []
    for m in _project_models():
        has_tenant_fk = any(
            getattr(f, "related_model", None) is not None
            and f.related_model._meta.label == "organisations.Tenant"
            and f.name == "tenant"
            for f in m._meta.get_fields()
        )
        if has_tenant_fk and m.__name__ not in exempt:
            if not isinstance(m._default_manager, TenantScopedManager):
                bad.append(m.__name__)
    assert not bad, bad


@pytest.mark.django_db
def test_every_append_only_table_has_its_database_triggers():
    """ADR-032/041: the database itself refuses UPDATE/DELETE on ledgers. On SQLite a table
    rebuild in a migration silently drops triggers; this catches that."""
    from django.db import connection

    from apps.audit.models import AuditEvent
    from apps.platform_core.db import append_only_triggers_present
    from apps.platform_core.models import AppendOnlyModel

    tables = {AuditEvent._meta.db_table} | {
        m._meta.db_table for m in _project_models() if issubclass(m, AppendOnlyModel)
    }
    assert {
        "catalogue_priceversion",
        "inventory_stockmovement",
        "customers_customerledgerentry",
        "expenses_expense",
        "cash_management_cashmovement",
        "approvals_approvaldecision",
    } <= tables
    missing = sorted(t for t in tables if not append_only_triggers_present(connection, t))
    assert not missing, f"Append-only triggers missing on {missing}; see platform_core/db.py"


@pytest.mark.django_db
def test_scoped_manager_fails_loudly_without_a_tenant():
    from apps.organisations.models import Branch

    with pytest.raises(TenantContextMissing):
        list(Branch.objects.all())
    with platform_scope():
        list(Branch.objects.all())
    with tenant_context(uuid.uuid4()):
        assert list(Branch.objects.all()) == []


def test_uuid7_format_and_ordering():
    ids = [uuid7() for _ in range(200)]
    assert all(u.version == 7 and u.variant == uuid.RFC_4122 for u in ids)
    timestamps = [u.int >> 80 for u in ids]
    assert timestamps == sorted(timestamps)
    assert len(set(ids)) == len(ids)


def test_contracts_error_codes_cover_codes_raised_in_code():
    """Every literal error code in the backend is documented in contracts/errors.json."""
    import json

    documented = set(json.loads((REPO_ROOT / "contracts" / "errors.json").read_text())["codes"])
    # `code="..."` inside an error constructor call (possibly spanning lines), plus class-level
    # `code = "..."` on error classes. Other keyword arguments named code (e.g. a plan code
    # lookup) are not error codes.
    in_error_call = re.compile(
        r'(?:Error|Exceeded)\((?:[^()]|\([^()]*\))*?\bcode="([a-z_]+)"', re.S
    )
    used = set()
    for path in (Path(settings.BASE_DIR) / "apps").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        used |= set(in_error_call.findall(text))
        used |= set(re.findall(r'^\s+code = "([a-z_]+)"', text, re.M))
    missing = used - documented
    assert not missing, f"Add to contracts/errors.json: {sorted(missing)}"
