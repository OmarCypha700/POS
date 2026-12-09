"""PostgreSQL with row-level security (step 8.2, ADR-039 as amended, spike S5).

Django's own PostgreSQL backend, plus one thing: before a query runs, the connection tells
PostgreSQL which business is in scope (`app.tenant_id`) and whether platform code is running
(`app.platform`), so the RLS policies (`platform_core.rls`) can hide every other business's
rows even if a query forgets to filter.

The values come from the request context (`platform_core.context`) and are sent only when
they change: one `set_config` per change, not per query (S5: setting it before every query
cost about 13%). PostgreSQL undoes a `set_config` made inside a transaction that rolls back,
so a rollback clears what this connection believes it has sent.
"""

from django.db.backends.postgresql import base

from ..context import current_tenant_id, in_platform_scope

_SYNC = "SELECT set_config('app.tenant_id', %s, false), set_config('app.platform', %s, false)"


# Transaction control runs as it is: SET TRANSACTION must be a transaction's first
# statement, and after an error only ROLLBACK (TO SAVEPOINT) is accepted.
_TRANSACTION_CONTROL = ("SET TRANSACTION", "SAVEPOINT", "RELEASE", "ROLLBACK", "BEGIN", "COMMIT")


def _is_transaction_control(sql):
    return sql.lstrip()[:15].upper().startswith(_TRANSACTION_CONTROL)


class DatabaseWrapper(base.DatabaseWrapper):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._rls_sent = None
        self.rls_syncs = 0  # how many times the scope was sent (tests check it stays small)
        self.execute_wrappers.append(self._sync_rls)

    def _sync_rls(self, execute, sql, params, many, context):
        wanted = (current_tenant_id(), in_platform_scope())
        if wanted != self._rls_sent and not _is_transaction_control(sql):
            tenant, platform = wanted
            # A plain cursor of its own: the query's cursor may be a server-side one
            # (QuerySet.iterator()), which would turn this into a DECLARE.
            with self.connection.cursor() as cursor:
                cursor.execute(_SYNC, [str(tenant) if tenant else "", "on" if platform else "off"])
            self._rls_sent = wanted
            self.rls_syncs += 1
        return execute(sql, params, many, context)

    # What PostgreSQL remembers is undone by these; forget what was sent.
    def get_new_connection(self, conn_params):
        self._rls_sent = None
        return super().get_new_connection(conn_params)

    def _rollback(self):
        try:
            return super()._rollback()
        finally:
            self._rls_sent = None

    def _savepoint_rollback(self, sid):
        try:
            return super()._savepoint_rollback(sid)
        finally:
            self._rls_sent = None

    def _close(self):
        try:
            return super()._close()
        finally:
            self._rls_sent = None
