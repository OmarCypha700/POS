"""Database helpers that must work on SQLite (development) and PostgreSQL (production)."""

from contextlib import contextmanager

from django.db import migrations

# Step 9.5: the one exception. Removing a whole business from an installation (the old copy
# 30 days after a move) may delete its rows. It takes both: the transaction names that
# business, and the connection is the tables' owner. The runtime role owns nothing and has
# no DELETE on these tables at all.
REMOVING_SETTING = "acpos.removing_tenant"
_FUNCTION = (
    "CREATE OR REPLACE FUNCTION acpos_forbid_modification() RETURNS trigger "
    "LANGUAGE plpgsql AS $$ BEGIN "
    "IF TG_OP = 'DELETE' AND current_setting('acpos.removing_tenant', true) = OLD.tenant_id::text "
    "AND pg_has_role(current_user, (SELECT relowner FROM pg_class WHERE oid = TG_RELID), 'USAGE') "
    "THEN RETURN OLD; END IF; "
    "RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END; $$;"
)


def can_remove(connection, tables):
    """May this connection remove a business's rows from all `tables`? On PostgreSQL only the
    tables' owner (the migration role) may; SQLite has no roles."""
    if connection.vendor != "postgresql":
        return True
    with connection.cursor() as cursor:
        for table in tables:
            cursor.execute(
                "SELECT pg_has_role(current_user, relowner, 'USAGE') "
                "FROM pg_class WHERE oid = to_regclass(%s)",
                [table],
            )
            if not cursor.fetchone()[0]:
                return False
    return True


@contextmanager
def removing_business(connection, tenant_id, append_only):
    """Inside a transaction: let the `append_only` tables lose this business's rows, and only
    for as long as the block runs. A failure rolls the whole transaction back."""
    if not connection.in_atomic_block:
        raise RuntimeError("A business is removed inside one transaction.")
    with connection.cursor() as cursor:
        if connection.vendor == "postgresql":
            cursor.execute("SELECT set_config(%s, %s, true)", [REMOVING_SETTING, str(tenant_id)])
            yield
            cursor.execute("SELECT set_config(%s, '', true)", [REMOVING_SETTING])
        else:
            for table in append_only:
                cursor.execute(f"DROP TRIGGER IF EXISTS {table}_no_delete")
            yield
            for table in append_only:
                cursor.execute(
                    f"CREATE TRIGGER IF NOT EXISTS {table}_no_delete BEFORE DELETE ON {table} "
                    f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;"
                )


def replace_trigger_function(schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        # No parameters: keep psycopg from reading '%' as a placeholder.
        schema_editor.execute(_FUNCTION, params=None)


def _create_triggers(schema_editor, table):
    """Idempotent: safe to run again after a table rebuild."""
    vendor = schema_editor.connection.vendor
    if vendor == "sqlite":
        for op in ("UPDATE", "DELETE"):
            schema_editor.execute(
                f"CREATE TRIGGER IF NOT EXISTS {table}_no_{op.lower()} BEFORE {op} ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;"
            )
    elif vendor == "postgresql":
        replace_trigger_function(schema_editor)
        schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_append_only ON {table};")
        schema_editor.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION acpos_forbid_modification();"
        )
    else:
        raise NotImplementedError(f"append-only triggers not defined for {vendor}")


def _drop_triggers(schema_editor, table):
    vendor = schema_editor.connection.vendor
    if vendor == "sqlite":
        for op in ("update", "delete"):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_no_{op};")
    elif vendor == "postgresql":
        schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_append_only ON {table};")


def append_only_operation(table):
    """Migration operation adding triggers that reject UPDATE and DELETE on a table.

    Used for audit and ledger tables (ADR-032, ADR-041). On PostgreSQL the runtime DB role
    will additionally lack UPDATE/DELETE privileges once separate roles are introduced.
    """
    return migrations.RunPython(
        lambda apps, se: _create_triggers(se, table),
        lambda apps, se: _drop_triggers(se, table),
    )


def reapply_append_only_operation(table):
    """Put the triggers back after a schema change on an append-only table.

    IMPORTANT: on SQLite, most AlterField/AddField/RemoveField operations rebuild the table,
    which silently drops its triggers. Every migration that changes an append-only table must
    end with this operation. tests/test_architecture.py checks the triggers exist.
    """
    return migrations.RunPython(
        lambda apps, se: _create_triggers(se, table), migrations.RunPython.noop
    )


def append_only_triggers_present(connection, table):
    """True if both UPDATE and DELETE are blocked on `table`."""
    with connection.cursor() as cursor:
        if connection.vendor == "sqlite":
            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = %s",
                [table],
            )
            names = {row[0] for row in cursor.fetchall()}
            return {f"{table}_no_update", f"{table}_no_delete"} <= names
        if connection.vendor == "postgresql":
            cursor.execute(
                "SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                "WHERE c.relname = %s AND t.tgname = %s AND NOT t.tgisinternal",
                [table, f"{table}_append_only"],
            )
            return cursor.fetchone() is not None
    return False
