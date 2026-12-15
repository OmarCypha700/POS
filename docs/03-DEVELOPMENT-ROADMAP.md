# Development Roadmap
## Alfa Calix Universal POS Platform

**Version:** 2.1 (refined in Phase 0 from product-owner baseline v2.0)
**Date:** 30 November 2026
**Status:** Proposed — awaiting approval

This roadmap is a planning baseline, not permission to implement all phases. Only Phase 1 (milestone M1) is proposed for implementation after approval of the planning documents. Each later phase needs its own go-ahead.

### Changes from v2.0

1. Each phase now lists **depends on**, **spikes**, and numbered **acceptance criteria**.
2. Spike S1 (static Next.js export inside Capacitor/Electron) and S5 (RLS) run **inside Phase 1**, before the frontend structure is fixed.
3. The migration export format, UUIDv7 identifiers and `change_seq` versioning move into **Phases 1–2** (v2.0 already required "foundations earlier"; this makes it concrete).
4. Phase 3 is gated on Phase 2 exit criteria.
5. GRA E-VAT assessment (S11) moves from Phase 11 to **before the Phase 3 launch decision**, because receipt/invoice numbering decisions depend on it.
6. Phase 4 and 5 boundary clarified: RBAC enforcement and role templates in Phase 1; approval engine in Phase 4 (refunds/discounts need it); editor UIs in Phase 5.

---

## Phase 0 — Discovery, Planning and Technical Validation ✅ (this deliverable)

Deliverables: docs 00, 03–08, ADRs 033–046. Exit: product owner approves; no feature code before approval.

## Phase 1 — Core Platform Foundation (milestone M1)

- **Depends on:** Phase 0 approval.
- **Spikes:** S1 (static export in Capacitor/Electron), S5 (PostgreSQL RLS with Django + pooler).
- **Deliverables:** monorepo scaffold; CI (ruff, pytest, Vitest, import-linter, OpenAPI drift, no-TS check, gitleaks); Docker Compose dev stack; apps `platform_core`, `organisations`, `accounts`, `access_control`, `audit`, `subscriptions`; device-token auth; role templates; append-only hash-chained audit; plans/entitlements as data; sign-up/login/setup screens; structured logging; `DEPLOYMENT_MODE` settings.
- **Acceptance criteria:** as listed in doc 00 §8 (criteria 1–9).

## Phase 2 — Local Data and Offline/Synchronisation Foundation

- **Depends on:** Phase 1; S1 outcome.
- **Spikes:** S2 (Dexie atomicity/quota/eviction), S3 (Capacitor SQLite plugin), S4 (sync load + watermark).
- **Deliverables:** repository contract + Dexie adapter; outbox and sync worker; device registration completion; `sync` app (SyncBatch, InboxEvent, ConflictRecord, cursors); push/pull/bootstrap endpoints; JSON Schemas for first event types; sync status UI; local schema upgrade framework; Celery + Redis; migration package exporter skeleton (format v1.0, organisations/branches/users only); offline test suite.
- **Acceptance criteria:**
  1. An offline cash sale (test event type) commits locally with network disabled and survives app restart.
  2. It syncs once after reconnection; replaying the batch 5× creates one record.
  3. A lost response after server commit results in a `duplicate` ack, not a second record.
  4. A failed sync never removes the local event; rejected events land in `requires_review`.
  5. Local schema upgrade from previous version with pending events present passes.
  6. Pull watermark concurrency test passes (no skipped changes).
  7. Exporter produces a valid manifest with checksums; round-trip import of exported entities is idempotent.

## Phase 3 — Mobile POS MVP

