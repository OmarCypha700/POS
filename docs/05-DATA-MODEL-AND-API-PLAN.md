# 05 — Data Model and API Plan
## Alfa Calix Universal POS Platform

**Version:** 0.1 (Phase 0 draft)
**Date:** 30 November 2026
**Status:** Proposed — awaiting approval
**Depends on:** PRD §5–7, Architecture Spec §4–5, §10–14

This document adds implementation detail to the PRD and architecture. It does not restate requirements.

---

## 1. Conventions

| Topic | Rule |
|---|---|
| Primary keys | `id UUID` (UUIDv7, ADR-042). Generated on the device for offline-created records, otherwise on the server. Never auto-increment for anything exported or synced. |
| Tenant ownership | Every tenant-owned table has `tenant_id NOT NULL`. Branch-scoped tables also carry `organisation_id` and `branch_id`. Composite indexes start with `tenant_id`. |
| Money | `NUMERIC(18,4)` via a `MoneyField` helper; companion `currency CHAR(3)`. Python `Decimal`, JS amounts as decimal **strings** in JSON, calculated with a decimal library (e.g. `decimal.js`) — never JS `number`. |
| Quantities | `NUMERIC(14,3)` (supports weighed goods). |
| Rounding | Per-organisation rounding rule (`HALF_UP` default, cash rounding increment configurable). Rounding applied at line and at total as defined by tax mode; specified by golden test vectors in `contracts/test-vectors/`. |
| Timestamps | `timestamptz` in UTC. Synced records also store `device_created_at` (informational) and `server_received_at`. Display in organisation timezone. |
| Versioning | Synced/mutable entities carry `server_version BIGINT` assigned from one PostgreSQL sequence `change_seq` on every insert/update (doc 06 §5). |
| Deletion | Ledgers: never deleted or updated. Reference data: `archived_at` soft archive. Personal data: erasure via anonymisation job that preserves financial records (doc 08 §5). |
| Enums | Stored as short text with DB `CHECK` constraints; mirrored in `contracts/` for the client. |
| Naming | snake_case tables `<app>_<model>` (Django default). |

## 2. Domain modules and boundaries

Django apps live in `backend/apps/<name>/` with this internal layout:

```text
models.py      persistence only; no business logic beyond invariants
services.py    the public API of the module — commands and queries other modules may call
selectors.py   tenant-scoped read queries
policies.py    permission declarations for this module's actions
api/           DRF serializers, views, urls (thin; call services)
events.py      domain events this module emits (for audit, sync, projections)
tests/
```

**Rule:** a module may import another module's `services`/`selectors`/`events` only, never its `models`, except `platform_core` and FK targets declared in the table below. `import-linter` contracts enforce this.

**Phase 1 layering as implemented** (enforced by import-linter in `backend/pyproject.toml`; higher may import lower, never the reverse):

| Layer (top → bottom) | Module | Why it sits here |
|---|---|---|
| 7 | `onboarding` | Orchestrates sign-up across all modules below |
| 6 | `access_control` | Roles, scopes, evaluator, member management; needs accounts and organisations |
| 5 | `accounts` | Users, memberships, devices, tokens; needs organisations |
| 4 | `organisations` | Tenant, organisation, branch, outlet, register; writes audit and checks plan limits |
| 3 | `subscriptions` | Plans and entitlements; called by every module that enforces a limit |
| 2 | `audit` | Every module writes audit events, so it sits low |
| 1 | `platform_core` | Base models, tenant context, errors, the policy hook |

Planning originally placed `audit` and `subscriptions` above `organisations`. Implementation showed that every domain module must *call* them, so they moved below. Views in any module authorise through `platform_core.policy`, which `access_control` registers into at start-up. This dependency inversion avoids upward imports.

Planned placement of later modules:

| Layer | Modules | Phase created |
|---|---|---|
| Governance | `approvals` (above `access_control`) | 4/5 |
| Business domains | `catalogue`, `pricing`, `inventory`, `customers`, `expenses`, `cash_management`, `sales`, `payments`, `purchasing`, `labels` | 3–7 |
| Cross-cutting consumers | `sync`, `reporting`, `migration`, `integrations` | 2–9 |
| Optional verticals | `industry_modules.*` | 10 |

