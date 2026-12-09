"""Step 8.2 (ADR-039 as amended, spike S5): PostgreSQL row-level security as the second lock
behind the scoped managers, and what the runtime database role may do.

The PostgreSQL tests run with ACPOS_DB=postgres (`pytest -m postgres`). There, the test
settings force the policies onto the test role (RLS_FORCE), so the whole suite runs under
them, as a hosted runtime role would.
"""

import pytest
from django.db import DatabaseError, connection, transaction

from apps.organisations.models import Organisation
from apps.platform_core import rls, roles
from apps.platform_core.context import platform_scope, tenant_context

from .sync_helpers import Till, product

on_postgres = pytest.mark.skipif(
    connection.vendor != "postgresql", reason="row-level security is PostgreSQL only"
)


def _count(sql, params=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchone()[0]


# ---------------------------------------------------------------- any database


def test_an_id_another_business_used_is_refused_cleanly_not_with_a_server_error(make_business):
    """Before step 8.2 only expenses checked across businesses; a sale or customer id
    already used by another business reached the unique index and failed the whole batch."""
    a, b = make_business("A"), make_business("B")
    ta, tb = Till(a.client, a.register_id), Till(b.client, b.register_id)
    milo_a = product(a.client, stock="5", branch=a.branch_id)
    milo_b = product(b.client, stock="5", branch=b.branch_id)
    first = ta.sale([(milo_a, 1)], tendered="50.00")
    assert ta.push_one(first)["status"] == "accepted"
    sale_id = first["payload"]["sale"]["id"]

    again = tb.push_one(tb.sale([(milo_b, 1)], tendered="50.00", sale_id=sale_id))
    assert (again["status"], again["error_code"]) == ("rejected", "sale_id_conflict")
    # The same words as for a clash inside the business: nothing about A is revealed.
    assert "another business" not in again["error_detail"].lower()
    # B's till carries on.
    assert tb.push_one(tb.sale([(milo_b, 1)], tendered="50.00"))["status"] == "accepted"


def test_the_runtime_role_gets_data_access_only():
    statements = roles.runtime_grants(
        "acpos_kumasi_app", append_only=["audit_auditevent", "inventory_stockmovement"]
    )
    text = "\n".join(statements)
    assert 'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA "public"' in text
    assert 'REVOKE CREATE ON SCHEMA "public" FROM "acpos_kumasi_app"' in text
    assert 'REVOKE UPDATE, DELETE ON "public"."audit_auditevent" FROM "acpos_kumasi_app"' in text
    assert 'REVOKE UPDATE, DELETE ON "public"."inventory_stockmovement"' in text
    assert 'REVOKE INSERT, UPDATE, DELETE ON "public"."django_migrations"' in text
    # Grants come before the revokes that narrow them.
    assert text.index("GRANT SELECT, INSERT") < text.index("REVOKE UPDATE, DELETE")
    assert "TRUNCATE" not in text and "ALL PRIVILEGES" not in text


@pytest.mark.parametrize("role", ["", "Robert'); DROP TABLE x;--", "a", "public role"])
def test_a_bad_role_name_is_refused(role):
    with pytest.raises(roles.RoleError):
        roles.runtime_grants(role, append_only=[])


@pytest.mark.django_db
def test_nothing_happens_on_sqlite():
    if connection.vendor == "postgresql":
        pytest.skip("SQLite only")
    assert rls.apply_policies(connection) == []
    assert rls.missing_policies(connection) == []
    assert roles.apply_runtime_grants(connection, "acpos_app") == []


# ---------------------------------------------------------------- PostgreSQL


@pytest.fixture
def two_businesses(make_business):
    a, b = make_business("A"), make_business("B")
    with platform_scope():
        org_a = Organisation.all_tenants.get(tenant_id=a.tenant_id)
        org_b = Organisation.all_tenants.get(tenant_id=b.tenant_id)
    return a, b, org_a, org_b


@pytest.mark.postgres
@pytest.mark.django_db
@on_postgres
def test_every_tenant_table_has_its_policies_and_tests_force_them():
    assert rls.missing_policies(connection) == []
    state = rls.policy_state(connection)
    tables = rls.tenant_tables(connection)
    assert len(tables) >= 60
    assert all(state[t]["forced"] for t, _ in tables)
    # Role templates are the shared rows: readable by every business.
    assert ("access_control_role", True) in tables
    assert rls.SHARED_READ_POLICY in state["access_control_role"]["policies"]


@pytest.mark.postgres
@pytest.mark.django_db
@on_postgres
def test_a_bypassed_scoped_manager_still_sees_only_its_own_business(two_businesses):
    a, _b, org_a, org_b = two_businesses
    with tenant_context(a.tenant_id):
        # all_tenants skips the scoped manager on purpose: the database still filters.
        assert list(Organisation.all_tenants.values_list("pk", flat=True)) == [org_a.pk]
        assert not Organisation.all_tenants.filter(pk=org_b.pk).exists()
        assert _count("SELECT count(*) FROM organisations_organisation") == 1
        assert (
            _count("SELECT count(*) FROM organisations_organisation WHERE id = %s", [org_b.pk]) == 0
        )


@pytest.mark.postgres
@pytest.mark.django_db
@on_postgres
def test_with_no_business_in_scope_nothing_is_visible(two_businesses):
    assert _count("SELECT count(*) FROM organisations_organisation") == 0
    assert _count("SELECT count(*) FROM accounts_membership") == 0
    with platform_scope():
        assert _count("SELECT count(*) FROM organisations_organisation") == 2


@pytest.mark.postgres
@pytest.mark.django_db
@on_postgres
def test_a_row_cannot_be_written_into_another_business(two_businesses):
    a, b, _org_a, org_b = two_businesses
    with tenant_context(a.tenant_id):
        with pytest.raises(DatabaseError, match="row-level security"), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE organisations_organisation SET tenant_id = %s WHERE tenant_id = %s",
                    [b.tenant_id, a.tenant_id],
                )
        # Changing B's row from A touches nothing: it can't even be seen.
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE organisations_organisation SET legal_name = 'taken' WHERE id = %s",
                [org_b.pk],
            )
            assert cursor.rowcount == 0
    with platform_scope():
        assert Organisation.all_tenants.get(pk=org_b.pk).legal_name != "taken"


@pytest.mark.postgres
@pytest.mark.django_db
@on_postgres
def test_the_scope_is_sent_once_per_change_and_again_after_a_rollback(two_businesses):
    a, _b, org_a, _org_b = two_businesses
    with tenant_context(a.tenant_id):
        before = connection.rls_syncs
        for _ in range(5):
            assert Organisation.all_tenants.filter(pk=org_a.pk).exists()
        assert connection.rls_syncs - before <= 1

        # A rollback undoes a set_config made inside it; the connection must notice.
        with pytest.raises(RuntimeError), transaction.atomic():
            with tenant_context(_b.tenant_id):
                Organisation.all_tenants.count()
            raise RuntimeError
        assert Organisation.all_tenants.filter(pk=org_a.pk).exists()


@pytest.mark.postgres
@pytest.mark.django_db
@on_postgres
def test_append_only_tables_are_found_from_their_triggers():
    tables = set(roles.append_only_tables(connection))
    assert {
        "audit_auditevent",
        "inventory_stockmovement",
        "customers_customerledgerentry",
        "expenses_expense",
        "cash_management_cashmovement",
        "approvals_approvaldecision",
    } <= tables
