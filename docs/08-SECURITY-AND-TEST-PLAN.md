# 08 — Security and Test Plan
## Alfa Calix Universal POS Platform

**Version:** 0.1 (Phase 0 draft)
**Date:** 30 November 2026
**Status:** Proposed — awaiting approval
**Depends on:** PRD §10–11, Architecture Spec §13, §16, §18, docs 05–07

---

## 1. Trust boundaries

```text
[Customer device: PWA / Capacitor / Electron]  -- untrusted; may be lost, rooted, clock-skewed
        | HTTPS + device token
[Edge / reverse proxy]
        |
[Django API]  -- trusted; authoritative for permissions, prices, stock, payments
        |
[PostgreSQL / Redis / object storage]  -- private network only
        |
[Payment providers]  <-- webhooks (untrusted until signature + server verification)
[Control centre]     -- separate; no access to customer transactional data
[Local LAN server]   -- trusted within the customer site; physical access risk
```

## 2. Threat model (STRIDE by boundary)

| Boundary / asset | Threat | Mitigation |
|---|---|---|
| Device → API | **S**poofed device or stolen token | Opaque hashed tokens bound to Device; short access TTL (15 min), rotating refresh with reuse detection (revoke family on reuse); device revocation; PIN re-entry for cashier switch |
| Device → API | **T**ampered offline sale (changed prices/totals) | Server recomputes totals from snapshot + price versions; mismatches → ConflictRecord; cashier, device and register recorded |
| Device → API | **R**epudiation by cashier | Audit with device, membership, register, device_seq; receipts carry receipt_no |
| Shared cloud DB | **I**nformation disclosure across tenants (IDOR/BOLA) | Tenant from token only; scoped managers; RLS (S5); 404 for foreign ids; all-endpoint isolation test suite |
| API | **D**oS — sync floods, login brute force | Per-device/per-tenant rate limits, batch size limits, request size limits, auth throttling + lockout with backoff, edge WAF |
| RBAC endpoints | **E**levation — granting oneself higher roles | Subset rule for grants, owner re-auth for ownership changes, audit, tests |
| Webhooks | Spoofed payment success | Signature verification, raw event stored, idempotent processing, server-to-server verify before success |
| Payment client flow | Fake success page / screenshot | Only server-verified attempts mark tenders paid |
| Audit | Tampering by DB-level user | Runtime role cannot UPDATE/DELETE; hash chain; verification job |
| Offline approvals | Forged manager override | Ed25519 signatures with server-registered, time-limited delegation keys (ADR-038) |
| Local device data | Lost phone exposes sales/customers | Session lock + PIN; minimal local data (no cost prices for cashier devices); token revocation; optional local encryption evaluated in S2/S3 |
| Electron | Renderer RCE → OS access | `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, strict CSP, allow-listed IPC with argument validation, no remote content in privileged windows, signed builds |
| Dedicated VPS | One customer reaches another's DB | Per-customer DB roles, `pg_hba` restrictions, separate networks and secrets (doc 07 §4.2) |
| Control centre | Compromise exposes all installations | Separate system, staff MFA, least privilege, no customer transactional data, audit |
| Supply chain | Malicious dependency | Lockfiles, pinned versions, `pip-audit`/`npm audit`, Dependabot/Renovate, image scanning (Trivy), minimal base images |
| Backups | Leaked backup | Client-side encryption, separate keys per customer, restricted bucket credentials |

## 3. Security checklist (applied per phase)

**Authentication and sessions**
- Argon2id password hashing; minimum length 10, breached-password check (offline list) — confirm UX for phone-first users.
- TOTP MFA available for owners/managers (Phase 1 optional, enforceable per plan by Phase 5).
- Tokens stored client-side: Capacitor → secure storage plugin; Electron → OS keychain via main process; PWA → IndexedDB (documented risk; mitigated by short TTL and device binding).
- CSRF: not applicable to bearer-token API (no cookie auth on API). Django admin, if enabled, stays on a separate staff-only host with cookies + CSRF.
- CORS allow-list: app origins, `capacitor://localhost`, `https://localhost` (Android), Electron `app://` scheme.

