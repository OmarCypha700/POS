# Technical Decisions Register
## Alfa Calix Universal POS Platform

**Version:** 2.1 (Phase 0: proposed ADRs 033–046 added; ADR-001–032 unchanged)  
**Date:** 30 November 2026

This register records the current architectural direction. Claude Code should preserve these decisions unless it identifies a material technical problem. Proposed changes must be documented as ADRs and presented for approval rather than silently changing the architecture.

| ID | Decision | Current direction | Rationale / qualification |
|---|---|---|---|
| ADR-001 | Overall architecture | Modular monolith initially | Lower operational complexity; clear domain boundaries; can split later if justified |
| ADR-002 | Frontend | Next.js, React, JavaScript | Existing preference and skill alignment; do not introduce TypeScript |
| ADR-003 | Backend | Django + DRF | Mature data model, APIs, authentication and admin ecosystem |
| ADR-004 | Cloud database | PostgreSQL | Transaction integrity and concurrency for production POS |
| ADR-005 | Mobile browser storage | IndexedDB via Dexie.js | Browser-compatible local persistence; do not use direct SQLite in ordinary PWA browser context |
| ADR-006 | Native mobile storage | SQLite through Capacitor plugin | Suitable local relational storage, subject to plugin validation |
| ADR-007 | Desktop delivery | Electron where hardware/local capabilities justify it | Desktop OS and device access; use secure preload/IPC |
| ADR-008 | Mobile delivery | PWA initially; Capacitor when native packaging is needed | Avoid unnecessary separate mobile codebase |
| ADR-009 | Offline-first | Design from the beginning | Offline checkout and reliable synchronisation are core requirements |
| ADR-010 | Sync identifiers | UUIDs and idempotency keys | Portable identifiers and duplicate prevention |
| ADR-011 | Sync conflict policy | Explicit, domain-specific; no blind last-write-wins for stock/finance | Prevent loss and inconsistent balances |
| ADR-012 | Shared cloud | Multi-tenant shared service for Mobile POS | Economical delivery for a large small-business customer base |
| ADR-013 | Business POS hosting | Dedicated application instance and database by default | Isolation and customer-specific configuration |
| ADR-014 | Shared VPS hosting | Multiple isolated customer instances may share one VPS | Reduce infrastructure cost; database-per-customer and separate secrets |
| ADR-015 | Database hosting on shared VPS | Initially one PostgreSQL server with separate DBs and least-privilege roles | Resource-efficient; separate DBs are logical, not physical isolation |
| ADR-016 | Enterprise hosting | Dedicated VPS or customer-controlled infrastructure when justified | Stronger isolation, capacity and contractual requirements |
| ADR-017 | Local single-device database | SQLite may be used after workload validation | Low concurrency standalone installation |
| ADR-018 | Local multi-till database | One local PostgreSQL server | Coordinates concurrent tills and stock |
| ADR-019 | Migration | Versioned export/import, validation, reconciliation and controlled cutover | Prevent data loss across tiers and deployment models |
| ADR-020 | Payment providers | Paystack first candidate; Hubtel second evaluation | Existing familiarity plus provider choice; verify current terms and fees |
| ADR-021 | Merchant settlement | Merchant-owned provider account where supported | Avoid pooling merchant funds and unnecessary regulatory scope |
| ADR-022 | Payment fees | Pricing assistant estimates impact; manager approves price changes | Help merchants plan operating costs without automatic surcharge |
| ADR-023 | Payment status | Server-side provider verification and authenticated callbacks | Prevent false successful payments |
| ADR-024 | Access control | Backend-enforced RBAC with branch/register scopes | Supports cashiers, supervisors, managers, accountants and owners |
| ADR-025 | Approvals | Configurable approval policies for sensitive operations | Operational accountability and fraud control |
| ADR-026 | Audit | Auditable financial, inventory, pricing and permission events | Traceability and dispute resolution |
| ADR-027 | Label printing | PDF/A4 first; thermal printer support through tested paths | Broad starting compatibility; avoid universal hardware promises |
| ADR-028 | Hosting management | Docker Compose, reverse proxy, automated provisioning and backups | Repeatable deployments and easier operations |
| ADR-029 | Control plane | Separate internal deployment/customer control centre | Manage instances without coupling POS transactions to central control plane |
| ADR-030 | Licensing | Local signed/cached validation for local deployments | Local operation must not fail because licence server is temporarily unavailable |
| ADR-031 | Money | Decimal/fixed precision, never floating point | Financial accuracy |
| ADR-032 | Stock and financial history | Ledger/event and reversal patterns | Preserve history rather than destructive edits |

## Proposed Decisions (Phase 0) — awaiting product-owner approval

Each has a full record in [adr/](adr/) following the Change Control template below. None changes ADR-001–032; several narrow or qualify them, as noted.

