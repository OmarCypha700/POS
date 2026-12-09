# 00 — Repository Assessment and Architecture Summary
## Alfa Calix Universal POS Platform

**Version:** 0.1 (Phase 0 draft for product-owner review)
**Date:** 30 November 2026
**Status:** Proposed — awaiting approval

Read this document first. It records what was found, what was decided during planning, where each required deliverable lives, and what is proposed as the first implementation milestone.

---

## 1. Repository assessment

| Item | Finding |
|---|---|
| `D:\POS Backend` | Empty, not a git repository (inspected 30 Nov 2026) |
| `D:\POS Frontend` | Empty, not a git repository |
| Existing code, dependencies, conventions | None. This is a greenfield project. |
| Source documents | PRD v2.0, Architecture Spec v2.0, Roadmap v2.0, Decisions Register v2.0, Claude Code prompt — copied unchanged into `docs/` (the prompt as `docs/CLAUDE-CODE-PROMPT.md` to avoid a number clash with doc 05) |

Because nothing exists, the repository structure in §5 is a proposal for a new codebase rather than an adaptation of an existing one.

## 2. Decisions confirmed during planning

| Decision | Outcome | Recorded in |
|---|---|---|
| Repository layout | **Monorepo at `D:\POS`** (named `D:\POS Backend` until 5 Dec 2026). `D:\POS Frontend` is not used. | ADR-045 |
| Free Mobile POS account model | **One-time online sign-up is required.** After that the app works offline. No account-less, device-only mode in the MVP. | ADR-046 |

The second decision simplifies the design: every device always belongs to a cloud tenant, so "offline mobile to cloud migration" becomes ordinary sync rather than a separate claim-and-import workflow.

## 3. Architecture summary

- **Modular monolith.** One Django + DRF project with domain apps (`backend/apps/`). Business rules live in each app's `services.py`; views and serializers stay thin. Apps call each other only through service functions. `import-linter` enforces the allowed dependency direction in CI.
- **One codebase, configured per deployment.** `DEPLOYMENT_MODE` = `shared` | `dedicated` | `local` | `hybrid`, plus plan entitlements held as data. Tenant scoping is always on; a dedicated instance holds exactly one tenant. Code paths and migration formats are identical everywhere.
- **Frontend.** Next.js in JavaScript, **client-rendered and built with `output: 'export'`**. The same static bundle serves the PWA, the Capacitor app and the Electron app. No server components that fetch data, route handlers, middleware or server actions (ADR-033).
- **Local data.** One JavaScript repository interface with a Dexie/IndexedDB adapter first (PWA and Electron). A Capacitor SQLite adapter follows after a plugin spike (ADR-034).
- **Sync.** Devices write immutable domain events to a local outbox in the same transaction as the local records. The server accepts batches, applies each event idempotently in a DB transaction and returns per-event acknowledgements. Downloads use a server-side monotonic `change_seq` cursor. Device clocks are never used for ordering.
- **Integrity.** Sales, payments, stock and cash are append-only ledgers corrected by reversal entries. Money is `Decimal(18,4)` with an ISO 4217 currency code (GHS default).
- **Security.** Backend-only authorisation through one policy function (`access_control.check(actor, permission, scope)`). Tenant isolation through scoped managers, with PostgreSQL row-level security as defence in depth subject to spike S5.

```text
 PWA (Dexie)     Capacitor (Dexie → SQLite after S3)     Electron (Dexie; hardware bridge later)
      \                       |                                   /
       +---------- same static Next.js JS bundle ----------------+
                              |  HTTPS, device-bound tokens
                  Django + DRF modular monolith  (/api/v1/, /api/v1/sync/)
                              |
                         PostgreSQL  (+ Redis/Celery from Phase 2)
```

## 4. Contradictions, omissions and risks found in the baseline

Summary only; each has a proposed ADR in [04-TECHNICAL-DECISIONS-REGISTER.md](04-TECHNICAL-DECISIONS-REGISTER.md) and [adr/](adr/).