**Authorisation**
- Deny by default; every view declares `required_permission`; services re-check.
- Scope filters in selectors for all list/read endpoints.
- Grant-subset rule and owner re-auth for sensitive role changes.

**Data**
- Decimal money; DB check constraints for non-negative amounts where applicable.
- Field-level encryption for provider credentials and MFA secrets (key from env/secret store, rotation supported).
- No raw card data, CVV or PAN ever stored or logged; hosted/tokenised provider flows only.
- PII minimisation in logs and error reports.

**Input/output**
- DRF serializers with explicit fields (no `fields = "__all__"`, mass-assignment test); JSON Schema validation for sync payloads; file uploads type/size-checked and stored outside web root with random names.
- Output encoding by React; no `dangerouslySetInnerHTML` without sanitisation.

**Transport and infrastructure**
- HTTPS everywhere (HSTS); TLS on LAN server with locally trusted certificate (S7).
- Secrets outside the repo (`.env` git-ignored, secret store in control centre); secret scanning in CI (gitleaks).
- PostgreSQL never publicly exposed; least-privilege roles.

## 4. Compliance items to verify (no claims made until verified)

| Item | What must be verified | When / who |
|---|---|---|
| Ghana Data Protection Act, 2012 (Act 843) | Registration duties with the Data Protection Commission, lawful basis, data subject rights, retention, cross-border transfer, breach handling | Before Phase 3 launch; legal advice |
| GRA VAT and E-VAT / electronic invoicing | Which taxpayers must use certified systems/E-VAT, invoice data requirements, numbering, integration/certification process, online vs offline issuance | Spike S11; before any VAT-related claim; tax professional |
| Payments and financial services rules (Bank of Ghana) | Confirm the merchant-owned account model keeps the platform outside payment-service licensing; confirm before any change | Phase 6; legal advice |
| PCI DSS | Confirm SAQ scope with hosted/tokenised flows (expected minimal), never handle PAN | Phase 6 |
| Provider terms (Paystack, Hubtel) | Merchant onboarding, settlement, refunds, permitted fee recovery/surcharging | Spike S9 |
| Consumer pricing/surcharge rules | Applicable restrictions on payment-method surcharges | Phase 6; legal advice |

## 5. Privacy operations

Data inventory per module; retention schedule (financial records retained per tax law — to verify; personal data minimised); customer-record anonymisation that preserves financial ledger integrity; tenant export on request; breach notification runbook.

## 6. Incident response (outline)

Severity levels; on-call contact; containment steps (revoke tokens/devices, rotate secrets, freeze tenant writes); evidence preservation (audit chain, logs); customer and regulator notification decision per Act 843 guidance; post-incident review with ADR updates.

## 7. Risks and mitigations

| # | Risk | Likelihood / impact | Mitigation | Owner phase |
|---|---|---|---|---|
| R1 | Offline sync bug loses or duplicates sales | Medium / Critical | Idempotency keys, ack-before-synced, device_seq gap detection, replay & fault-injection tests, S4 | 2 |
| R2 | Cross-tenant data leak in shared cloud | Low–Medium / Critical | Scoped managers, RLS, all-endpoint isolation tests, security review per phase | 1 |
| R3 | IndexedDB eviction on iOS/Safari loses unsynced data | Medium / High | `persist()`, sync-early, pending-age warnings, encrypted export, Capacitor SQLite for heavy users (S2, S3) | 2 |
| R4 | Next.js static export limitations surface late | Medium / High | Spike S1 before frontend scaffold; ADR-033 | 1 |
| R5 | Client/server calculation drift | Medium / Medium | Shared golden vectors; server authoritative; conflicts raised | 3 |
| R6 | Scope too large for team capacity | High / High | Strict phase gates, only Phase-needed apps created, verticals on signed demand | All |
| R7 | Payment/tax requirements differ from assumptions | Medium / High | S9, S11, professional advice; no claims until verified | 3, 6 |
| R8 | VPS over-subscription degrades several customers | Medium / High | S8 benchmarks, resource limits, alerts, move runbook | 8 |
| R9 | Migration silently drops data | Low / Critical | Exceptions instead of drops, reconciliation of totals, rehearsals, resumable jobs | 9 |
| R10 | Hardware compatibility promises | Medium / Medium | Tested matrix only (S10); no universal claims | 7 |
| R11 | Lost/stolen device misuse | Medium / Medium | Remote revoke, PIN lock, minimal local data | 2 |
| R12 | Single maintainer knowledge risk | Medium / High | ADRs, runbooks, tests as documentation | All |