- **Depends on:** Phase 2 exit; S11 outcome for receipt/invoice numbering; product decision Q3 (customers/debts).
- **Deliverables:** business setup wizard; categories/products/variants (simple); barcode field; stock ledger (sale deductions, adjustments, opening stock); checkout with cash and manual tenders; receipts (on-screen/share/print via OS); customers + debt ledger (if Q3 approved); basic expenses; sales history and daily summary; gross-profit estimate labelled as estimate; plan limits and onboarding; tenant data export; PWA install + offline.
- **Acceptance criteria:**
  1. A new user registers, adds a product and records a sale in ≤ 5 minutes without training (usability test with 5 shop owners).
  2. Full day of offline sales syncs correctly; daily summary matches sum of sales.
  3. Golden calculation vectors pass in both pytest and Vitest.
  4. Plan limit (e.g. product count) enforced server-side from plan data.
  5. Tenant export downloads a valid migration package.
  6. No payment gateway required.

## Phase 4 — Core Business POS

- **Depends on:** Phase 3.
- **Spikes:** S6 (offline approval signing), S7 (LAN server packaging).
- **Deliverables:** registers and shifts; cash management; discounts, held sales, returns/refunds/voids as reversals; approval engine (policies, requests, decisions incl. offline signed); variants and barcode scanning (keyboard-wedge scanners); stock transfers, stocktakes; supplier and purchasing foundations; branch/register permissions; core reports; local multi-till server mode.
- **Acceptance criteria:**
  1. Concurrent checkout test (N parallel sales of same stock) keeps ledger and projections consistent.
  2. Refund above threshold blocked until approved; approval recorded with before/after values.
  3. Shift close computes expected vs counted cash; variance audited.
  4. Two tills on a LAN server sell offline from the cloud; LAN-server outage handled by till outbox fallback.

## Phase 5 — RBAC Administration, Approval Configuration and Audit Viewer

- **Depends on:** Phase 4 approval engine.
- **Deliverables:** custom role creation; permission editor; scope assignment UI; approval policy configuration UI; audit viewer and export; MFA enforcement option.
- **Acceptance criteria:** permission matrix test passes for all endpoints; escalation tests pass; audit export verifies hash chain.
- **Plan:** doc 19 (accepted 5 Dec 2026). 5.0 done: permission matrix (doc 20, `contracts/permission-matrix.json`) and escalation suite. 5.1 done: Roles screen. 5.2 done: Approval rules screen (waiting times per business, every till rule synced, export format 1.2). 5.3 done: Audit viewer. 5.4 done: audit export and checker (exit criterion 3). 5.5 done: two-step sign-in (ADR-051), then paused by the product owner (switched off, kept for later). 5.6 done: sign-ins and wrong passwords in the audit log, pause after 10 wrong passwords, lifted from Staff. 5.7 done: hardening and exit review; all criteria met except 6 (two-step, paused); demo script §8j–8m rehearsed.

## Phase 6 — Pricing, Payments and Reconciliation

- **Depends on:** Phase 4; S9 (Paystack/Hubtel verification).
- **Deliverables:** provider abstraction; Paystack integration (after S9); Hubtel evaluation report and decision; payment attempts, webhooks, verification, idempotency; split tender; reconciliation reports; fee schedules; pricing assistant with approval workflow.
- **Plan:** doc 21 (accepted 6 Dec 2026). 6.0 done: S9 provider check (report in docs/spikes/S9-payment-providers.md); ADR-052 accepted (6 Dec 2026): Paystack first, in test mode; Hubtel not built now. 6.1 done: provider accounts, payment attempts, webhooks and the fake provider. 6.5 done: Payments page (confirmed, recorded, paid-not-used, waiting, settlements and differences, CSV; attach a payment to its sale). 6.2 done: Paystack adapter in test mode, checked against Paystack's test mode. 6.6 done: fee schedules entered by the business with their source, and what payments cost (reported fees first, schedule estimates marked). 6.3 done: Request payment at the till (waiting, cancel, 3-minute timeout), verified tenders checked on sync (`payment_unverified` otherwise, the sale always kept), receipt line, the owner's Payment account page, and pay by QR code (the provider's checkout page; MoMo or card) (doc 21 §12). 6.4 done: refunds through the provider from a void or return (offered, not forced) or for a payment on no sale, after the usual approval, each with its own status; a refused refund is shown and closed with a note, never marked done. 6.7 done: the pricing assistant (keep the profit, keep the margin or change by a %, from the business's own fees and payment mix; previewed, asked as one approval, never approved by whoever ran it, applied as new price versions that tills pull). 6.8 done: data export 1.4 (payments, events without secrets, refunds, settlements, fee schedules, pricing runs; provider keys never exported, so a moved account arrives turned off), Phase 6 escalation cases, demo script §8n–8s rehearsed on reset data, and the exit review: **Phase 6 complete** (doc 21 §12).
- **Acceptance criteria:** as v2.0 (verified vs pending payments distinguished; duplicate callbacks idempotent; merchant settlement to merchant accounts; recommendations tested and approved before application; no surcharges by default), plus: fee values come only from configuration with a recorded verification source.

