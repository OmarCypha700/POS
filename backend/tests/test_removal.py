"""Taking a business off an installation, and undoing a move (step 9.5)."""

import uuid
from datetime import timedelta
from uuid import uuid4

import pytest
from django.apps import apps
from django.core.management import call_command
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.audit.services import verify_chain
from apps.migration import freeze, package, removal
from apps.migration.arrival import finish_move
from apps.organisations.models import Tenant
from apps.platform_core.context import platform_scope, tenant_context
from apps.platform_core.db import append_only_triggers_present
from apps.platform_core.models import AppendOnlyModel
from apps.sales.models import Sale
from conftest import device_payload

from .sync_helpers import Till, product
from .test_data_export import shop  # noqa: F401  a populated business
from .test_freeze import _push


def rows_left(tenant_id):
    left = {}
    with platform_scope():
        for model in removal.tenant_models():
            count = model._base_manager.filter(tenant_id=tenant_id).count()
            if count:
                left[model._meta.db_table] = count
    return left


def move_away(tenant_id, *, days=31):
    freeze.freeze(tenant_id)
    freeze.mark_moved(tenant_id, "https://cloud.example")
    with platform_scope():
        Tenant.objects.filter(pk=tenant_id).update(moved_at=timezone.now() - timedelta(days=days))


def test_no_table_can_be_left_behind_by_a_removal():
    """A new model that a removal would miss fails here, not on a real business 30 days
    after a move (the foreign keys would then refuse the whole removal)."""
    owned = set(removal.tenant_models())
    hanging = {model for model, _ in removal.child_models(list(owned))}
    for model in apps.get_models(include_auto_created=True):
        for field in model._meta.local_concrete_fields:
            if not field.is_relation:
                continue
            if field.related_model is Tenant:
                assert field.attname == "tenant_id", f"{model.__name__}.{field.name}"
            # One step from a business row is handled; two are not.
            assert field.related_model not in hanging - owned, (
                f"{model.__name__}.{field.name} hangs off a table without a tenant"
            )
    # The database's exception for removal reads tenant_id on every append-only table.
    for model in apps.get_models():
        if issubclass(model, AppendOnlyModel):
            assert model in owned, model.__name__


@pytest.mark.django_db
def test_the_old_copy_goes_whole_and_nobody_else_is_touched(shop, make_business):  # noqa: F811
    other = make_business("Stays Here")
    name = Tenant.objects.get(pk=shop.tenant_id).name
    move_away(shop.tenant_id)
    before, others_rows = rows_left(shop.tenant_id), rows_left(other.tenant_id)
    assert before["audit_auditevent"] > 0 and before["sales_sale"] == 3
    people = User.objects.count()

    counted = removal.remove_business(shop.tenant_id, dry_run=True)
    assert rows_left(shop.tenant_id) == before
    done = removal.remove_business(shop.tenant_id, confirm=name)

    assert done["removed"] == counted["removed"]
    assert rows_left(shop.tenant_id) == {}
    assert not Tenant.objects.filter(pk=shop.tenant_id).exists()
    # Every table with a business column was looked at, on PostgreSQL by asking the database.
    if connection.vendor == "postgresql":
        from apps.platform_core.rls import tenant_tables

        found = {m._meta.db_table for m in removal.tenant_models()}
        assert {t for t, _ in tenant_tables(connection)} <= found
    # The owner and the cashier belonged only to this business.
    assert User.objects.count() == people - 2
    assert rows_left(other.tenant_id) == others_rows
    with tenant_context(other.tenant_id):
        assert verify_chain(other.tenant_id)
    # Foreign keys are checked at commit; a test never commits.
    connection.check_constraints()
    assert append_only_triggers_present(connection, "audit_auditevent")


