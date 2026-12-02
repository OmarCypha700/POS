# ADR-036: Single-device local mode is a client with a local store; Django is PostgreSQL-only

**Status:** Proposed

## Existing decision
ADR-017: "Local single-device database — SQLite may be used after workload validation."

## Problem
If this means Django running on SQLite on the device, then Python and Django must be bundled into desktop or mobile apps, and every query must work on both PostgreSQL and SQLite. That gives up `select_for_update`, RLS, partial indexes and other PostgreSQL features that stock and financial integrity rely on.

## Recommendation
A single-device installation is the PWA, Capacitor or Electron client with its local store (Dexie, or SQLite in Capacitor per ADR-006), registered to a cloud tenant (ADR-046). SQLite under ADR-017 therefore means a client-side store, not a Django database. Django supports PostgreSQL only, and tests run on PostgreSQL.

## Impact
Narrows ADR-017. A customer who needs a fully local installation with no cloud uses the local-server mode (ADR-018), even with one till.

## Implementation note (M1, 30 Nov 2026)
By product-owner decision, **development currently runs on SQLite**; PostgreSQL will be added later. Until then the backend code stays portable: no PostgreSQL-only column types (scope lists are JSON, not arrays), and append-only triggers have both SQLite and PostgreSQL variants (`apps/platform_core/db.py`). PostgreSQL-dependent work (RLS spike S5, separate runtime/migration DB roles, Docker Compose stack) is deferred until PostgreSQL is introduced. Production remains PostgreSQL-only, as this ADR states.