## Phase 7 — Price Labels and Hardware

- **Depends on:** Phase 6 price versions; S10.
- **Deliverables:** as v2.0; Electron shell and hardware bridge; `docs/hardware-matrix.md`.
- **Acceptance criteria:** as v2.0; Electron security checklist (doc 08 §2) passes.
- **Plan:** doc 22 (accepted 6 Dec 2026): S10 check first, labels and stale labels, receipt layout, Windows desktop app, hardware bridge, hardware matrix from the owner's test session. 7.0 done: S10 check (docs/spikes/S10-printing.md); ADR-053 and ADR-054 accepted; in-store barcodes corrected to GS1 040–049. 7.1 done: labels backend (templates, PDF print jobs, in-store barcodes, out-of-date labels). 7.2 done: Labels page, out-of-date prompt after price changes, template form. 7.3 done: receipts on 58/80 mm paper per till, reprints marked as copies. 7.4 done: Windows desktop app shell (app://, encrypted sign-in, local server trusted by pinned fingerprint, security test, unsigned test installer). 7.5 done: hardware bridge (silent or network ESC/POS receipts, cash drawer with recorded openings and a no-sale permission, reprint on printer problems, receipt, drawer and label test pages). 7.6 guide written (doc 23, hardware session); waiting on the owner's session. 7.7 done: isolation and escalation for the new endpoints, data export 1.5, demo script sections 8t–8v rehearsed on reset data, exit review (criterion 7 open until the hardware session).

## Phase 8 — Dedicated Multi-Instance Hosting and Control Centre

- **Depends on:** Phase 1 deploy artefacts (can start in parallel with Phases 5–7); S8, S12, S13.
- **Deliverables / acceptance:** as v2.0, detailed in doc 07 §4, §7, §9.
- **Plan:** doc 24 (accepted 8 Dec 2026). It starts with an 8.0 check step covering S5, S12, S13, desktop updates and signing. Then it adds:
  - a production image and per-customer compose bundle (Caddy, PostgreSQL 18);
  - migration and runtime database roles, with row-level security;
  - the control centre (staff only, sign-in codes required);
  - signed offline licences (sales never stop on expiry);
  - provisioning;
  - off-server backups with restore drills;
  - customer moves;
  - desktop auto-update;
  - the S8 density measurement on a staging VPS you rent.