## 8. Test strategy

### 8.1 Tooling

| Layer | Tools |
|---|---|
| Backend unit/integration | pytest, pytest-django, factory_boy, hypothesis (money/rounding properties), coverage |
| API contract | drf-spectacular drift check; schemathesis against OpenAPI (Phase 2+) |
| Architecture | import-linter contracts; custom test that every view declares a permission; no-TypeScript check; no `float` in money (lint rule / test scanning models) |
| Frontend unit | Vitest, Testing Library, `fake-indexeddb` for Dexie adapter |
| Shared vectors | `contracts/test-vectors/*.json` run in pytest and Vitest |
| E2E | Playwright (PWA flows incl. offline via `context.setOffline(true)`) |
| Load | k6 (sync push, checkout, reports) |
| Security | bandit, pip-audit, npm audit, gitleaks, Trivy; manual review per phase (`/security-review`) |
| Device | Manual + scripted runs on target Android/iOS devices for Capacitor; Electron smoke tests |

### 8.2 Required suites mapped to phases

| Suite | Content | Phase |
|---|---|---|
| Tenant isolation | For every URL pattern and method: tenant-B token against tenant-A ids → 404; list endpoints never return foreign rows; generated from URL resolver so new endpoints are covered automatically | 1 |
| RBAC & scope | Role templates × endpoints matrix; branch/register scope; grant-subset escalation tests | 1, 5 |
| Audit | Each audited action writes an event; runtime role cannot UPDATE/DELETE; hash chain verification | 1 |
| Entitlements | Limits from Plan data; changing data changes behaviour | 1 |
| Money & calculations | Golden vectors; hypothesis properties (totals = Σ lines; no negative tax; rounding idempotent) | 3 |
| Offline client | Outbox atomicity; state machine; retry/backoff; multi-tab lock; schema upgrades from all versions | 2 |
| Sync server | Idempotency (replay ×N); duplicate after lost response; partial batch failure; schema validation; permission at event time; write_frozen 423; pull watermark concurrency | 2 |
| Conflicts | Negative stock; stale price; over-limit discount; offline approval signature valid/invalid/expired | 2–4 |
| Concurrency | Parallel checkouts on same stock (select_for_update), concurrent shift close | 4 |
| Payments | Webhook signature valid/invalid; duplicate webhooks; verify mismatch; redirect-only success ignored; refunds; split tender | 6 |
| Pricing assistant | Gross-up formulas incl. caps/minimums, mix solver vs closed form, rounding, approval required, history | 6 |
| Labels | PDF layout snapshot tests; barcode check digits; stale-label detection | 7 |
| Provisioning & isolation (ops) | Two customer stacks on one test VPS cannot reach each other's DB; backup/restore one customer; move one customer | 8 |
| Migration | Round-trip export/import; resume after interruption; idempotent re-run; reconciliation failure detection (seeded discrepancy) | 2 (format), 9 |
| E2E | Sign-up → setup → product → offline sale → reconnect → report shows sale once | 3 |
| Load/capacity | Sync 10k events; checkout p95 targets; VPS density | 2, 8 |
| Backup/restore drills | Automated restore + reconciliation | 8, 11 |

### 8.3 Quality gates per phase

A phase is complete only when: all its suites pass in CI; migrations reviewed (expand/contract); isolation and RBAC suites pass for new endpoints; security checklist items for the phase are ticked; docs and ADRs updated; deployment/rollback notes written; accessibility check (keyboard, contrast, small screens) for new UI.
