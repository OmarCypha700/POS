"""Step 4B.1: the local multi-till server's setup, backups and restore (spike S7, doc 17).

Setup runs on any database. Backups use pg_dump, so those tests run on PostgreSQL only;
the round trip must give back exactly the business totals recorded at backup time."""

import io
import json

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import override_settings
from rest_framework.test import APIClient

from apps.migration import backups
from apps.migration.package import database_totals
from apps.organisations.models import Tenant
from apps.platform_core.context import tenant_context
from apps.subscriptions.models import TenantSubscription

from .sync_helpers import Till, product

PASSWORD = "local-test-Password-1"


def device():
    return {"installation_id": "11111111-1111-4111-8111-111111111111", "platform": "pwa"}


@pytest.mark.django_db
@override_settings(SIGNUP_OPEN=False, SIGNUP_FIRST_BUSINESS=False)
def test_setup_creates_the_one_business_on_the_chosen_plan(monkeypatch):
    # Before setup, nobody on the shop's network can create the business from the app.
    refused = APIClient().post(
        "/api/v1/auth/signup",
        {
            "business_name": "First come",
            "owner_name": "Stranger",
            "email": "x@example.test",
            "password": PASSWORD,
            "device": device(),
        },
        format="json",
    )
    assert refused.status_code == 403 and refused.json()["code"] == "signup_closed"

    monkeypatch.setenv("LOCAL_OWNER_PASSWORD", PASSWORD)
    out = io.StringIO()
    call_command(
        "setup_local",
        business="Kofi Stores",
        owner="Kofi Owusu",
        email="kofi@example.test",
        no_migrate=True,
        stdout=out,
    )
    assert PASSWORD not in out.getvalue()  # the password is never shown
    tenant = Tenant.objects.get()
    assert tenant.name == "Kofi Stores"
    with tenant_context(tenant.id):
        assert TenantSubscription.objects.get().plan.code == "business"  # D-B3

    login = APIClient().post(
        "/api/v1/auth/login",
        {"identifier": "kofi@example.test", "password": PASSWORD, "device": device()},
        format="json",
    )
    assert login.status_code == 200, login.json()
    with pytest.raises(CommandError, match="already has a business"):
        call_command(
            "setup_local", business="Again", owner="X", email="y@example.test", no_migrate=True
        )
    with pytest.raises(CommandError, match="Unknown plan"):
        call_command(
            "setup_local",
            business="B",
            owner="X",
            email="z@example.test",
            plan="gold",
            no_migrate=True,
        )


# ---------------------------------------------------------------- backups (PostgreSQL)


def _shop(make_business):
    biz = make_business()
    milo = product(biz.client, "Milo", "35.00", stock=20, branch=biz.branch_id)
    till = Till(biz.client, biz.register_id)
    assert till.push_one(till.sale([(milo, 2)], tendered="100.00"))["status"] == "accepted"
    return biz, milo, till


def _totals(biz):
    with tenant_context(biz.tenant_id):
        return database_totals(biz.tenant_id)


@pytest.mark.postgres
@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("rls_unforced")
@pytest.mark.skipif(connection.vendor != "postgresql", reason="pg_dump needs PostgreSQL")
def test_backup_and_restore_round_trip_with_identical_totals(make_business, tmp_path):
    biz, milo, till = _shop(make_business)
    before = _totals(biz)
    path = backups.backup(tmp_path)
    meta = json.loads(path.with_suffix(".json").read_text())
    assert meta["totals"][biz.tenant_id] == json.loads(json.dumps(before, default=str))

    # Later sales would be lost by a restore: they are kept in the safety copy.
    assert till.push_one(till.sale([(milo, 1)], tendered="50.00"))["status"] == "accepted"
    assert _totals(biz) != before
    safety, problems = backups.restore(path)
    assert problems == []
    assert _totals(biz) == before
    assert safety.exists() and safety.name.startswith("acpos-before-restore-")
    assert backups.read_meta(safety)["totals"][biz.tenant_id]["sales"]["count"] == 2


@pytest.mark.postgres
@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("rls_unforced")
@pytest.mark.skipif(connection.vendor != "postgresql", reason="pg_dump needs PostgreSQL")
def test_a_damaged_backup_is_refused_and_old_backups_are_pruned(make_business, tmp_path):
    biz, _milo, _till = _shop(make_business)
    made = [backups.backup(tmp_path, keep=2) for _ in range(3)]
    assert backups.backups(tmp_path) == [made[2], made[1]]  # newest two kept
    assert not made[0].exists() and not made[0].with_suffix(".json").exists()

    with open(made[2], "ab") as f:
        f.write(b"x")
    with pytest.raises(backups.BackupError, match="damaged"):
        backups.restore(made[2])
    with pytest.raises(CommandError, match="damaged"):
        call_command("restore_local", str(made[2]), yes=True)
    assert _totals(biz)["sales"]["count"] == 1  # nothing was changed


@pytest.mark.postgres
@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("rls_unforced")
@pytest.mark.skipif(connection.vendor != "postgresql", reason="pg_dump needs PostgreSQL")
def test_status_reports_the_business_and_backups(make_business, tmp_path):
    biz, _milo, _till = _shop(make_business)
    with override_settings(BACKUP_DIR=str(tmp_path), FRONTEND_DIST=str(tmp_path)):
        out = io.StringIO()
        call_command("local_status", stdout=out)
        assert "Backups:   NONE" in out.getvalue() and "Needs attention." in out.getvalue()
        call_command("backup_local", stdout=io.StringIO())
        out = io.StringIO()
        call_command("local_status", stdout=out)
    text = out.getvalue()
    assert "Shop" in text and "plan: business" in text
    assert "Backups:   1 in" in text
