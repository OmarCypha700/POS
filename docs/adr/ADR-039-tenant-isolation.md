# ADR-039: Tenant isolation mechanism

**Status:** Proposed · **Validated by:** spike S5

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

## Implementation status (M1, 30 Nov 2026)
Items 1, 2, 3 and 5 are implemented: `TenantContext` set only by `DeviceTokenAuthentication`; `TenantScopedManager` raises `TenantContextMissing` when no tenant is set; route-enumerating isolation tests in `backend/tests/test_tenant_isolation.py`. Item 4 (RLS) is **deferred** because development runs on SQLite (see ADR-036 note). Spike S5 runs when PostgreSQL is added.
