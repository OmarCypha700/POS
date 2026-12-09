# ADR-039: Tenant isolation mechanism

**Status:** Accepted (amended 8 Dec 2026) · **Validated by:** spike S5

## Problem
ADR-012 and Spec §5 require strict isolation but do not say how.

## Recommendation
1. The tenant is resolved only from the authenticated token and set in a request-scoped `TenantContext`.
2. `TenantOwnedModel.objects` is a manager that requires the tenant context and filters by it. Unscoped access goes through an explicit `all_tenants` manager, used only in platform code and audited.
3. All reads go through module `selectors`; foreign IDs return 404.
4. Defence in depth: PostgreSQL row-level security policies on tenant-owned tables using `current_setting('app.tenant_id')`, set per transaction with `SET LOCAL` so it is safe with PgBouncer in transaction mode. S5 confirms the overhead and pooling behaviour. If RLS proves unworkable, the isolation tests remain the main guard and this ADR is amended.
5. An automated test enumerates every URL pattern with a foreign-tenant token.

## Impact
Phase 1. Dedicated instances run the same code with one tenant.

## Amendment from spike S5 (8 Dec 2026, step 8.0)

**Accepted** by the product owner on 8 Dec 2026. RLS is workable ([spikes/S5-row-level-security.md](../spikes/S5-row-level-security.md)). The whole suite ran under forced policies on PostgreSQL 18. No row from another business became visible, and the policy costs nothing measurable on an indexed lookup. Item 4 changes as follows:
- **Session-level `app.tenant_id` / `app.platform`, synced per connection and cached.** The cache is cleared on rollback and close. We run no transaction pooler (ADR-055). `SET LOCAL` per transaction is kept for if PgBouncer in transaction mode is ever added.
- **Default deny:** with no tenant and no platform scope, nothing is visible. Shared platform rows (`tenant_id` NULL, the role templates) are readable by all and writable only in platform scope.
- **The runtime role is subject to the policies, and the migration role owns the tables and bypasses them.** Tests force the policies.
- **Every deliberate cross-business path runs in `platform_scope()`**: token lookups, payment webhooks, import, the audit chain check, shared-account checks, ID-collision checks in sync, local status and backups.

**Built in step 8.2 (8 Dec 2026):** `apps/platform_core/rls.py` (policies applied after every migrate), the `apps.platform_core.postgres` backend (scope cached per connection), `apps/platform_core/roles.py` (runtime grants when `DB_RUNTIME_ROLE` is set), and `backend/tests/test_row_level_security.py`. The full suite passes on PostgreSQL 18 with the policies forced. The runtime role itself is first applied on staging (step 8.5).

## Implementation status (M1, 30 Nov 2026)
Items 1, 2, 3 and 5 are implemented: `TenantContext` set only by `DeviceTokenAuthentication`; `TenantScopedManager` raises `TenantContextMissing` when no tenant is set; route-enumerating isolation tests in `backend/tests/test_tenant_isolation.py`. Item 4 (RLS) is **deferred** because development runs on SQLite (see ADR-036 note). Spike S5 runs when PostgreSQL is added.