| ID | Decision | Proposed direction | Relation to existing ADRs |
|---|---|---|---|
| ADR-033 | Frontend rendering | Next.js client-rendered static export (`output: 'export'`); Django is the only server | Qualifies ADR-002/008; resolves Spec §7.3 open question now |
| ADR-034 | Electron local storage | Reuse Dexie/IndexedDB adapter; SQLite only on measured need | Narrows Spec §8.1 / PRD §9.1 for Electron |
| ADR-035 | Authentication | Opaque, hashed, device-bound access + rotating refresh tokens; no cookie auth on API | New |
| ADR-036 | Single-device local mode | Client app + local store registered to a cloud tenant; Django is PostgreSQL-only | Qualifies ADR-017 (no Django-on-SQLite) |
| ADR-037 | Multi-till fallback | Tills keep an outbox and sync to the LAN server with the device protocol | Extends ADR-018 |
| ADR-038 | Offline approvals | Ed25519-signed manager overrides using time-limited server-registered delegation keys | Extends ADR-025 |
| ADR-039 | Tenant isolation mechanism | Tenant from token, scoped managers/selectors, PostgreSQL RLS as defence in depth (subject to S5) | Implements ADR-012/024 |
| ADR-040 | Entitlements before licensing | `subscriptions` module serves plan data from Phase 1; signed offline licences in Phase 8 | Sequences ADR-030 |
| ADR-041 | Audit protection | Runtime DB role INSERT/SELECT only on audit; per-tenant hash chain | Strengthens ADR-026 |
| ADR-042 | Identifier format | UUIDv7 primary keys; device-generated for offline records | Specifies ADR-010 |
| ADR-043 | Shared contracts | JSON Schema for sync events, generated OpenAPI, golden calculation vectors run by both test suites | New |
| ADR-044 | Background jobs | Celery + Redis introduced in Phase 2, not Phase 1 | Sequences Spec §2 |
| ADR-045 | Repository and toolchain | Monorepo at `D:\POS Backend`; Python 3.12, Django 5.2 LTS, current Node LTS, npm workspaces, ruff, pytest, Vitest, Playwright (versions confirmed at scaffold) | New; layout confirmed by product owner |
| ADR-046 | Free tier account model | One-time online sign-up required; afterwards offline operation; no account-less mode in MVP | Confirmed by product owner 30 Nov 2026 |
| ADR-047 | Phase 2 scope | Minimal products, stock and cash-sale slice proves offline sync | Approved 1 Dec 2026 (doc 11) |
| ADR-048 | Service worker | Hand-written, with a build-time precache list; no Workbox/Serwist | Approved 1 Dec 2026; settles ADR-033 open point |
| ADR-049 | Sync cursors | Single-row change counter in the writing transaction; PostgreSQL sequence + watermark later | Approved 1 Dec 2026; implemented in step 2.1 |
| ADR-050 | Seller attribution | `sale.completed` v2 names the seller; server credits them only if they signed in on that device before the sale, else credits the sender and flags `seller_unverified` | Approved and implemented 1 Dec 2026 |

## Validation Spikes (Phase 0 numbering)

The 13 items under "Decisions Requiring Validation" map to spikes S1–S13 in [03-DEVELOPMENT-ROADMAP.md](03-DEVELOPMENT-ROADMAP.md#technical-spikes): 1→S3, 2→S2, 3→S1, 4→S4, 5→Phase 2 exporter + Phase 9, 6→S8/doc 07 §4.2, 7→S8, 8→S9, 9→S9, 10→S10, 11→S11, 12→S12, 13→S13. S5 (RLS) and S6/S7 are new.

## Decisions Requiring Validation Before Implementation

1. Capacitor SQLite plugin selection, compatibility, maintenance status and backup behaviour.
2. PWA IndexedDB persistence, quota and recovery behaviour on target browsers.
3. Next.js packaging strategy for Capacitor and Electron.
4. Exact sync protocol, cursor model, ordering and conflict policies.
5. Versioned migration package format and resumable import process.
6. PostgreSQL database-per-customer versus separate DB containers for different customer classes.
7. VPS capacity benchmarks and density limits.
8. Paystack and Hubtel current API capabilities, fees, settlement, refunds and merchant onboarding terms.
9. GhQR/direct MoMo integration opportunities and commercial terms.
10. Printer/scanner compatibility and supported connection methods.
11. GRA E-VAT/electronic invoicing integration and applicable requirements.
12. Backup retention, RPO/RTO and local-only recovery process.
13. Signed offline licence format and renewal/grace policy.

## Change Control

For each proposed change:
- State the existing decision.
- Explain the technical or business problem.
- Compare alternatives.
- Identify migration and operational impact.
- Recommend a direction.
- Wait for product-owner approval before changing foundational architecture.
