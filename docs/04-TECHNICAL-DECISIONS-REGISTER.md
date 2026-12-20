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
| ADR-039 | Tenant isolation mechanism | Tenant from token, scoped managers/selectors, PostgreSQL RLS as defence in depth (subject to S5) | Implements ADR-012/024; amendment accepted 8 Dec 2026 from S5 ([spikes/S5-row-level-security.md](spikes/S5-row-level-security.md)): default deny, cached session setting, cross-business paths in platform scope; built in step 8.2 |
| ADR-040 | Entitlements before licensing | `subscriptions` module serves plan data from Phase 1; signed offline licences in Phase 8 | Sequences ADR-030 |
| ADR-041 | Audit protection | Runtime DB role INSERT/SELECT only on audit; per-tenant hash chain | Strengthens ADR-026 |
| ADR-042 | Identifier format | UUIDv7 primary keys; device-generated for offline records | Specifies ADR-010 |
| ADR-043 | Shared contracts | JSON Schema for sync events, generated OpenAPI, golden calculation vectors run by both test suites | New |
| ADR-044 | Background jobs | Celery + Redis introduced in Phase 2, not Phase 1 | Sequences Spec §2 |
| ADR-045 | Repository and toolchain | Monorepo at `D:\POS` (named `D:\POS Backend` until 5 Dec 2026); Python 3.12, Django 5.2 LTS, current Node LTS, npm workspaces, ruff, pytest, Vitest, Playwright (versions confirmed at scaffold) | New; layout confirmed by product owner |
| ADR-046 | Free tier account model | One-time online sign-up required; afterwards offline operation; no account-less mode in MVP | Confirmed by product owner 30 Nov 2026 |
| ADR-047 | Phase 2 scope | Minimal products, stock and cash-sale slice proves offline sync | Approved 1 Dec 2026 (doc 11) |
| ADR-048 | Service worker | Hand-written, with a build-time precache list; no Workbox/Serwist | Approved 1 Dec 2026; settles ADR-033 open point |
| ADR-049 | Sync cursors | Single-row change counter in the writing transaction; PostgreSQL sequence + watermark later | Approved 1 Dec 2026; implemented in step 2.1 |
| ADR-050 | Seller attribution | `sale.completed` v2 names the seller; server credits them only if they signed in on that device before the sale, else credits the sender and flags `seller_unverified` | Approved and implemented 1 Dec 2026 |
| ADR-051 | Two-step sign-in | Authenticator app (TOTP, own standard-library code) plus 10 recovery codes; secret encrypted; asked at sign-in only; the owner can require it for powerful permissions; tills already signed in stay signed in ([adr/ADR-051](adr/ADR-051-two-step-sign-in.md)) | Accepted with doc 19 (5 Dec 2026); implemented 6 Dec 2026 (step 5.5); **paused** the same day by the product owner (switched off, kept for later) |
| ADR-052 | First payment provider | Paystack first, test mode until its answers on keys in third-party software and email for walk-in customers; MoMo prompt and "pay on your phone" checkout; confirmed by Verify (signed webhooks speed it up); partial refunds; settlements by API; Hubtel not built now ([adr/ADR-052](adr/ADR-052-payment-provider.md), [spike S9](spikes/S9-payment-providers.md)) | Accepted 6 Dec 2026 (proposed in step 6.0) |
| ADR-053 | Labels, barcodes and printing paths | Label PDFs on the server with ReportLab (EAN-13, EAN-8, UPC-A, Code 128, QR); in-store codes in GS1 040–049; labels print from the PDF through the dialog; receipts by browser dialog, silent driver print in the desktop app, raw ESC/POS only to tested network printers; supported means in the hardware matrix ([adr/ADR-053](adr/ADR-053-labels-and-printing.md), [spike S10](spikes/S10-printing.md)) | Accepted 6 Dec 2026 (proposed in step 7.0) |
| ADR-054 | Windows desktop app | Electron 45 with Forge; static export from `app://`; the 20-item security checklist tested; async `safeStorage`; pinned local-server certificate; unsigned test builds, signing and auto-update in Phase 8 ([adr/ADR-054](adr/ADR-054-desktop-app.md)) | Accepted 6 Dec 2026 (proposed in step 7.0) |
| ADR-055 | Hosting bundle | Ubuntu 26.04 LTS VPS with Docker Engine; one Caddy 2 proxy and one PostgreSQL 18 server per VPS (19 reviewed after 19.2); `python:3.12-slim` image with gunicorn; static frontend served by Caddy; per-customer compose with limits; `requirements.lock`; `check --deploy` clean ([adr/ADR-055](adr/ADR-055-hosting-bundle.md)) | Accepted 8 Dec 2026 (proposed in step 8.0); amended by ADR-060 (no Docker at launch) |
| ADR-056 | Backups for hosted installations | Nightly encrypted `pg_dump` per customer, copied off-server; pgBackRest WAL archiving per VPS (WAL-G fallback); 7/4/6 retention; restore drills with reconciliation; RPO/RTO set after staging ([adr/ADR-056](adr/ADR-056-backups.md), [spike S12](spikes/S12-backups.md)) | Accepted 8 Dec 2026 (proposed in step 8.0) |
| ADR-057 | Signed offline licences | Ed25519 over canonical JSON, keys by id; 45 days valid, daily refresh, 30 days' grace, then admin changes pause, sales never stop; clock moved back can't extend ([adr/ADR-057](adr/ADR-057-signed-licences.md), [spike S13](spikes/S13-licences.md)) | Accepted 8 Dec 2026 (proposed in step 8.0); details ADR-030/040 |
| ADR-058 | Control centre | Separate Django project, staff only with required authenticator codes, no transactional data, encrypted secrets, outbound-only heartbeats and licences, two-person rule for deletion ([adr/ADR-058](adr/ADR-058-control-centre.md)) | Accepted 8 Dec 2026 (proposed in step 8.0); details ADR-029 |
| ADR-059 | Desktop auto-update and signing | Squirrel.Windows from our own static feed, test and stable channels, applied only on restart; Artifact Signing not open to Ghana, so an OV/EV certificate is the path, the purchase being the owner's decision ([adr/ADR-059](adr/ADR-059-desktop-updates-and-signing.md)) | Accepted 8 Dec 2026 (proposed in step 8.0); details ADR-054 |
| ADR-060 | Shared cloud first, installed without Docker | One shared-cloud installation where a new client is a sign-up; PostgreSQL, gunicorn (systemd) and Caddy installed directly on Ubuntu; release folders with rollback; the Docker bundle kept for dedicated installations later. Business POS on shared cloud at launch is a product decision (D60-1, amends PRD §5.1–5.2) ([adr/ADR-060](adr/ADR-060-shared-cloud-without-docker.md)) | Accepted 9 Dec 2026; amends ADR-055. Docker to return later (its own ADR) |
| ADR-061 | Moving a business between installations | Rehearsal, then an evening window: freeze, delta, reconcile, switch. Sales held on the source and applied once at the destination (browser tills can't carry them to a new address). Tills move only after a person's yes. Hashes never move. Money and stock differences stop a move. Import stays all or nothing ([adr/ADR-061](adr/ADR-061-moving-a-business.md)) | Accepted 9 Dec 2026 (D9-1 to D9-7); measurements added 11 Dec 2026 |
| ADR-062 | Module switches | One registry of modules in code; the owner's choices in `Organisation.modules`; a feature needs plan, switch and permission. Off modules are removed in the API permission class and `/me` only, so offline work is never refused or flagged; nothing is deleted; roles are not edited. Business type at setup sets the starting switches (doc 27 §5) | Accepted 14 Dec 2026 (doc 27, defaults D-M1 to D-M6). Accepted limit: for synced records, off is enforced by the till |
| ADR-063 | Provider keys, per business, hardened | Each business keeps its own provider keys, entered by its owner only (the permission cannot be given to any other role), with the password asked again, rate limited, encrypted with a `PAYMENTS_KEY` of its own that hosted servers require, and a notice to every owner for a week after any change. A dedicated or local server may use its own environment key instead; a shared server never does | Accepted 15 Dec 2026. Amends ADR-052 and doc 21 §5.2; see doc 28 for the shared-cloud options |
| ADR-064 | Customer display (second screen) | Two windows of one app joined by a browser channel; the till sends an allow-listed snapshot, so no customer name, balance, cost or staff detail can reach it. The desktop app opens the display itself on the second monitor with no preload. Off by default per till (ADR-062). Logo and promotions are small resized images in the business record, copied to tills for offline; promotions are posters, not discounts. The logo also prints on receipts, which never wait for it | Accepted 15 Dec 2026 (doc 29) |
| ADR-066 | Batches and expiry | A batch and a per-branch batch level beside the existing stock total, which is unchanged; stock not in a batch is worked out, never stored. Switched on per business (off by default) and per product. A sale that already happened is never refused for its batch, only flagged (doc 30) | Accepted 20 December 2026; stage 1 built |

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
