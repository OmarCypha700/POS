# 09 — M1 Implementation Report (Phase 1, Core Platform Foundation)

**Date:** 30 November 2026
**Status:** M1 implemented for review. Not committed to git yet.

## 1. What was built

**Backend** (`backend/`, Django 5.2 LTS + DRF):

| Module | Contents |
|---|---|
| `platform_core` | UUIDv7 ids; request-scoped tenant context; `TenantOwnedModel` with a scoped manager that fails loudly without a tenant; `MoneyField` (Decimal); RFC 9457 problem+json errors; the `HasPolicy` permission hook; JSON logging with correlation id; health/ready endpoints; append-only trigger helper |
| `audit` | Append-only `AuditEvent` with a per-tenant hash chain, DB triggers blocking UPDATE/DELETE, chain verification, read API |
| `subscriptions` | Plans, entitlements and per-tenant overrides as data; `check_limit()` / `feature()`; seeded placeholder plans |
| `organisations` | Tenant, organisation, branch, outlet, register; services enforce plan limits and write audit events; scope-filtered APIs |
| `accounts` | User (email or phone, Ghana numbers normalised to +233), membership, device, device tokens (hashed, 15-min access, rotating 30-day refresh, reuse detection revokes the session), login/refresh/logout/me, device list and revoke |
| `access_control` | Permission catalogue (from each module's `policies.py`), roles, scoped assignments (business/branch/register), evaluator, 9 role templates copied per tenant, escalation guard, member and role APIs |
| `onboarding` | Sign-up: tenant, organisation, free plan, roles, owner, first branch, first register and device in one transaction. Open in `shared` mode; only the first business in `dedicated`/`local`/`hybrid` |

API: 25 paths, documented in `contracts/openapi.yaml` (generated, validated, no warnings). Error codes: `contracts/errors.json`.

**Frontend** (`frontend/`, Next.js 16.4 JavaScript, static export, Tailwind 4, shadcn/ui):
- Sign-up, sign-in (including the choose-a-business case) and the business setup screen (branches, registers, add forms shown only to permitted roles).
- API client with bearer tokens, a single-flight refresh-and-retry, and problem+json → `ApiError` with stable codes.
- Session store behind an interface (localStorage now, Dexie in Phase 2) with a UUIDv7 installation id.

**CI** (`.github/workflows/`): ruff, ruff format, import-linter layering, migrations check, pytest, OpenAPI drift check, and for the frontend a no-TypeScript check, ESLint, Vitest and the static build.

## 2. Acceptance criteria

| # | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | Owner can sign up, create a business with a branch and register, log in, register a device | **Met** | `tests/test_signup_and_auth.py`; also checked by hand in the browser (sign-up → dashboard → add branch/register → sign out → sign in by phone) |
| 2 | Tenant A gets 404 for every tenant-B resource; test enumerates all URL patterns | **Met** | `tests/test_tenant_isolation.py` discovers routes from the URL resolver; a new detail route without fixture coverage fails the test |
| 3 | Cashier denied owner-only endpoints; test fails if a view lacks a policy declaration | **Met** | `tests/test_rbac.py`, `tests/test_policy_coverage.py` |
| 4 | Changes write AuditEvents; app DB role cannot UPDATE/DELETE audit rows | **Partly met** | Audit coverage, raw-SQL UPDATE/DELETE blocked by triggers, hash chain verified: `tests/test_audit.py`. The separate least-privilege DB role needs PostgreSQL (deferred, ADR-041 note) |
| 5 | Entitlement limits come from plan data | **Met** | `tests/test_entitlements.py` changes plan data and per-tenant overrides and observes the effect |
| 6 | OpenAPI generated, committed, CI fails on drift | **Met locally; CI not yet run** | `contracts/openapi.yaml`; the workflow step diffs after regeneration. Runs once the repo is pushed |
| 7 | No TypeScript; money is Decimal | **Met** | `tests/test_architecture.py` (also checks UUID primary keys and scoped managers); a CI step for the frontend |
| 8 | `docker compose up` works from a clean clone | **Not done** | Deferred with PostgreSQL (product-owner decision to develop on SQLite). Manual run steps are in the README instead |
| 9 | Spikes S1 and S5 written up | **S1 partial, S5 deferred** | ADR-033 note (static export proven; Capacitor/Electron runtime not yet tested); ADR-039 note (RLS needs PostgreSQL) |

Test results at the time of writing: backend **60 passed**; frontend **7 passed**; ruff, ruff format, import-linter, `makemigrations --check`, ESLint and `next build` all clean.

## 3. Deviations from the plan

1. **SQLite for development** (product-owner decision, 30 Nov 2026). The code is kept portable; PostgreSQL-specific work is listed in §4.
2. **Module layering changed:** `audit` and `subscriptions` sit below `organisations`, and a new `onboarding` app sits on top (doc 05 §2).
3. **Free plan values are placeholders** (`apps/subscriptions/services.py: SEED_PLANS`): 1 branch, 1 register, 2 staff, 2 devices. The product owner sets real values; they live in the database.
4. **Idempotency-Key handling** (doc 05 §5) is not in M1. It arrives with the sync API in Phase 2, where retried writes first occur.

## 4. Remaining risks and next steps

| Item | Action |
|---|---|
| PostgreSQL not yet in use: RLS (S5), runtime DB role, Compose stack, `select_for_update` behaviour | Introduce PostgreSQL before Phase 2's sync work, since sync concurrency tests need it |
| Capacitor/Electron runtime of the static bundle unverified | Validate with S3 in Phase 2 |
| Segment-prefetch 404s on plain static hosting | Decide on a host rewrite or disabling segment prefetch (ADR-033 note) |
| Tokens in localStorage | Moves to IndexedDB/secure storage in Phase 2 (doc 08 §3) |
| Fonts are fetched from Google at build time (`next/font`) | Builds need internet; served from the bundle at runtime. Self-host if offline builds are required |
| Plan values and role-template contents are drafts | Product owner to review `SEED_PLANS` and `apps/access_control/templates.py` |