- **Progress:** 8.0 done (S5 row-level security workable; S12 pgBackRest with WAL-G fallback; S13 signed licences; ADRs 055–059 and the ADR-039 amendment accepted 8 Dec 2026). 8.1 done:
  - production settings that refuse unsafe starts and pass `check --deploy`;
  - `requirements.lock` with checksums;
  - the backend image;
  - per-customer and per-VPS templates, with Caddy validated;
  - a CI job that builds and starts the image on push.

  8.2 done:
  - row-level security on every tenant table, with nothing visible when no business is in scope;
  - the business in scope cached on each database connection;
  - cross-business paths run in an explicit platform scope;
  - runtime role grants;
  - 1,002 tests pass on PostgreSQL with the policies forced.

  8.3 done:
  - the control centre (`control-centre/`), a separate project that imports nothing from the POS;
  - staff sign-in that always needs a password and an authenticator code;
  - customers, installations, the VPS inventory and support notes;
  - a hash-chained, append-only staff log;
  - sealed secrets with a key outside the database;
  - 70 tests pass on SQLite and PostgreSQL.

  8.4 done:
  - signed offline licences: the control centre signs them, and the app checks them with no internet;
  - after expiry, 30 days' grace; then only adding staff, branches and tills pauses, and selling never stops;
  - a clock set back can't extend a licence;
  - a daily check-in sends health only and brings the licence back;
  - local servers can be set up with `--licence`;
  - a notice for owners and managers;
  - licences stay off until the app ships the control centre's key (step 8.5).

  8.5 dry-run part done (the real run waits for the staging VPS):
  - the control centre prints a provisioning spec (secrets from the vault, the first licence), piped over SSH to `deploy/provision.py` on the VPS;
  - `provision.py apply` sets up one dedicated customer (files, network, database with two roles, migrate, business, Caddy, HTTPS check, daily check-in); `remove` takes it away; `--dry-run` does nothing and prints no secret;
  - removal needs two staff members, after the 90-day hold, each with a new code;
  - the owner's first password is kept sealed and passed on by staff (no invitation emails yet).

  8.6 buildable part done (the real run waits for staging and your storage bucket):
  - nightly backups sealed in each customer's own container with its own key, copied off the server, kept 7 daily, 4 weekly and 6 monthly;
  - a restore check that opens a backup into a scratch database and compares the business totals, monthly for a third of customers and quarterly for everyone;
  - results reported at check-in, and listed in the control centre's `attention` command;
  - WAL archiving (pgBackRest) is left for staging.

  8.8 feed and app side done (the real update waits for your test PC):
  - the installed till checks our own HTTPS feed at start-up and every 4 hours, downloads in the background, and shows "Update ready", never restarting on its own;
  - test and stable channels, chosen per till (stable unless set to test); `deploy/desktop_feed.py` adds builds to test and promotes them unchanged to stable;
  - signing stays your decision (D8-9).

  ADR-060 accepted (shared cloud first, without Docker for now; Docker returns later). Its server setup was built here:
  - `deploy/host.py` packs releases, sets up the server, releases, rolls back and reports status;
  - the API runs as a sandboxed systemd service, and short jobs run through systemd-run;
  - backups work on that layout too, and the control centre hands over the secrets (`host_spec`);
  - the first real run is on staging.

## Phase 9 — Data Migration and Upgrade Journeys

- **Depends on:** Phase 2 package format; Phase 8 provisioning.
- **Deliverables / acceptance:** as v2.0, detailed in doc 06 §10–12.
- **Plan:** doc 25 (accepted 9 Dec 2026, with the defaults in its §8): local server → shared cloud and plan changes first; delta export, held sales during the freeze, the "moved" notice on tills, the reconciliation report. Built and rehearsed on this PC; a real-server rehearsal waits for staging.
- **Progress:** 9.0 done (11 Dec 2026): browser tills can't carry waiting sales to a new address, so sales are held during the move; a 50,000-sale business exports, checks and imports in under 6 minutes and reconciles, so import stays all or nothing; memory use (about 2 GB) is to be reduced in 9.1. ADR-061.
  9.1 done (11 Dec 2026): delta export (`--since`), totals per branch and day, format 1.6, one PostgreSQL snapshot, and memory down from 2.1 GB to 165 MB for the 50,000-sale business.
  9.2 done (12 Dec 2026): a delta is applied onto an imported business (safe to run again, ledgers only added); `finish_move` gives the owner a first password they must change, and sets the plan.
  9.3 done (13 Dec 2026): a frozen business is read-only and holds what tills send; the held events are applied once, at the new server.
  9.4 done (13 Dec 2026): tills are told the new address; browser tills get a link, the desktop app "Switch server" after a yes. Next: 9.5.
  9.5 done (13 Dec 2026): move runbook (doc 26), deleting the old copy after 30 days, going back, plan changes. Next: 9.6.
  9.6 done (13 Dec 2026): the reconciliation report (page and file), recorded explanations.
  9.7 done (13 Dec 2026): a full move rehearsed with four tills selling, and going back; no sale lost or counted twice. Exit review in doc 25 §12. A real-server rehearsal waits for staging.

