"""What the runtime database role may do (step 8.2, doc 07 §4.2, ADR-041, ADR-055).

A hosted installation has two PostgreSQL roles per customer database:

- the migration role owns the tables and runs `migrate` (it alone may change the schema);
- the runtime role is what the app connects as. It owns nothing, so row-level security
  always binds it (platform_core.rls).

After every migrate run by the migration role, `apply_runtime_grants` gives the runtime role
exactly this:
- read and write on data;
- no UPDATE or DELETE on append-only tables (ledgers and audit; the same tables whose
  triggers forbid it, so the two can't drift apart);
- read-only on Django's migration record;
- sequences for ids;
- nothing on the schema itself.

It runs when DB_RUNTIME_ROLE is set (the migrate job's settings). Creating the roles, their
passwords and pg_hba rules is provisioning's job (step 8.5), done with the server's admin role.
"""

import re

from django.conf import settings

_ROLE = re.compile(r"^[a-z_][a-z0-9_]{2,62}$")
READ_ONLY_TABLES = ("django_migrations",)


class RoleError(ValueError):
    pass


def append_only_tables(connection):
    """Tables with the append-only trigger (platform_core.db)."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = current_schema() AND NOT t.tgisinternal "
            "AND t.tgname = c.relname || '_append_only' ORDER BY 1"
        )
        return [row[0] for row in cursor.fetchall()]


def runtime_grants(runtime_role, *, append_only, schema="public"):
    """The statements, in order. Pure: tested without a database."""
    if not _ROLE.match(runtime_role or ""):
        raise RoleError(f"Not a valid role name: {runtime_role!r}")
    role, ns = f'"{runtime_role}"', f'"{schema}"'
    statements = [
        f"REVOKE ALL ON SCHEMA {ns} FROM PUBLIC",
        f"REVOKE CREATE ON SCHEMA {ns} FROM {role}",
        f"GRANT USAGE ON SCHEMA {ns} TO {role}",
        f"REVOKE ALL ON ALL TABLES IN SCHEMA {ns} FROM {role}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {ns} TO {role}",
        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {ns} TO {role}",
    ]
    for table in [*append_only, *READ_ONLY_TABLES]:
        if not re.match(r"^[a-z_][a-z0-9_]{0,62}$", table):
            raise RoleError(f"Unexpected table name: {table!r}")
        verbs = "UPDATE, DELETE" if table in append_only else "INSERT, UPDATE, DELETE"
        statements.append(f'REVOKE {verbs} ON {ns}."{table}" FROM {role}')
    return statements


def apply_runtime_grants(connection, runtime_role=None):
    """Apply the grants on this connection's database. Returns the statements run."""
    runtime_role = runtime_role or getattr(settings, "DB_RUNTIME_ROLE", "")
    if connection.vendor != "postgresql" or not runtime_role:
        return []
    statements = runtime_grants(runtime_role, append_only=append_only_tables(connection))
    with connection.cursor() as cursor:
        for sql in statements:
            cursor.execute(sql)
    return statements
