"""Append-only tables: triggers that refuse UPDATE and DELETE, on SQLite (development) and
PostgreSQL (production). The same approach as the POS backend, written again here because the
control centre shares no code with it (ADR-058)."""

from django.db import migrations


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
        schema_editor.execute(
            "CREATE OR REPLACE FUNCTION cc_forbid_modification() RETURNS trigger "
            "LANGUAGE plpgsql AS $$ BEGIN "
            "RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END; $$;",
            params=None,  # no parameters: keep psycopg from reading '%' as a placeholder
        )
        schema_editor.execute(f"DROP TRIGGER IF EXISTS {table}_append_only ON {table};")
        schema_editor.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION cc_forbid_modification();"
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

    Used for the staff log and support notes.
    """
    return migrations.RunPython(
        lambda apps, se: _create_triggers(se, table),
        lambda apps, se: _drop_triggers(se, table),
    )


def reapply_append_only_operation(table):
    """Put the triggers back after a schema change on an append-only table.

    IMPORTANT: on SQLite, most AlterField/AddField/RemoveField operations rebuild the table,
    which silently drops its triggers. Every migration that changes an append-only table must
    end with this operation. tests/test_append_only.py checks the triggers exist.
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