| # | Issue | Proposed resolution |
|---|---|---|
| C1 | Next.js server features cannot run inside Capacitor or an offline Electron app, yet the spec leaves the rendering approach open until mobile packaging | Decide now: static-export SPA; Django is the only server (ADR-033) |
| C2 | Electron storage "SQLite or local data service" duplicates the PWA storage path | Electron reuses the Dexie adapter first (ADR-034) |
| C3 | "Local single-device SQLite" (ADR-017) implies bundling Python/Django onto a device and making Django support two databases | Single-device offline = client app + local store. Django stays PostgreSQL-only (ADR-036) |
| C4 | "Frontend contains no authoritative business rules" vs offline checkout that must compute totals and tax | Pure-JS calculation module for preview/offline; server recomputes and is authoritative; shared golden test vectors (ADR-043) |
| C5 | A single local PostgreSQL server for multi-till is a single point of failure | Tills keep a minimal offline cash-sale buffer that syncs to the LAN server with the same protocol (ADR-037, spike S7) |
| C6 | Hybrid mode says "define which system is authoritative" but does not define it | Authority table in doc 06 §9 |
| C7 | Offline receipt numbers vs possible GRA E-VAT server-issued invoice numbers | Reserve fiscal-number field and "pending fiscalisation" state; spike S11 |
| G1 | Device clocks untrusted, but reports need sale times | Store device time and server-received time; flag outliers (doc 06 §6) |
| G2 | Offline approvals (manager override with no connectivity) not designed | Signed offline-approval events (ADR-038) |
| G3 | Tenant isolation mechanism not specified | Scoped managers + tenant context + RLS defence in depth (ADR-039) |
| G4 | Authentication model not specified | Device-bound opaque revocable tokens (ADR-035) |
| G5 | Licensing arrives in Phase 8 but entitlements are needed in Phase 1/3 | In-app `subscriptions` module from Phase 1; signed offline licences later (ADR-040) |
| G6 | Audit protection only against "ordinary" modification | DB-privilege revoke plus per-tenant hash chain (ADR-041) |
| G7 | UUID version not specified | UUIDv7 (ADR-042) |
| G8 | No mechanism to share contracts between Python and JavaScript | JSON Schema + generated OpenAPI in `contracts/` (ADR-043) |
| G9 | Background jobs needed from Phase 2 but not scheduled | Celery + Redis introduced in Phase 2 (ADR-044) |
| G10 | Toolchain and repo layout unspecified | Monorepo, Python 3.12, Django 5.2 LTS, Node LTS, npm workspaces (ADR-045) |
| G11 | Phase 3 MVP lists "customers and basic debts, if included" | Product owner to confirm MVP scope (open question Q3 below) |

## 5. Proposed repository structure

```text
D:\POS\
  backend/                    Django project
    config/                   settings/{base,shared,dedicated,local,hybrid,test}.py, urls.py, asgi.py, wsgi.py
    apps/                     one Django app per domain module (created per phase, see doc 05 §2)
    tests/                    cross-module suites: tenant isolation, RBAC coverage, contract vectors
    pyproject.toml            ruff, pytest, import-linter configuration
  frontend/                   Next.js, JavaScript, static export, Tailwind CSS, shadcn/ui
    src/app/                  routes (client components)
    src/features/             checkout, catalogue, inventory, customers, payments, pricing, labels, reports, settings
    src/components/           shared UI
    src/domain/               pure-JS calculation rules (totals, tax, rounding) shared by preview and offline
    src/offline/repo/         repository interface + dexie adapter (+ sqlite adapter later)
    src/offline/outbox/       outbox writer and state machine
    src/offline/sync/         push/pull worker, retry, status store
    src/services/api/         API client (token handling, idempotency keys)
  electron/                   main.js, preload.js, ipc/, hardware/ (Phase 7)
  mobile/                     Capacitor configuration (after spikes S1, S3)
  contracts/
    openapi.yaml              generated by drf-spectacular, committed, drift-checked in CI
    sync/                     JSON Schema per sync event type
    test-vectors/             golden calculation cases run by pytest and Vitest
  deploy/
    compose/                  dev stack; per-customer stack template
    proxy/                    Traefik or Caddy configuration
    provisioning/             customer stack provisioning scripts (Phase 8)
    backup/                   backup and restore scripts
  control-centre/             separate Django project with its own DB (Phase 8)
  docs/                       00–08, adr/
  .github/workflows/          backend.yml, frontend.yml, contracts.yml
```

Phase 1 creates only `backend/`, `frontend/`, `contracts/`, `deploy/compose/` and CI. Other folders are created when their phase starts.

## 6. Deliverable checklist (prompt → document)