@pytest.mark.django_db
def test_the_ledgers_are_still_append_only_afterwards(shop, make_business):  # noqa: F811
    other = make_business("Stays Here")
    move_away(shop.tenant_id)
    removal.remove_business(shop.tenant_id, confirm=Tenant.objects.get(pk=shop.tenant_id).name)
    with tenant_context(other.tenant_id), pytest.raises(Exception, match="append-only"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("DELETE FROM audit_auditevent")
        assert AuditEvent.objects.exists()


@pytest.mark.django_db
def test_the_database_lets_ledgers_go_only_for_the_business_named(shop):  # noqa: F811
    """The exception the append-only protection makes, at the database itself."""
    delete = "DELETE FROM audit_auditevent WHERE tenant_id = %s"
    mine = Tenant.objects.get(pk=shop.tenant_id).pk
    stored = str(mine) if connection.vendor == "postgresql" else mine.hex
    with tenant_context(shop.tenant_id):
        with pytest.raises(Exception, match="append-only"):
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(delete, [stored])
        if connection.vendor == "postgresql":
            for named, allowed in ((uuid4(), False), (mine, True)):
                with transaction.atomic(), connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT set_config('acpos.removing_tenant', %s, true)", [str(named)]
                    )
                    if allowed:
                        cursor.execute(delete, [stored])
                        assert cursor.rowcount > 0
                    else:
                        with pytest.raises(Exception, match="append-only"):
                            with transaction.atomic():
                                cursor.execute(delete, [stored])
                    transaction.set_rollback(True)


@pytest.mark.django_db
def test_staff_can_find_the_id_the_commands_take(shop, capsys):  # noqa: F811
    move_away(shop.tenant_id, days=0)
    call_command("list_businesses")
    said = capsys.readouterr().out
    assert shop.tenant_id in said and "moved to https://cloud.example" in said


@pytest.mark.django_db
def test_an_import_can_be_removed_until_somebody_signs_in(shop, tmp_path):  # noqa: F811
    """A rehearsal, or a move called off on the evening, can be cleared and repeated."""
    name = Tenant.objects.get(pk=shop.tenant_id).name
    freeze.freeze(shop.tenant_id)
    path = package_at(tmp_path / "full.zip", shop.tenant_id)
    for finish in (False, True):
        with platform_scope():
            removal._erase(uuid.UUID(shop.tenant_id))
        package.import_package(path)
        if finish:
            finish_move(shop.tenant_id)
        removal.remove_business(shop.tenant_id, confirm=name)
        assert rows_left(shop.tenant_id) == {}

    package.import_package(path)
    opened = finish_move(shop.tenant_id)
    signed_in = APIClient().post(
        "/api/v1/auth/login",
        {"identifier": opened["owner"], "password": opened["password"], "device": device_payload()},
        format="json",
    )
    assert signed_in.status_code == 200, signed_in.json()
    with pytest.raises(removal.RemovalRefused, match="lives here"):
        removal.remove_business(shop.tenant_id, confirm=name)


@pytest.mark.django_db
def test_removal_needs_the_databases_owner(shop, monkeypatch):  # noqa: F811
    name = Tenant.objects.get(pk=shop.tenant_id).name
    move_away(shop.tenant_id)
    monkeypatch.setattr(removal, "can_remove", lambda *args: False)
    with pytest.raises(removal.RemovalRefused, match="--as-owner"):
        removal.remove_business(shop.tenant_id, confirm=name)
    assert Tenant.objects.filter(pk=shop.tenant_id).exists()


@pytest.mark.django_db
def test_sales_left_on_the_old_server_stop_the_removal(shop, tmp_path):  # noqa: F811
    name = Tenant.objects.get(pk=shop.tenant_id).name
    gum = product(shop.client, "Gum", "1.00", stock=10, branch=shop.branch_id)
    till = Till(shop.client, shop.register_id)
    till.seq = 100
    move_away(shop.tenant_id)
    assert _push(till, till.sale([(gum, 1)]))[0]["status"] == "held"
    with pytest.raises(removal.RemovalRefused, match="held-only"):
        removal.remove_business(shop.tenant_id, confirm=name)
    with platform_scope():
        Tenant.objects.filter(pk=shop.tenant_id).update(moved_at=timezone.now() - timedelta(days=2))
    back = package_at(tmp_path / "back.zip", shop.tenant_id)
    with pytest.raises(removal.RemovalRefused, match="held-only"):
        removal.take_back(back, confirm=name)
    with platform_scope():
        Tenant.objects.filter(pk=shop.tenant_id).update(
            moved_at=timezone.now() - timedelta(days=31)
        )

    call_command("export_business", shop.tenant_id, str(tmp_path / "held.json"), held_only=True)
    removal.remove_business(shop.tenant_id, confirm=name)
    assert rows_left(shop.tenant_id) == {}


