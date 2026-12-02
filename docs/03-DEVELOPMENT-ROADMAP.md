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

## Phase 6 — Pricing, Payments and Reconciliation

- **Depends on:** Phase 4; S9 (Paystack/Hubtel verification).
- **Deliverables:** provider abstraction; Paystack integration (after S9); Hubtel evaluation report and decision; payment attempts, webhooks, verification, idempotency; split tender; reconciliation reports; fee schedules; pricing assistant with approval workflow.
- **Acceptance criteria:** as v2.0 (verified vs pending payments distinguished; duplicate callbacks idempotent; merchant settlement to merchant accounts; recommendations tested and approved before application; no surcharges by default), plus: fee values come only from configuration with a recorded verification source.

## Phase 7 — Price Labels and Hardware

- **Depends on:** Phase 6 price versions; S10.
- **Deliverables:** as v2.0; Electron shell and hardware bridge; `docs/hardware-matrix.md`.
- **Acceptance criteria:** as v2.0; Electron security checklist (doc 08 §2) passes.

## Phase 8 — Dedicated Multi-Instance Hosting and Control Centre

- **Depends on:** Phase 1 deploy artefacts (can start in parallel with Phases 5–7); S8, S12, S13.
- **Deliverables / acceptance:** as v2.0, detailed in doc 07 §4, §7, §9.

## Phase 9 — Data Migration and Upgrade Journeys

- **Depends on:** Phase 2 package format; Phase 8 provisioning.
- **Deliverables / acceptance:** as v2.0, detailed in doc 06 §10–12.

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
| S10 | Thermal printing & barcode libraries | 7 | Hardware matrix |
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