| Prompt requirement | Where it is covered |
|---|---|
| PRD vs architecture: contradictions, omissions, risks | This doc §4; doc 08 §7 |
| Domain modules and boundaries | [05](05-DATA-MODEL-AND-API-PLAN.md) §2 |
| Initial database model and ERD | 05 §3–4 |
| API boundaries and OpenAPI strategy | 05 §5–6 |
| Same codebase for shared, dedicated, local, hybrid | [07](07-DEPLOYMENT-AND-OPERATIONS-PLAN.md) §1–2 |
| Shared Mobile POS tenant model; dedicated Business POS model | 05 §3.1; 07 §3–4 |
| Multiple isolated Business POS instances on one VPS | 07 §4 |
| Data migration paths | [06](06-OFFLINE-SYNC-AND-MIGRATION-DESIGN.md) §10–12 |
| Offline data strategy per channel | 06 §2 |
| Sync queues, idempotency, acks, retries, conflicts, integrity | 06 §3–8 |
| RBAC, scopes, approvals, audit | 05 §7; 08 §3 |
| Payment provider abstraction, Paystack-first, Hubtel evaluation | 05 §8 |
| Payment fee / pricing assistant | 05 §9 |
| Labels, barcodes, PDF, thermal paths | 05 §10 |
| Security, backup, restore, monitoring, compliance validation, testing | 07 §6–8; [08](08-SECURITY-AND-TEST-PLAN.md) |
| Refined roadmap with dependencies and acceptance criteria | [03](03-DEVELOPMENT-ROADMAP.md) |
| Technical spikes | 03 §2; 04 "Validation spikes" |
| Architecture summary | This doc §3 |
| Unresolved decisions | This doc §7 |
| First milestone and acceptance criteria | This doc §8; 03 Phase 1 |
| Risks and mitigations | 08 §7 |
| Repository structure based on the actual repository | This doc §5 |

## 7. Unresolved decisions for the product owner

| ID | Question | Recommendation |
|---|---|---|
| Q1 | Approve the proposed ADRs 033–046? | Approve; each is reversible before Phase 1 code exists |
| Q2 | Default currency and locale | GHS, `en-GH`, timezone `Africa/Accra`; multi-currency fields present but single currency per organisation in MVP |
| Q3 | Are customers and simple debts in the Phase 3 MVP? | Include customer records and a debt ledger; it is a common need for small Ghanaian shops and fits the ledger design |
| Q4 | Which browsers/devices are the MVP target matrix? | Android Chrome (last 2 major), desktop Chrome/Edge; iOS Safari as "supported with storage caveats" until spike S2 |
| Q5 | Hosting provider for the shared cloud | Not needed until Phase 3; any provider with Ubuntu LTS VPS and object storage |
| Q6 | MFA requirement for owners at launch | TOTP optional in Phase 1, enforceable per plan by Phase 5 |

## 8. Proposed first implementation milestone — M1 (Phase 1, Core Platform Foundation)

Scope:
- Monorepo scaffold; CI with ruff, pytest, Vitest, OpenAPI drift check, import-linter, no-TypeScript check.
- Docker Compose development stack: PostgreSQL, Django, Next.js dev server.
- Apps: `platform_core`, `organisations`, `accounts`, `access_control`, `audit`, `subscriptions`.
- Device-token authentication; default role templates seeded; append-only AuditEvent; Plan/Entitlement as data.
- Business sign-up API and minimal Next.js screens (sign up, log in, business/branch/register setup).
- Structured JSON logging with correlation ID and tenant ID.
- Spike S1 (static export in Capacitor/Electron) and S5 (RLS with pooling) run inside this milestone.

Acceptance criteria:
1. An owner can sign up, create a business with one branch and one register, log in and register a device.
2. A user of tenant A receives 404 for every tenant-B resource on every endpoint; a parametrised test enumerates all registered URL patterns.
3. A cashier is denied an owner-only endpoint; a test fails if any API view lacks a policy declaration.
4. Every create/update on organisation, branch, register, membership and role writes an AuditEvent; the application DB role cannot UPDATE or DELETE `audit_event` (test proves it).
5. Entitlement limits come from Plan data, not constants (test changes a limit and observes the effect).
6. `contracts/openapi.yaml` is generated and committed; CI fails on drift.
7. CI fails if any `.ts`/`.tsx` file exists; all money fields use Decimal.
8. `docker compose up` produces a working stack from a clean clone by following the README.
9. Spikes S1 and S5 have written outcomes and their ADRs are updated.