@pytest.mark.django_db
def test_removal_is_refused_unless_the_business_has_gone(shop):  # noqa: F811
    name = Tenant.objects.get(pk=shop.tenant_id).name
    before = rows_left(shop.tenant_id)

    with pytest.raises(removal.RemovalRefused, match="lives here"):
        removal.remove_business(shop.tenant_id, confirm=name)
    freeze.freeze(shop.tenant_id)
    with pytest.raises(removal.RemovalRefused, match="lives here"):
        removal.remove_business(shop.tenant_id, confirm=name)
    freeze.mark_moved(shop.tenant_id, "https://cloud.example")
    with pytest.raises(removal.RemovalRefused, match="kept for 30 days"):
        removal.remove_business(shop.tenant_id, confirm=name)
    move_away_again = timezone.now() - timedelta(days=29)
    Tenant.objects.filter(pk=shop.tenant_id).update(moved_at=move_away_again)
    with pytest.raises(removal.RemovalRefused, match="kept for 30 days"):
        removal.remove_business(shop.tenant_id, dry_run=True)
    with pytest.raises(removal.RemovalRefused, match="name exactly"):
        removal.remove_business(shop.tenant_id, confirm="Something else")
    with pytest.raises(removal.RemovalRefused, match="--confirm"):
        removal.remove_business(shop.tenant_id)

    after = rows_left(shop.tenant_id)
    # Freezing and marking were recorded; nothing was taken away.
    assert all(after[table] >= count for table, count in before.items())


def package_at(path, tenant_id):
    with open(path, "w+b") as out:
        package.export_package(tenant_id, out)
    return str(path)


def sell_at_the_new_server(shop, path):  # noqa: F811
    """One database stands in for the new server: open the business again, sell, freeze and
    export it there, then leave this copy as the old one: moved and frozen."""
    moved = Tenant.objects.get(pk=shop.tenant_id)
    with platform_scope():
        Tenant.objects.filter(pk=shop.tenant_id).update(moved_to="", status=Tenant.Status.ACTIVE)
    gum = product(shop.client, "Gum", "1.00", stock=10, branch=shop.branch_id)
    till = Till(shop.client, shop.register_id)
    till.seq = 100
    assert till.push(till.sale([(gum, 1)]))["results"][0]["status"] == "accepted"
    freeze.freeze(shop.tenant_id)
    package_at(path, shop.tenant_id)
    with platform_scope():
        Tenant.objects.filter(pk=shop.tenant_id).update(
            moved_to=moved.moved_to, moved_at=moved.moved_at
        )
    return str(path)


@pytest.mark.django_db
def test_going_back_replaces_the_old_copy_with_the_new_servers(shop, tmp_path):  # noqa: F811
    name = Tenant.objects.get(pk=shop.tenant_id).name
    move_away(shop.tenant_id, days=3)
    path = sell_at_the_new_server(shop, tmp_path / "back.zip")

    removal.take_back(path, dry_run=True)
    assert Tenant.objects.get(pk=shop.tenant_id).moved_to == "https://cloud.example"

    done = removal.take_back(path, confirm=name)
    assert done["imported"]["ok"]
    connection.check_constraints()
    tenant = Tenant.objects.get(pk=shop.tenant_id)
    assert (tenant.moved_to, tenant.moved_at, tenant.status) == ("", None, "write_frozen")
    opened = finish_move(shop.tenant_id)
    assert opened["password"] and Tenant.objects.get(pk=shop.tenant_id).status == "active"
    with tenant_context(shop.tenant_id):
        assert Sale.objects.count() == 4
        assert verify_chain(shop.tenant_id)


@pytest.mark.django_db
def test_going_back_is_refused_when_something_could_be_lost(shop, tmp_path):  # noqa: F811
    name = Tenant.objects.get(pk=shop.tenant_id).name
    open_package = package_at(tmp_path / "open.zip", shop.tenant_id)
    freeze.freeze(shop.tenant_id)
    before_move = package_at(tmp_path / "before.zip", shop.tenant_id)
    with pytest.raises(removal.RemovalRefused, match="has not moved"):
        removal.take_back(before_move, confirm=name)
    freeze.mark_moved(shop.tenant_id, "https://cloud.example")
    rows = rows_left(shop.tenant_id)

    with pytest.raises(removal.RemovalRefused, match="older than the move"):
        removal.take_back(before_move, confirm=name)
    with pytest.raises(removal.RemovalRefused, match="Freeze the business"):
        removal.take_back(open_package, confirm=name)
    with pytest.raises(removal.RemovalRefused, match="name exactly"):
        removal.take_back(before_move, confirm="Other")
    assert rows_left(shop.tenant_id) == rows