## Module switches (before Phase 11)

- **Deliverables:** a business type at setup; modules the owner turns on and off; stock tracking and unit on the product screens (ADR-062).
- **Plan:** doc 27 (accepted 14 Dec 2026), steps M.0 to M.6. No industry module; those stay in Phase 10.
- **Progress:** M.0 done (14 Dec 2026): the module list, the two fields and data export 1.7. M.1 done (14 Dec 2026): a module that is off is refused by the API and hidden on screens and tills. M.2 done (14 Dec 2026): the rules that block turning a module off. M.3 done (14 Dec 2026): Settings → Features, and the role screen marks what is switched off. M.4 done (14 Dec 2026): business type at sign-up and local setup. M.5 done (14 Dec 2026): the product forms have “Count stock for this item” and Unit. M.6 done (14 Dec 2026): move and plan-change checks. The module switches are complete.

## Phase 10 — Enterprise and Industry Modules

Prioritised by signed customer demand. Hybrid mode productionised here.

## Phase 11 — Production Readiness and Launch

As v2.0, except GRA E-VAT assessment begins in S11 before Phase 3; Phase 11 completes the integration validation.

---

## Technical spikes

| ID | Spike | Phase | Output |
|---|---|---|---|
| S1 | Next.js static export inside Capacitor & Electron (routing, deep links, service worker) | 1 | ADR-033 confirmed/amended |
| S2 | Dexie atomic outbox, quota, eviction (Android Chrome, iOS Safari, desktop) | 2 | ADR-034, device matrix |
| S3 | Capacitor SQLite plugin assessment | 2 | ADR-006 confirmed with chosen plugin |
| S4 | Sync load (10k events), duplicate replay, pull watermark | 2 | Doc 06 §5.2 finalised |
| S5 | PostgreSQL RLS + Django + PgBouncer transaction mode | 1 | ADR-039 confirmed/amended |
| S6 | Offline approval signing (Ed25519 / WebCrypto support matrix) | 4 | ADR-038 confirmed |
| S7 | LAN multi-till server packaging | 4 | ADR-037, install runbook |
| S8 | VPS density benchmark | 8 | Density table |
| S9 | Paystack & Hubtel current capabilities, fees, onboarding (official sources) | 6 | Provider decision record |
| S10 | Thermal printing & barcode libraries | 7 | Hardware matrix (done 6 Dec 2026: report, ADR-053, ADR-054) |
| S11 | GRA E-VAT requirements and integration model (with professional advice) | Before Phase 3 launch | Fiscalisation ADR |
| S12 | Backup tooling, RPO/RTO per plan, restore drill | 8 | Backup ADR, runbook |
| S13 | Signed offline licence and grace policy | 8 | ADR-040 detail |

## Dependency overview

```text
P0 → P1 → P2 → P3 → P4 → P5
                 \      \→ P6 → P7
                  \→ (S11)
P1 ─────────────→ P8 → P9   (P9 also needs P2 package format)
P4/P8 ──────────→ P10 → P11
```

## Cross-phase quality gates

Unchanged from v2.0, made concrete in doc 08 §8.3. Offline architecture, tenant isolation, auditability, migration identifiers and data portability are not deferred.
