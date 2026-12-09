"""Row-level security policies on every tenant-owned table (step 8.2, ADR-039, spike S5).

After every `migrate`, each table with a `tenant_id` column gets:

- `acpos_tenant_v1`: a row is visible and writable only when its tenant is the one in
  scope (`app.tenant_id`), or when platform code runs (`app.platform = 'on'`). With neither,
  nothing is visible: a query that escapes the scoped managers finds no rows.
- `acpos_shared_read_v1` (only where `tenant_id` may be empty, e.g. role templates): rows
  that belong to no business are readable by all, writable only by platform code.

PostgreSQL applies policies to every role except the tables' owner. The runtime role owns
nothing, so they apply to it; the migration role owns the tables and is not held back, so
migrations work as before. Tests set RLS_FORCE so the policies apply to their (owner) role
too. SQLite has no RLS: nothing happens there.

Changing a policy means a new name (`_v2`): existing names are left alone.
"""

from django.conf import settings

TENANT_POLICY = "acpos_tenant_v1"
SHARED_READ_POLICY = "acpos_shared_read_v1"
_IN_SCOPE = (
    "current_setting('app.platform', true) = 'on' "
    "OR tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid"
)


def tenant_tables(connection):
    """[(table, nullable)] for every table in the schema with a tenant_id column."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.table_name, c.is_nullable = 'YES' FROM information_schema.columns c "
            "JOIN information_schema.tables t USING (table_schema, table_name) "
            "WHERE c.table_schema = current_schema() AND c.column_name = 'tenant_id' "
            "AND t.table_type = 'BASE TABLE' ORDER BY 1"
        )
        return cursor.fetchall()


def policy_state(connection):
    """{table: {"enabled", "forced", "policies"}} for the tenant tables."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
            "coalesce(array_agg(p.policyname) FILTER (WHERE p.policyname IS NOT NULL), '{}') "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "LEFT JOIN pg_policies p ON p.schemaname = n.nspname AND p.tablename = c.relname "
            "WHERE n.nspname = current_schema() AND c.relkind = 'r' "
            "GROUP BY c.relname, c.relrowsecurity, c.relforcerowsecurity"
        )
        return {
            name: {"enabled": enabled, "forced": forced, "policies": set(policies)}
            for name, enabled, forced, policies in cursor.fetchall()
        }


def apply_policies(connection, *, force=None):
    """Make sure every tenant table has its policies. Idempotent; returns the tables changed."""
    if connection.vendor != "postgresql":
        return []
    force = getattr(settings, "RLS_FORCE", False) if force is None else force
    state = policy_state(connection)
    changed = []
    with connection.cursor() as cursor:
        for table, nullable in tenant_tables(connection):
            have = state.get(table, {"enabled": False, "forced": False, "policies": set()})
            quoted = connection.ops.quote_name(table)
            statements = []
            if not have["enabled"]:
                statements.append(f"ALTER TABLE {quoted} ENABLE ROW LEVEL SECURITY")
            if force and not have["forced"]:
                statements.append(f"ALTER TABLE {quoted} FORCE ROW LEVEL SECURITY")
            if TENANT_POLICY not in have["policies"]:
                statements.append(
                    f"CREATE POLICY {TENANT_POLICY} ON {quoted} "
                    f"USING ({_IN_SCOPE}) WITH CHECK ({_IN_SCOPE})"
                )
            if nullable and SHARED_READ_POLICY not in have["policies"]:
                statements.append(
                    f"CREATE POLICY {SHARED_READ_POLICY} ON {quoted} FOR SELECT "
                    "USING (tenant_id IS NULL)"
                )
            for sql in statements:
                cursor.execute(sql)
            if statements:
                changed.append(table)
    return changed


def apply_after_migrate(sender, using="default", **kwargs):
    """post_migrate receiver (connected in PlatformCoreConfig.ready): the policies, then the
    runtime role's grants when DB_RUNTIME_ROLE is set (platform_core.roles)."""
    from django.db import connections

    from .roles import apply_runtime_grants

    apply_policies(connections[using])
    apply_runtime_grants(connections[using])


def missing_policies(connection):
    """Tenant tables without RLS on or without their policies: should always be empty."""
    if connection.vendor != "postgresql":
        return []
    state = policy_state(connection)
    missing = []
    for table, nullable in tenant_tables(connection):
        have = state.get(table, {"enabled": False, "policies": set()})
        wanted = {TENANT_POLICY} | ({SHARED_READ_POLICY} if nullable else set())
        if not have["enabled"] or not wanted <= have["policies"]:
            missing.append(table)
    return missing