Within layer 4, `sales` may call `catalogue`, `pricing`, `inventory`, `customers` and `payments` services; `inventory` must not call `sales` (sales emits events that inventory's service is called with in the same transaction via the sales service — explicit orchestration, not signals).

**No Django signals for business logic.** Side effects happen in explicit service calls inside the same transaction, so the order is visible and testable.

## 3. Core entities

### 3.1 Tenancy (organisations)

| Entity | Key fields | Notes |
|---|---|---|
| Tenant | id, name, status (`active`/`suspended`/`write_frozen`/`archived`), deployment_mode, plan_id, created_at | Isolation boundary. Shared cloud: one per customer business. Dedicated instance: exactly one row. `write_frozen` used for migration cutover. |
| Organisation | id, tenant_id, legal_name, trading_name, tin, vat_registered, currency, locale, timezone, rounding_rule | One per tenant in MVP; schema allows several for groups. |
| Branch | id, tenant_id, organisation_id, code, name, address, timezone override | Physical location. Not a tenant. |
| Outlet | id, tenant_id, branch_id, name | Optional department/sub-location (also used later for mall units). |
| Register | id, tenant_id, branch_id, outlet_id?, code (unique per branch), name, status, receipt_paper (`80mm`/`58mm`, step 7.3) | A checkout station. Receipt prefix derives from branch code + register code. Receipts print at its paper width. |

### 3.2 Identity (accounts)

| Entity | Key fields | Notes |
|---|---|---|
| User | id, email?, phone?, password hash (Argon2), display_name, is_platform_staff, mfa_secret? | Global identity. Phone-first login supported (common for small shops). |
| Membership | id, tenant_id, user_id, organisation_id, status, invited_by, pin_hash | User ↔ organisation. `pin_hash` for quick cashier switching on a shared device. |
| Device | id, tenant_id, register_id?, platform (`pwa`/`capacitor`/`electron`), label, status, schema_version, app_version, last_seen_at, signing_public_key | Registered installation. Revocation stops sync and token refresh. |
| DeviceToken | id, device_id, membership_id, token_hash, kind (`access`/`refresh`), expires_at, rotated_from_id, revoked_at | Opaque tokens, stored hashed (ADR-035). |

### 3.3 Access control, approvals, audit

| Entity | Key fields |
|---|---|
| Permission | code (e.g. `sales.refund.create`), module, action, description — static catalogue seeded from code |
| Role | id, tenant_id (null = platform template), name, is_template, is_system |
| RolePermission | role_id, permission_code, conditions JSONB (e.g. `{"max_discount_pct": "10"}`) |
| ScopeAssignment | membership_id, role_id, scope_type (`business`/`branches`/`branch`/`register`/`own`), scope_ids UUID[] |
| ApprovalPolicy | id, tenant_id, action_code, branch_id?, threshold JSONB, approver_permission, allow_offline_override |
| ApprovalRequest | id, tenant_id, action_code, target_type, target_id, initiator_membership_id, payload JSONB, status, reason, expires_at |
| ApprovalDecision | id, request_id, approver_membership_id, decision, reason, decided_at, channel (`online`/`offline_signed`), signature? |
| AuditEvent | id, tenant_id, seq (per tenant), occurred_at, actor_membership_id, device_id, branch_id, action, target_type, target_id, before JSONB, after JSONB, reason, correlation_id, approval_request_id, prev_hash, hash |

### 3.4 Plans and entitlements (subscriptions)

| Entity | Key fields |
|---|---|
| Plan | id, code (`free_mobile`, `paid_mobile`, `business`, `enterprise`), name, version |
| Entitlement | plan_id, key (e.g. `limits.products`, `features.cloud_sync`, `features.labels_pdf`), value JSONB |
| TenantSubscription | tenant_id, plan_id, status, period_start, period_end, overrides JSONB |

Enforced only through `subscriptions.services.require(tenant, key)` / `limit(tenant, key)`. No hard-coded limits in other modules.

### 3.5 Commerce (Phases 3–6; outlined now so identifiers and ledgers are right from the start)

| Module | Entities |
|---|---|
| catalogue | Category, Product, Variant, UnitOfMeasure, Barcode (unique per tenant), TaxCategory |
| pricing | PriceList, PriceVersion (immutable: variant_id, price_list_id, amount, effective_from, approved_by, approval_request_id), PaymentFeeSchedule, PriceRecommendationRun, PriceRecommendation |
| inventory | StockMovement (ledger: variant_id, branch_id, qty_delta, reason `sale`/`return`/`receipt`/`adjustment`/`transfer_in`/`transfer_out`/`stocktake`/`opening`, source_type, source_id, unit_cost), StockLevel (projection per variant+branch, rebuilt from ledger), Stocktake, Transfer |
| sales | Sale (id, register_id, device_id, shift_id?, receipt_no, status `completed`/`reversed`/`partially_returned`, totals, currency, fiscal_no?, fiscal_status), SaleLine (snapshot: variant_id, name, qty, unit_price, price_version_id, discount, tax), SaleTender (method, amount, payment_attempt_id?), Reversal / Return (links to original lines) |
| payments | PaymentAttempt (provider, merchant_account_id, reference, amount, status `initiated`/`pending`/`succeeded`/`failed`/`expired`, verified_at, verification_source), ProviderEvent (raw webhook, signature_valid, idempotency key, processed_at), MerchantProviderAccount (encrypted credentials reference), Settlement/Reconciliation rows |
| cash_management | Shift (register, opened_by, opening_float, closed_by, counted, expected, variance), CashMovement (ledger) |
| customers | Customer, CustomerLedgerEntry (debt/credit ledger; balance is a projection) |
| expenses | ExpenseCategory, Expense |
| purchasing | Supplier, PurchaseOrder, GoodsReceipt (→ StockMovement), SupplierLedgerEntry |
| labels | LabelTemplate (versioned), PrintJob (items, template_version, price_version snapshot) |
| sync | SyncBatch, InboxEvent, ConflictRecord, DeviceCursor (doc 06) |
| migration | MigrationJob, MigrationCheckpoint, ReconciliationReport, MigrationException (doc 06) |

## 4. ERD (Phase 1–3 core)

```mermaid
erDiagram
    TENANT ||--o{ ORGANISATION : owns
    TENANT }o--|| PLAN : "subscribes via TENANT_SUBSCRIPTION"
    PLAN ||--o{ ENTITLEMENT : grants
    ORGANISATION ||--o{ BRANCH : has
    BRANCH ||--o{ OUTLET : has
    BRANCH ||--o{ REGISTER : has
    USER ||--o{ MEMBERSHIP : holds
    ORGANISATION ||--o{ MEMBERSHIP : employs
    MEMBERSHIP ||--o{ SCOPE_ASSIGNMENT : "is assigned"
    ROLE ||--o{ SCOPE_ASSIGNMENT : "applies via"
    ROLE ||--o{ ROLE_PERMISSION : includes
    PERMISSION ||--o{ ROLE_PERMISSION : "granted in"
    TENANT ||--o{ DEVICE : registers
    REGISTER |o--o{ DEVICE : "bound to"
    DEVICE ||--o{ DEVICE_TOKEN : authenticates
    MEMBERSHIP ||--o{ DEVICE_TOKEN : "acts as"
    TENANT ||--o{ AUDIT_EVENT : records
    MEMBERSHIP ||--o{ AUDIT_EVENT : "acts in"

    TENANT ||--o{ PRODUCT : catalogues
    CATEGORY ||--o{ PRODUCT : groups
    PRODUCT ||--o{ VARIANT : has
    VARIANT ||--o{ BARCODE : "identified by"
    VARIANT ||--o{ PRICE_VERSION : "priced by"
    VARIANT ||--o{ STOCK_MOVEMENT : moves
    BRANCH ||--o{ STOCK_MOVEMENT : "located at"

    REGISTER ||--o{ SALE : records
    DEVICE ||--o{ SALE : "created on"
    SALE ||--|{ SALE_LINE : contains
    SALE ||--|{ SALE_TENDER : "paid by"
    SALE_LINE }o--|| VARIANT : sells
    SALE_LINE }o--|| PRICE_VERSION : "priced at"
    SALE_TENDER |o--o| PAYMENT_ATTEMPT : "verified by"
    SALE ||--o{ STOCK_MOVEMENT : causes
    SALE ||--o{ REVERSAL : "corrected by"
    CUSTOMER |o--o{ SALE : buys
    CUSTOMER ||--o{ CUSTOMER_LEDGER_ENTRY : owes

    DEVICE ||--o{ SYNC_BATCH : pushes
    SYNC_BATCH ||--|{ INBOX_EVENT : contains
    INBOX_EVENT |o--o{ CONFLICT_RECORD : raises
    APPROVAL_POLICY ||--o{ APPROVAL_REQUEST : governs
    APPROVAL_REQUEST ||--o{ APPROVAL_DECISION : "decided by"
```

Full column lists are produced as Django models and migrations in each phase; this ERD fixes relationships and ownership.

## 5. API boundaries

| Area | Prefix | Phase | Notes |
|---|---|---|---|
| Health | `/healthz`, `/readyz` | 1 | No auth; readiness checks DB |
| Auth | `/api/v1/auth/` — `signup`, `login`, `refresh`, `logout`, `devices/register`, `pin-switch` | 1 | Rate-limited |
| Tenancy | `/api/v1/organisation/`, `/branches/`, `/registers/`, `/outlets/` | 1 | Tenant from token, never from URL |
| Staff & RBAC | `/api/v1/members/`, `/roles/`, `/permissions/` (read), `/scopes/` | 1 (core) / 5 (editor) | Escalation guard (doc 08 §3) |
| Entitlements | `/api/v1/subscription/` (read) | 1 | Client uses for UI gating only |
| Audit | `/api/v1/audit-events/` (read, export) | 1 read / 5 export | |
| Catalogue, pricing, inventory, customers, expenses | `/api/v1/<resource>/` | 3+ | Online admin edits |
| Sales (online) | `/api/v1/sales/` read; writes go through sync | 3 | One write path for sales (push) online and offline — avoids two code paths |
| Sync | `/api/v1/sync/push`, `/api/v1/sync/pull`, `/api/v1/sync/bootstrap`, `/api/v1/sync/status` | 2 | Doc 06 |
| Payments | `/api/v1/payments/attempts/`, `/api/v1/payments/webhooks/<provider>/<account>` | 6 | Webhook endpoint unauthenticated but signature-verified |
| Approvals | `/api/v1/approvals/` | 4/5 | |
| Labels | `/api/v1/labels/templates/`, `/print-jobs/` | 7 | PDF rendered server-side |
| Migration (internal) | management commands + control-centre API | 9 | Not exposed to tenants |

Common rules:
- Tenant and acting membership are resolved from the token; any `tenant_id` in a request body is ignored.
- Cross-tenant IDs return **404**, not 403, to avoid confirming existence.
- Mutations accept `Idempotency-Key`; stored per tenant for 72 h with request hash and response.
- Pagination: cursor-based (`?cursor=`), max page 200.
- Errors: RFC 9457 problem+json with stable `code` values listed in `contracts/errors.json`.
- Optimistic concurrency on editable resources via `If-Match: <server_version>`.

## 6. OpenAPI and contract strategy

- `drf-spectacular` generates `contracts/openapi.yaml`. CI regenerates and fails if the committed file differs.
- Sync event payloads are JSON Schema (draft 2020-12) files in `contracts/sync/<event_type>.v<n>.schema.json`. The server validates with `jsonschema`; the client with Ajv. Event schemas are versioned; the server accepts current and previous major version.
- Golden calculation vectors (`contracts/test-vectors/*.json`) define expected totals/tax/rounding for given inputs; pytest and Vitest both run them (ADR-043).
- The frontend API client is hand-written JavaScript with JSDoc types (no TypeScript, no generated TS client). An optional JS client generator may be evaluated later.

## 7. RBAC, scopes, approvals and audit

**Evaluation.** `access_control.check(actor, permission_code, scope_target=None, amount=None)`:
1. Deny by default.
2. Collect the actor's ScopeAssignments for the tenant.
3. A grant applies if a role contains the permission **and** the scope covers the target (register ⊂ branch ⊂ selected branches ⊂ business; `own` = records created by the actor).
4. Conditions (`max_discount_pct`, `max_refund_amount`, …) are checked; exceeding a condition returns `requires_approval` rather than `deny` when an ApprovalPolicy exists for the action.
5. Results are cached per request only.

**Enforcement points.** Every DRF view declares `required_permission` (CI test fails on any view without one, except an explicit allow-list: health, auth). Querysets for list endpoints go through `selectors` that apply both tenant and scope filters. Services re-check — views are not the only guard.

**Default role templates** (seeded, copied into the tenant on sign-up so owners can customise): Business Owner, General Manager, Branch Manager, Supervisor, Cashier, Inventory Manager, Stock Clerk, Accountant, Auditor (read-only). Platform Super Administrator is a platform-staff flag handled in the control centre, not a tenant role.

**Escalation guard.** A member can only grant roles whose permission set is a subset of their own, within their own scope. Changing the owner or own roles requires owner re-authentication. Audit records every change.

**Approvals.** Actions with a policy produce an ApprovalRequest; the action executes only when an approver with the policy's permission decides `approved`. Offline override via signed events is in doc 06 §7.

**Audit.** Services write AuditEvents in the same transaction as the change. Per-tenant `seq` and `hash = SHA-256(prev_hash || canonical_json(event))` make tampering detectable; a daily job verifies chains. The application DB role has INSERT/SELECT only on `audit_auditevent` (ADR-041).

## 8. Payment provider abstraction (Phase 6)

```python
class PaymentProvider:
    code: str
    def initiate(self, attempt, merchant_account) -> InitiateResult: ...
    def verify(self, attempt, merchant_account) -> VerifyResult: ...      # server-to-server
    def parse_webhook(self, body: bytes, headers, merchant_account) -> ProviderEventData: ...  # verifies signature
    def refund(self, attempt, amount, merchant_account) -> RefundResult: ...
    def fetch(self, reference, merchant_account) -> TransactionData: ...
```

Rules:
- A `SaleTender` for an electronic method links to a `PaymentAttempt`. The tender counts as paid only when the attempt is `succeeded` **and** `verification_source` is `server_verify` or `signed_webhook`. Client redirect status is never trusted.
- Webhooks: store raw event first (`ProviderEvent`, unique on provider event id), verify signature, then process idempotently; always confirm with `verify()` before marking success.
- Merchant credentials belong to the tenant (`MerchantProviderAccount`), encrypted at rest with a key outside the DB; settlement goes to the merchant's own account. The platform holds no funds.
- Manual tender recording (`method=momo_manual` etc.) is separate and always available; it is labelled "recorded, not verified" in reports.

**Paystack (first candidate) — to verify against official documentation at Phase 6, nothing assumed now:** supported channels in Ghana (card, mobile money networks), whether merchants can connect their own accounts and how (API keys vs. OAuth-style/partner model), webhook signature scheme, verify endpoint, refund API and partial refunds, fee schedule and caps, settlement timing, test-mode behaviour, rate limits.

**Hubtel (evaluation) — same checklist,** plus: direct MoMo receive-money APIs, onboarding requirements for merchants, sandbox availability, callback authentication method.

Fees and capabilities are entered as configuration (`PaymentFeeSchedule`) by the merchant or by Alfa Calix after verification; **no fee values are hard-coded or assumed.**

## 9. Payment fee and pricing assistant (Phase 6)

**Fee model per channel** (`PaymentFeeSchedule`): `rate r` (decimal fraction), `fixed f`, optional `cap c`, optional `min m`, `tax_on_fee` flag, effective dates, source note ("verified from provider page on <date>").

Fee for a gross amount `G`: `fee(G) = clamp(r·G + f, m, c)`.

**Gross-up for one channel** to receive net `T`:
- If uncapped and no minimum: `G = (T + f) / (1 − r)` (PRD formula is the `f = 0` case).
- With cap: if `(T + f)/(1 − r)` gives `r·G + f ≥ c` then `G = T + c`.
- With minimum: if `r·G + f ≤ m` then `G = T + m`.

**Payment mix.** With mix weights `w_i` (Σ = 1, from actual sales over a chosen window or configured), expected net is `N(G) = Σ w_i (G − fee_i(G))`. `N` is monotonic in `G`, so the required price is found by bisection to the currency's minor unit using `Decimal`, then rounded by the organisation's price-rounding rule (e.g. up to nearest 0.10). Exact closed forms are used where applicable and cross-checked by the solver in tests.

**Strategies:** preserve profit amount (`T = cost + current_profit`), preserve gross margin % (`T = cost / (1 − target_margin)`), or manager-defined adjustment. Exclusions, minimum-margin floors and maximum-increase ceilings apply.

**Workflow:** run → recommendations stored (`PriceRecommendationRun`, immutable) → preview old/new/margin → manager selects → ApprovalRequest (`pricing.price_change.approve`) → on approval new `PriceVersion` rows are created with approver and reason → labels referencing old price versions are flagged stale. Never auto-applied, never a per-method customer surcharge.

## 10. Labels and barcodes (Phase 7)

- `LabelTemplate` versioned JSON layout: page/label size (mm), DPI, margins, grid, fields (business name/logo, product name, price, unit, variant, SKU, barcode, promo text), fonts.
- Barcode generation server-side with ReportLab's barcode module (EAN-13, EAN-8, UPC-A, Code 128, QR), confirmed in spike S10 (ADR-053). In-store barcodes generated for products without one use the GS1 restricted-circulation range for use **within a company, 040–049** ("04" + 10 digits + check digit), unique per business and documented as in-store only. *(Corrected in S10, 6 Dec 2026: this read "20–29", which GS1 assigns to geographic regions defined by the national GS1 office.)*
- A4 PDF output server-side (ReportLab) — preview is the same PDF.
- Thermal output: (1) PDF at label size through OS print dialog (browser/PWA), (2) ESC/POS / ZPL / TSPL via Electron hardware bridge for tested printers only. Compatibility matrix in `docs/hardware-matrix.md` (Phase 7).
- `PrintJob` records template version and the `PriceVersion` printed so stale labels can be listed after price changes.
