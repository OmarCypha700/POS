# 16 — Phase 4 Plan: Core Business POS

**Date:** 2 December 2026
**Status:** Approved by the product owner with the §8 defaults (2 Dec 2026: "Approve, start 4.0"). **Phase 4A built (5 Dec 2026)**: 9 of the 10 exit criteria met; criterion 4 belongs to 4B. **Phase 4B in progress**: 4B.1–4B.2 done, 4B.3 built (§11).
**Builds on:** Phase 3 (doc 13), roadmap Phase 4 (doc 03), PRD §6.3, §7.1–7.5, ADR-018, ADR-025, ADR-037, ADR-038

## 1. Goal

A shop with staff, one or more tills and possibly several branches can run its day properly and keep control of its money and stock:

> open a till with a float and close it with a count; give discounts within limits; hold a sale and come back to it; correct a mistake with a void, return or refund that a manager approves, online or offline; move stock between branches, count it and receive it from suppliers; and see reports by product, staff and shift.

Nothing is ever edited or deleted to correct a sale: every correction is a new record that reverses the original, approved and audited (PRD §6.3).

## 2. Where Phase 3 stands

Phase 3 is built and 9 of its 10 exit criteria are met (doc 13 §10). Two checks are with you and run **alongside** Phase 4:
- the 5 usability sessions (doc 14, criterion 1);
- the phone checks (doc 15), including Share on Android Chrome.

If they find problems, I fix them before the Phase 4 work in progress continues. Phase 3 is formally closed when both are in.

## 3. Scope

I propose splitting the phase in two (D1):
- **Phase 4A, Business till:** everything below except the local server. Tills sync with the cloud, as now.
- **Phase 4B, Local multi-till server:** after spike S7 and PostgreSQL. It is a different way to install the system, not a feature of the till.

**In (4A)**

| Area | Delivered |
|---|---|
| Shifts and cash | Open a till's shift with a counted float; cash paid in and out (with a reason); cash drops to the safe; close with a count. The system works out the cash expected, shows the difference, and records it. Works offline |
| Approval engine | Approval policies (what needs approval, above what amount, who may approve, whether offline approval is allowed), requests and decisions. Every decision records who asked, who approved, when, why, and the before and after values. Default policies are seeded; a simple settings card changes the amounts (the full editor is Phase 5) |
| Manager approval at the till | The manager enters their **PIN** on the cashier's till, or approves from their own phone when online |
| Offline approval | Signed manager approvals (ADR-038), after spike S6 |
| Discounts | Line and whole-sale discounts, as an amount or a percentage. Each role has a ceiling; above it needs approval. Part of the shared calculation rules, with golden vectors |
| Held sales | Park a cart and come back to it on the same till |
| Voids, returns and refunds | **Void** a whole sale; **return** some items, putting them back in stock or writing them off; **refund** in cash, by recorded MoMo, card or bank, or by reducing the customer's debt. Never more than was paid. Approval above the thresholds |
| Stock | Adjustment reasons (damaged, expired, theft or loss, found, correction); **transfers** between branches (send, then receive, with what is in transit); **stocktakes** (count sheet, differences, approval of large differences) |
| Suppliers and purchasing | Suppliers; **goods received** (quantities and unit costs, linked to the stock movements); a simple purchase order; supplier invoices and payments recorded, with a balance per supplier |
| Variants and scanners | Products with variants (e.g. size), each with its own price, barcode, SKU and stock. Keyboard-wedge barcode scanners work anywhere on the till screen |
| Permissions | New permissions for each action, branch and till scope as now, role templates updated |
| Core reports | Sales by product, category, staff member, till and period; payment methods; discounts, voids and refunds; shift reports; stock on hand with value at cost; stock movements. Each can be downloaded as CSV |

**Out (later phases)**

The local multi-till server (4B); the editors for custom roles and approval policies, and the audit viewer (Phase 5); payment gateways and promotions engines (Phase 6); label printing and receipt printers (Phase 7); tax (S11); loyalty; store credit and gift cards; full procurement (supplier returns, landed costs, average cost).

## 4. Design

### 4.1 Events (contract changes)

| Event | Version | Change |
|---|---|---|
| `shift.opened` | v1 | New. Till, opening float, who opened it |
| `cash.movement_recorded` | v1 | New. Pay-in, payout or drop, amount, reason, within a shift |
| `shift.closed` | v1 | New. Counted cash, by denomination optionally; the device sends what it expected, the server works it out again |
| `sale.completed` | **v5** (4.1), **v6** (4.3) | v5 adds `shift_id` (done in 4.1). v6 adds line and sale discounts and `approvals` (approval references or signed offline approvals). Older versions stay accepted |
| `customer.payment_recorded`, `expense.recorded` | **v2** (4.1) | Add `shift_id`. v1 stays accepted |
| `sale.voided` | v1 | New. Reverses a whole sale: stock back, tenders refunded, debt reversed |
| `sale.returned` | v1 | New. Some lines and quantities, restock or write off, refund tenders, reason |

Each gets a JSON Schema in `contracts/sync/`, the same guarantees as before (idempotent, one transaction, never silently dropped) and golden vectors where money is calculated. Stock transfers, stocktakes, adjustments and purchasing are **online only** in Phase 4 (D9), so they are ordinary API calls, not events.

### 4.2 Backend modules

| Module | Contents | Layer |
|---|---|---|
| `approvals` (new) | ApprovalPolicy, ApprovalRequest, ApprovalDecision (append-only), ApprovalDelegation (a manager's offline key: public key, actions, limits, expiry) | Above access_control and audit, below the business modules (doc 05 §2) |
| `cash_management` (new) | Shift, CashMovement (append-only), shift close with expected, counted and difference | Below sales (a sale belongs to a shift) |
| `purchasing` (new) | Supplier, PurchaseOrder and lines, GoodsReceipt and lines, SupplierLedgerEntry (append-only) | Above inventory |
| `sales` | Discounts, `shift`, SaleReversal with lines and refund tenders (void or return), quantity and amount already reversed per line | — |
| `inventory` | New movement reasons: `return`, `write_off`, `transfer_out`, `transfer_in`, `stocktake`, `receipt` and the adjustment reasons; StockTransfer and lines; Stocktake and lines | — |
| `catalogue` | Variant editing (variants already exist; every product has a default one) | — |
| `reporting` | Core reports and CSV; the daily summary gains discounts, refunds and net sales | — |
| `migration` | Export format **1.1** with the new records, totals and checks | — |

### 4.3 Rules that protect money and stock

- A void or return **never changes the original sale**. It is a new record that points to it. Reports show the gross amount, the reversals and the net amount.
- The server refuses to reverse more than was sold or refund more than was paid, line by line. If two offline devices both refund the same sale, both are kept, the second is **flagged** for a manager, and the money and stock are shown as they really happened. Nothing is dropped.
- A refund from the drawer reduces the cash expected in that shift. A refund on a credit sale reduces the customer's debt through their ledger.
- Expected cash at close = float + cash taken (net of change) + cash debt payments + pay-ins − payouts − drops − cash refunds − cash expenses. It is computed once in Python and once in JavaScript, with shared golden vectors. The difference is recorded and audited, never hidden or adjusted away.
- Discounts follow the shared rounding rules. A discount above the role's ceiling without a valid approval is **accepted and flagged** (a completed sale is never refused, as before).
- Every approval records who asked, who approved, the channel (`same_till_pin`, `remote`, `offline_signed`), the reason and the before and after values.
- A transfer takes stock out of the sending branch when sent and puts it into the receiving branch when received. Any shortfall on receipt is recorded as such. Stock level = sum of movements, always.
- Goods received create the stock movements and the supplier ledger entry together, linked both ways (PRD §7.5).

### 4.4 Frontend

| Screen | Change |
|---|---|
| Till | Shift bar (open, pay in or out, drop, close); discount on a line or the sale; **Hold** and **Held sales**; manager PIN prompt; scanner input everywhere |
| Sales | Open a sale → **Void**, **Return items**; reversals listed under the sale |
| Approvals (new) | Requests waiting for me (online); settings card for the default thresholds |
| Products | Variants; stock adjustments with a reason |
| Stock (new) | Transfers (send, receive), stocktakes |
| Suppliers (new) | Suppliers, purchase orders, receive goods, supplier balances |
| Reports (new) | The core reports with filters and CSV |
| Today | Discounts, refunds and net sales; the open shift |

The local database gains a version per increment that needs one: version 6 (4.1) adds shifts and cash movements; held sales, reversals and offline approval keys follow in later versions. The upgrade is tested with unsent records present, as before.

## 5. Work increments

Each ends with tests passing and is shown to you before the next.

| # | Increment | Done when |
|---|---|---|
| 4.0 | Groundwork: PostgreSQL for development and tests (D2); spike **S6** (Ed25519 signing in the target browsers) | `postgres` tests pass; S6 written up with a decision |
| 4.1 | Shifts and cash management | Offline open, pay-out, sales and close sync once; expected cash equals the golden vectors on both sides; the difference is audited |
| 4.2 | Approval engine and manager PIN (online) | A refund above the threshold is blocked until approved; the decision records before and after values |
| 4.3 | Discounts and held sales | Discount vectors pass on both sides; above the ceiling needs approval; held sales survive a reload |
| 4.4 | Voids, returns and refunds | Stock, cash expected, customer debt and the daily summary all reflect the reversal; over-refund refused online and flagged offline |
| 4.5 | Offline approvals (ADR-038) | An offline PIN approval is verified by the server; a bad or expired signature is accepted and flagged |
| 4.6 | Stock transfers, stocktakes and adjustment reasons | Transfer and stocktake keep level = sum of movements; large differences need approval |
| 4.7 | Suppliers and goods received | Goods received link to stock movements; supplier balance = ledger sum |
| 4.8 | Variants and scanners | A variant sells, counts and reports on its own; a scanner adds items from anywhere on the till |
| 4.9 | Core reports and CSV | Each report equals the sum of its records; CSV matches the screen |
| 4.10 | Hardening: concurrency test on PostgreSQL, export format 1.1, permission review, demo | Exit criteria reviewed |
| 4B | Spike **S7**, then the local multi-till server | Criterion 4 below |

## 6. Exit criteria

From the roadmap:
1. A concurrent checkout test (many parallel sales of the same stock, on **PostgreSQL**) keeps the ledger and stock levels consistent.
2. A refund above the threshold is blocked until approved; the approval is recorded with before and after values.
3. Shift close computes expected against counted cash; the difference is audited.
4. *(4B)* Two tills on a local server sell when the internet is down, and keep selling when the local server is down, through their outbox.

Added:
5. An offline manager approval is verified by the server; an invalid one never loses the sale and is flagged.
6. Voids and returns never edit the original sale; nothing can be refunded twice without a flag; stock, cash, customer debt and summaries agree afterwards.
7. Golden vectors for discounts, reversals and expected cash pass in pytest and Vitest.
8. Transfers, stocktakes and goods received keep every stock level equal to the sum of its movements, and goods received link to their movements.
9. Tenant-isolation and permission-coverage suites include all new endpoints and events; the data export (format 1.1) includes the new records and re-imports with identical totals.
10. The demo script is updated and rehearsed on reset data.

## 7. Risks

| Risk | Mitigation |
|---|---|
| Phase 4 is the biggest phase so far | Split 4A/4B (D1); increments shown one at a time; anything not listed in §3 waits |
| The same sale refunded on two offline tills | Server checks against what is already reversed; the second is flagged, not dropped; offline returns limited to sales the till itself knows (D7) |
| A PIN watched over a manager's shoulder | 4 to 6 digits, never shown, locked after 5 wrong tries, each use audited with the till; managers can change it at any time; offline keys expire (default 7 days) and can be revoked |
| Ed25519 not available in some phone browsers | Spike S6 checks the target browsers first; a small, well-known JavaScript library is the fallback |
| Concurrency bugs that SQLite hides | PostgreSQL in 4.0 (D2); the concurrency test runs on PostgreSQL |
| Owners expect real refunds to a customer's MoMo | A MoMo refund is **recorded**, like a MoMo payment: the cashier sends it from the shop's phone. Labelled "recorded, not verified" |
| Cost and stock value misread as accounting figures | Stock value uses the latest cost and is labelled an estimate; average costing is later |

## 8. Decisions — proposed defaults

These are the defaults I will build with unless you change them. Amounts are placeholders you can change in Settings at any time.

| # | Question | Proposed default | Why |
|---|---|---|---|
| D1 | Split the phase? | **Yes: 4A now, 4B (local server) after S7 and PostgreSQL** | 4B is an installation option with its own packaging and support; 4A is what every Business customer uses |
| D2 | PostgreSQL | **Introduce it in 4.0** for development and tests: install PostgreSQL on this computer (Windows installer, no Docker). SQLite stays for the demo | Criterion 1 and the local server need PostgreSQL; it is also the step before real hosting (doc 13 §9). You chose SQLite on 30 Nov 2026, so this needs your yes. **Agreed 2 Dec 2026:** native install, Windows service set to **Manual** start; you install it and keep the administrator password; the project gets its own database user |
| D3 | Shifts | **A business setting, on by default for Business plans, off for Mobile plans.** When on, the till asks for the float before the first sale; this works offline, so selling is never blocked | Small kiosks don't need cash-up; staffed shops do |
| D4 | Voids and refunds: who approves | Cashiers may **ask**; supervisors and above **approve**. Default: **every void and every refund needs approval**, except a void by the same cashier within **5 minutes** of the sale | Most till fraud is refunds and voids; the 5-minute rule covers honest mistakes |
| D5 | Discount ceilings | Cashier **5%**, supervisor **10%**, branch manager **20%**, general manager and owner no limit. Above the ceiling needs approval | Lets small goodwill discounts through without a manager |
| D6 | Refund methods | Back the way it was paid (cash from the drawer, recorded MoMo/card/bank), or cash; a credit sale's refund reduces the debt. **No store credit** | Store credit is a separate liability to track; later |
| D7 | Returns offline | Offline: only for sales this till has in its local store. Any other sale: online, looked up by receipt number | Prevents most double refunds without blocking the common case |
| D8 | Held sales | Kept **on the till that held them**, not synced; listed with time and total; cleared at shift close with a warning | Simple and works offline; a held sale is not a sale yet |
| D9 | Transfers, stocktakes, adjustments, purchasing | **Online only** in Phase 4 | Back-office work, done with a connection; keeps the sync contract small |
| D10 | Purchasing depth | Suppliers, a simple purchase order (draft → ordered → partly or fully received), goods received, supplier invoices and payments **recorded**, supplier balance. No supplier returns or landed costs yet | Matches "foundations" in the roadmap |
| D11 | Cost price after goods received | The product's cost price becomes the **latest** received cost; each movement keeps its own unit cost | Simple and understandable; average cost can come later from the stored unit costs |
| D12 | Stocktake approval | Differences worth more than **GHS 200** at cost, or more than **10%** of the counted items, need branch-manager approval | Small counting differences shouldn't wait for a manager |
| D13 | Manager PIN | 4 to 6 digits, set by each manager in Settings; 5 wrong tries lock it for 15 minutes | Fast at the till; the lock limits guessing |
| D14 | Reports format | On screen and CSV. No PDF in Phase 4 | CSV opens in Excel and Google Sheets |
| D15 | Plan limits | No new limits; shifts, approvals, purchasing and reports are on every plan that has staff. Variants count towards the product limit **as products** (a product with 3 sizes counts once) | Avoids surprising existing shops |

## 9. Carried forward (not in Phase 4 unless you say so)

- **Row-level security (S5), separate database roles and production hosting**: after PostgreSQL is in (D2), before real customer data is hosted.
- **Push throughput** (S4), when large shops come on board.
- **GRA E-VAT assessment** (S11) before any VAT features.
- **Phase 3 results**: usability sessions and phone checks (§2).

## 10. Progress

### 4.0 Groundwork: PostgreSQL and spike S6 — done (2 Dec 2026)

| Part | What was done |
|---|---|
| PostgreSQL | **PostgreSQL 18.7** installed by you as a Windows service, Manual start. A project user and database, `acpos_dev`, with `CREATEDB` for test databases. Its dev-only password is in `backend\.env`, which is never committed. Your administrator password was never needed here |
| Switching | SQLite stays the default everywhere. `ACPOS_DB=postgres` uses `POSTGRES_URL` from `backend\.env`, for the server, migrations and tests. `DATABASE_URL` still wins on servers. The demo always uses SQLite. The settings read `backend\.env` themselves (a few lines, no new package) |
| Tests | The whole suite runs on PostgreSQL. If PostgreSQL is stopped, the run stops at once with "PostgreSQL is not reachable. Start it with: Start-Service …". The second test database for import tests gets its own name on PostgreSQL |
| Bugs found | (1) The append-only trigger function contains `%`, which the PostgreSQL driver read as a placeholder: **every** migration of an append-only table failed on PostgreSQL. Fixed in `platform_core/db.py`. (2) A test thread left a database connection open. (3) A settings test assumed SQLite |
| Concurrency | The 3 PostgreSQL-only tests (20 parallel stock movements of one item, the same sale pushed twice at the same moment, pulling while 30 writers commit) were written in Phase 2 and skipped until now. They **pass**, 5 runs out of 5. The change counter's lock makes changes commit in number order, so the planned "safe watermark" is not needed with it (ADR-049 note) |
| CI | A second backend job runs the suite on PostgreSQL 18 |
| Spike S6 | Ed25519 signing with a PIN-protected key works in desktop Chromium. The server verifies it, and a changed amount or another manager's key is rejected. The design is refined: the key is made on the till and protected by the manager's PIN. The fallback for browsers without Ed25519 is ECDSA P-256, with no extra library. Limits are written down. See `docs/spikes/S6-offline-approval-signing.md` and the ADR-038 note |
| This device | New line **Manager approvals without internet** (✓ in this browser), so your phone checks (doc 15) also answer the phone question for S6 |

**Tests:** backend 272 pass on SQLite and **275 on PostgreSQL** (the same suite plus the 3 concurrency tests). Frontend 192 pass (1 new: a browser without Ed25519). ruff (check and format), import-linter, migrations check, ESLint and build are clean; the OpenAPI contract is unchanged.

**New dependencies:**
- `psycopg[binary]`: PostgreSQL driver.
- `cryptography`: signature checks in 4.5.

**Note:** the demo database was empty when I restarted the demo, so it re-seeded itself with a new password. The new password is saved where the old one was.

### 4.1 Shifts and cash management — done (2 Dec 2026)

| Part | What was done |
|---|---|
| Setting | **Settings → Till shifts**: your plan's default (on for Business plans, off for Mobile plans, D3), on, or off. Stored on the business as `use_shifts`; the plan default is plan data (`defaults.shifts_on`), not code |
| Till | With shifts on, Checkout shows **Open the till**: count the cash in the drawer and press **Open shift**. Selling is never blocked: a sale made without a shift is simply not in one. With a shift open, a bar shows the **cash expected in the drawer** and **Cash in**, **Cash out** (a reason is required), **Drop to safe** and **Close shift** |
| Close | Shows the breakdown (float, cash sales after change, cash debt payments, cash in, cash out, drops, cash expenses), asks for the cash counted, and shows "GHS 2.00 short", "over" or "The count matches" as you type. Once closed it cannot be changed |
| Offline | All of it works offline. Open, cash moves and close are events (`shift.opened`, `cash.movement_recorded`, `shift.closed`, all v1). Sales, debt payments and expenses made while a shift is open carry its id (`sale.completed` v5, `customer.payment_recorded` v2, `expense.recorded` v2) |
| Server | Works the expected cash out again at close from what it has, stores expected, counted and difference, and audits the close. A difference raises a `cash_difference` flag (warning if short). If the till's figure differs from the server's, `shift_total_mismatch` is raised and the server's figure is kept. Two open shifts on one till, records naming an unknown or another till's shift, and cash recorded after close are all **kept and flagged**, never refused. Closing twice is refused |
| Same sums | `contracts/test-vectors/shift-cash.json` (8 cases, 4 differences) is run by pytest and Vitest; both give the same figures |
| Managers | New **Shifts** page. Managers see every till's shifts (filter open / closed), each with its breakdown, cash moves and who did what; cashiers see their till's. Permissions `cash_management.shift.operate` (cashier, supervisor, managers) and `cash_management.shift.view` (managers, supervisor, accountant, auditor) |
| Data | New module `cash_management` (Shift; CashMovement is append-only). Local database version 6 adds `shifts` and `cash_movements`; the upgrade keeps unsent records and the pull cursor (tested). The data export includes shifts and cash moves |

**Bug found and fixed (sync, not new to 4.1).** On the demo, a shift opened with the server down went into retry back-off. The cash move and close made afterwards were new, so they were sent first and refused as "unknown shift". The same could already happen to a sale naming a customer created offline. Now:
- events are always sent in the order they were made, and nothing overtakes an event waiting out its back-off;
- **Sync now**, and the browser coming back online, retry straight away (still in order).

Two tests cover this. The two demo events refused before the fix stay under **Needs attention** (the server rightly treats a resend as the same event). Their shift is still open on the server, and the next shift on that till was flagged `shift_overlap`. A **reset of the demo data** clears both.

**Checked in the browser (demo, server stopped):** opened with 100, sold a Coca-Cola for 8 with 10 cash, dropped 50, closed counting 58. The till showed 58.00 expected and "The count matches". After restarting the server everything synced in order, and the server worked out 58.00 and difference 0.00. As the manager: the Shifts page, the shift's detail, the `shift_overlap` flag text, and Settings → Till shifts (off, then back to the default).

**Tests:** backend **301 pass on SQLite and 301 on PostgreSQL** (27 new in `test_shifts.py`). Frontend **222 pass** (new: expected-cash vectors, the offline shift store including a whole shift made offline and synced once, the database upgrade from version 5, and the two ordering tests). ruff, import-linter, ESLint and build are clean; OpenAPI regenerated (`/api/v1/shifts`).

**Not in 4.1 (later or to decide):**
- Counting by denomination; the field is optional in the plan and can come with reports (4.7).
- A manager closing a shift left open on a till from the Shifts page; for now the till that opened it closes it.
- The open shift on **Today** (4.7).
- Held sales are cleared at shift close when they arrive (4.4).

### 4.2 Approval engine and manager PIN (online) — done (2 Dec 2026)

| Part | What was done |
|---|---|
| Rules | One rule per action, per business. **Refunds** and **voids** need approval by default (D4): threshold 0 (every time). Voids are exempt for the cashier's **own sale within 5 minutes**. Each rule can be switched off, or given a threshold ("above GHS 50"). Rules are data, so actions added in 4.3 (discounts) and 4.6 (stock differences) need no new code |
| Who | Supervisors, branch managers and the general manager **approve** and never need to ask. Cashiers **ask**. Nobody approves their own request. An approver must cover the branch or till the request comes from. New permissions: `approvals.request.create`, `.approve`, `.view`, `approvals.policy.manage` (general manager) |
| Asking | The till asks the server. If no approval is needed the action goes ahead at once. Otherwise a request is made, with what is asked, the amount, the **before and after values**, the reason, the till and branch. It waits 10 minutes, and an approval is good for 10 minutes |
| Approving | Two ways: the manager types their **PIN on the cashier's till**, or approves from **their own phone** (new **Approvals** page: Waiting, with Approve and Decline and a note; it refreshes every 10 seconds). The till waits by itself in the second case |
| PIN | Each approver sets a 4–6 digit PIN in **Settings → Approval PIN**, which needs their account password. Stored hashed. Simple PINs (1111, 1234) are refused. 5 wrong tries lock it for 15 minutes (audited). The PIN only works on a till of the same business. PIN hashes are never in the data export |
| Using | An approval is used **once**, for the same action, amount and record it was given for. Anything else is refused (`approval_used`, `approval_mismatch`, `approval_expired`, `approval_not_approved`) |
| Record | The request and every decision are kept. Decisions are append-only (database trigger). The audit log holds asked, approved or declined (with before and after values, who, how and from which device), used, PIN set or changed, PIN locked, and rule changes |
| Settings | **Approvals → When approval is needed** (general manager): on or off, threshold and void grace. The full rule editor is Phase 5 |

**The till prompt is built but not yet attached to an action.** The "Manager approval needed" box (PIN here, or ask on the manager's phone, or cancel) is ready. Its first users are the discount ceiling (4.3) and refunds and voids (4.4). The exit criterion is met at the engine level: a refund request is refused until approved, then can be used once.

**Checked in the browser (demo):** as the manager, set an approval PIN in Settings. As the cashier (through the API, because refunds arrive in 4.4), asked for a GHS 35.00 refund. The request listed the two managers and showed who has a PIN. As the manager, the Approvals page showed it under Waiting, with who asked, from which branch and why. Approved it with a note; it moved to Recent as "approved by Kofi Asante (from their device)". The refund threshold was changed to 50, saved, and set back to 0.

**Found in 4.2, fixed at the start of 4.3.** Requests run in one database transaction (`ATOMIC_REQUESTS`). A business error (`DomainError`) was returned as a normal response, so anything written before it was still saved; DRF's own errors rolled back, ours did not. Now every business error rolls the request back (`platform_core/errors.py`). The three views that commit on purpose before answering with an error keep doing so, because they are marked non-atomic: token refresh (a reused token is revoked), the PIN approval (a wrong try is counted) and sync push. Two tests in `test_error_rollback.py` cover both kinds, through the full request path; the first fails without the fix.

**Tests:** backend **319 pass on SQLite and 319 on PostgreSQL** (15 new in `test_approvals.py`; the isolation test covers the new endpoints; decisions added to the append-only check). Frontend **227 pass** (5 new: PIN format, tries left, waiting through a dropped connection, stopping on decline or cancel, approver order). ruff, import-linter, ESLint and build are clean; OpenAPI regenerated (`/api/v1/approvals/…`); 19 new error codes in `contracts/errors.json`.

**Not in 4.2 (later):**
- Approving offline with a signed PIN (4.5, ADR-038). For now the prompt needs a connection.
- Push or SMS alerts to the manager. The Approvals page refreshes itself; alerts are later.
- The full rule editor (Phase 5).

### 4.3 Discounts and held sales — done (2 Dec 2026)

| Part | What was done |
|---|---|
| Discounts | On a line (the **%** button on the line) or on the whole sale (**Discount on the whole sale**), as a percentage or an amount. Line discounts come off first; a sale discount comes off what is left and is **spread over the lines to the cent**, so each line knows what it finally cost (returns in 4.4 and reports need this). A discount can never be more than what it applies to |
| Same sums | `contracts/test-vectors/discounts.json`: 9 cases and 4 refusals, worked out by hand, run by pytest and Vitest (`price_sale` / `priceSale`). They give the same figures |
| Limits (D5) | A new permission, `sales.discount.give`, carries each role's limit: cashier 5%, supervisor 10%, branch manager 20%, general manager and owner no limit. The limit is checked against the **biggest discount on any one item**, counting its share of a sale discount. So 5% on an item plus 5% off the sale is 9.75%, not 5% |
| Above the limit | The till says so and the button becomes **Ask a manager and complete**. The 4.2 approval box opens: the manager's PIN on this till, or approval from their phone. Only someone whose own limit covers the discount can approve it: a supervisor (10%) cannot approve 15%. The approval is used once, for that discount or less |
| Offline | Discounts within the limit work offline. Above it, the till asks for a connection for now; offline approval with a signed PIN is 4.5 |
| Server | Works the totals out again. A discount above the seller's limit **without a valid approval is recorded and flagged** (`discount_over_limit`, high), never refused. The flag says why: no approval, already used, for less, expired or not approved. A discount bigger than its line is impossible from the till, so such an event is refused as a broken app (`discount_too_large`) and kept on the device for review |
| Settings | **Approvals → When approval is needed** (general manager): discounts above the limit need approval (on or off), and **each role's limit**. Nobody can give a role a bigger limit than their own. Changes are audited (`role.limit_changed`) |
| Held sales (D8) | **Hold sale** parks the cart, with its discounts and customer, on this till; **Held sales (n)** lists them with time, total and who held them. **Continue** brings one back. Prices are refreshed (the till says which changed, and which products are no longer sold). Held sales are never synced. They survive a reload, and a continued one stays saved until it is completed or held again. Closing the shift warns about held sales and then removes them |
| Receipt | Each line's discount, the subtotal, the sale discount and **You saved**, on screen and in the shared text. The Sales page shows a sale's discounts |
| Data | `sale.completed` **v6** (line and sale discounts, `discount_total`, `approvals`); v1 to v5 still accepted. Sales store the discount total, the sale discount and the approvals used; lines store their discount, their share of the sale discount and the net amount. Existing sales were given net = line total. Local database **version 7** adds `held_sales` (upgrade tested). The data export includes the new fields |

**Bug found in the browser check, fixed.** The approval box was drawn inside the till's own form. Pressing Enter in the PIN box submitted the page: it reloaded, the cart was lost and the PIN was never sent. The continued held sale was lost too, because **Continue** had already deleted it. Now the box is outside the till's form, and a continued held sale stays saved until the sale is completed or held again.

**Checked in the browser (demo, as the cashier):** Frytol Oil and Bread, 5% off the oil (within the limit: GHS 1.90 off, "your limit 5%"). **Hold sale**, reloaded the page, **Held sales (1)**, **Continue**. Then 10% off the whole sale: GHS 4.81 off and "up to 14.50% off an item: above your limit of 5%". **Ask a manager and complete**; the manager typed their PIN on the till. The receipt showed both discounts and "You saved GHS 6.71", total GHS 43.29. The server accepted the sale with no flags and the same total; the held sale was gone. The demo business got the D5 limits by itself (role template sync).

**Tests:** backend **343 pass on SQLite and on PostgreSQL**, and the 3 PostgreSQL-only concurrency tests pass. That includes 13 vector cases, 9 in `test_discounts.py` (limits, approval used once, approval for less, rule off, broken discount refused, limit editing, existing businesses get the template's limit) and 2 in `test_error_rollback.py`. Frontend **254 pass**: the vectors, cart discounts, discounted offline sales (event v6), held sales including a reload, the database upgrade from version 6, and the receipt. ruff, import-linter, ESLint, migrations check and build are clean; OpenAPI regenerated (`/api/v1/approvals/discount-limits`).

**Not in 4.3 (later):**
- Discounts on **Today** and the daily summary. Totals already count them (sales are stored after discount); a "discounts given" line comes with refunds in 4.4.
- Discount reasons, and fixed promotions (e.g. "3 for 2"). Not asked for in Phase 4.
- Approving a discount offline (4.5).

### 4.4 Voids, returns and refunds — done (3 Dec 2026)

| Part | What was done |
|---|---|
| Never changing the sale | A void or return is **its own record** (`SaleReversal`: void or return, with lines and refunds) linked to the sale. The sale itself is never edited. The Sales page shows the sale with **Voided** or **Items returned**, and the list of its voids and returns |
| Void | Takes back the whole sale: all stock back, everything refunded. Only possible if nothing has been returned yet |
| Return | Any items, any quantity, bit by bit, never more than is left. Each item is **worth what it actually cost after discounts** (the 4.3 split), rounded so that returning everything always adds up to the line's total. **Back on the shelf** (ticked by default) puts the item back in stock; unticked, it goes back and is **written off** at once (damaged goods), so the stock history shows both |
| Refunds (D6) | The till proposes the refund the same way it was paid. Mobile money, card and credit can never be refunded beyond what was paid that way (minus earlier refunds); cash is limited only by the total. **Give it back in cash instead** is one tap. A credit refund takes the amount off the customer's debt |
| Same sums | `contracts/test-vectors/reversals.json` (return worth, refusals, refund limits), run by pytest and Vitest. The shift and daily summary vectors gained refund cases |
| Approval (D4) | New permission `sales.return.create` (owner, general manager, branch manager, supervisor, cashier). A cashier may void **their own sale within 5 minutes** without approval; anything else needs a manager (the 4.2 box: PIN on the till or approval from their phone), with the refund amount as the approval's amount. An approval is **bound to that sale** and used once |
| Finding a sale (D7) | **Void or return: find a receipt** looks on this till first, then on the server by receipt number, so a sale made on another till can be returned. Returns not yet sent from this till are counted |
| Offline | Voids and returns work offline (stock, customer debt and the drawer change at once). One that needs approval asks for a connection for now; offline approval is 4.5 |
| Server | Works everything out again and **always records** the reversal. It flags, never refuses: more returned than sold (two tills at once, `over_return`, high), more refunded than paid that way (`over_refund`, high), refund not matching the items (`refund_mismatch`), no valid approval (`reversal_not_approved`, high), plus the usual permission and register checks. It refuses only broken events (unknown sale, impossible quantities or refunds, an id reused for something else), kept on the device for review |
| Cash and reports | Cash refunds come off the shift's **expected cash** and the day's **Cash expected in the drawer**. A reversal counts on the day and shift it was made, not the sale's. **Today** now shows **Discounts given**, **Refunds (n)** and **Net sales**; money in is net of refunds and profit drops by what came back |
| Receipt | A **refund receipt** (its own number from this till) to show, share or print |
| Data | New events `sale.voided` v1 and `sale.returned` v1. Server tables for reversals, their lines and refunds; stock reasons `return` and `write_off`; customer entry `refund`. Local database **version 8** adds `reversals` (upgrade tested). The Sales API gives each line's returned quantity and each sale's reversals, and can look up by receipt number. The data export includes the new tables |

**Checked in the browser (demo, as the cashier):** sale MAIN-R1-4499-000010 (GHS 82.00) voided within 5 minutes with no approval; refund receipt 000011 sent; stock back. Sale 000012 (GHS 71.00) found with **Find a receipt**; 1 Sugar returned and **not** put back on the shelf. That needed approval; the manager typed their PIN on the till. Refund 000013 sent with no flags. The server shows the approval used for that sale, and Sugar's history shows the return (+1) and the write-off (−1). Today: 2 sales GHS 153.00, Refunds (2) −GHS 100.00, Net sales GHS 53.00, cash expected GHS 53.00.

**Tests:** backend **384 pass on SQLite and on PostgreSQL**, and the 3 PostgreSQL-only concurrency tests pass. That includes the new vectors and 16 tests in `test_reversals.py` (void within the grace time, late void flagged, approval used once and only for its sale, supervisor return, discounted return with restock and write-off, two tills returning the same item, mobile money over-refund, refund mismatch, credit return, shift cash, daily summary, broken events refused, till rules on `/me`, role permission, receipt lookup). Frontend **293 pass**: the vectors, offline voids and returns, refund limits, credit returns, shift and day figures, sending, a sale looked up on the server, and the database upgrade from version 7. ruff, import-linter, ESLint, migrations check and build are clean; OpenAPI regenerated.

**Not in 4.4 (later):**
- Approving a void or return offline (4.5).
- Exchanges (return and new sale in one step). Today it is a return, then a new sale.
- Refunding through a payment provider. Refunds are recorded as given; mobile money and card refunds are done by hand outside the app until Phase 6.
- Returns without a receipt, and a limit on how old a sale can be. Not asked for in Phase 4.

### 4.5 Offline approvals (ADR-038) — done (3 Dec 2026)

| Part | What was done |
|---|---|
| Setting up a till | When a manager approves on a till with their PIN while online, that till also sets up their **offline key** in the background: an Ed25519 key pair made on the till, the private key kept only locked with their PIN (PBKDF2-SHA256, 600,000 rounds, AES-GCM), the public key sent to the server with the PIN, which checks it again (wrong tries count towards the lock, D13). No extra step for anyone. A key is for **one manager on one till**, lasts **7 days**, and is set up again when it has less than 2 days left |
| Approving offline | With no connection, the approval box says so and lists the managers set up on this till who may approve this (the action is allowed and, for a discount, it is within their own limit). The manager picks their name and types their PIN; the till signs exactly what is approved: the record's id, the sale, the action, the amount (and the discount %), who asked and when. A wrong PIN cannot unlock the key; 5 wrong tries lock it on that till for 15 minutes. The voided or returned items, or the discounted sale, are then saved as usual |
| Server check | When the record arrives, the server rebuilds the same text and checks the signature with the manager's public key. It then checks the key was for this till, not removed before the record arrived, in date when the record was made, for an action still allowed offline, that the manager may still approve here (and, for a discount, that their limit covers it), that the amount and percent are within what was signed, and that the signature was not used before. It records the approval like any other, with channel **`offline_signed`**, the manager as approver, and audits it. Anything wrong is **recorded and flagged**, never refused (exit criterion 5), with the reason in the flag: `approval_bad_signature`, `approval_key_unknown`, `approval_wrong_till`, `approval_key_revoked`, `approval_key_expired`, `approval_offline_not_allowed`, `approver_not_allowed`, `approval_mismatch`, `approval_used` |
| Same text both sides | `contracts/test-vectors/offline-approval.json`: the exact text, a public test key and its signatures, plus three changed details that must fail. Run by pytest (`cryptography`) and Vitest (WebCrypto). Amount and percent are signed as the till wrote them; the server compares them with its own figures after checking the signature, so no number formatting has to match |
| Removing keys | A key stops working when the manager **changes their PIN**, when a newer key replaces it, or when it is **removed**: on the till (**Settings → Manager approvals without internet → Remove**, works offline), or on the **Approvals** page (**Approving without internet**: managers who set the rules see every till's keys, other approvers their own). The till forgets keys the server no longer lists each time it signs in or refreshes |
| Rules | **Approvals → When approval is needed** gains, per rule, **A manager set up on the till may approve without internet** (on by default for refunds, voids and discounts). Switching it off stops new keys for that action and flags offline approvals for it that arrive later |
| Data | Events `sale.completed` **v7**, `sale.voided` **v2** and `sale.returned` **v2**: an approval may be `{ action, offline: { delegation_id, approver_membership_id, amount, percent?, signed_at, signature } }` instead of a request id. The till sends the new version only when it carries an offline approval; older versions stay accepted. New server table `ApprovalDelegation` (manager, till, public key, actions, limits, expiry, removal); approval requests record the key and signature (a signature can be used once). Local database **version 9** adds `approval_keys` (upgrade tested). The data export includes the keys (public keys only) and the new request fields. `/me` lists the till's keys (`offline_approvers`) |

**Checked in the browser (demo, as the cashier):** sale MAIN-R1-4499-000014 (2 Milo, GHS 70.00); returned 1 online, approved with the manager's PIN on the till (refund 000015). Settings on the till then showed the manager "refunds, voids, discounts · until 10 Dec · set up in 1.0 s on this device". Sale 000016 (Sugar, GHS 18.00), then **the server was stopped**. Return of the Sugar: the approval box said "No internet…", a wrong PIN gave "Wrong PIN. 4 tries left.", the right PIN approved it, and refund 000017 was saved on the till. After restarting the server it was sent by itself; the server recorded it with an `offline_signed` approval by the manager, used once, and **no new flags**.

**Tests:** backend **406 pass on SQLite and on PostgreSQL**, and the 3 PostgreSQL-only concurrency tests pass (21 new in `test_offline_approvals.py`: the shared vectors and tampered details, setting up with the right PIN on a till only, wrong tries counted, a new key replacing the old, a PIN change revoking keys, offline switched off, listing and removing keys by the till, the manager or the owner, an offline-approved return and late void accepted, a changed amount, a bad signature, an unknown key, an approval for less, an expired key, a removed key, another till, an action no longer allowed, a discount within and above the approver's limit; the isolation suite covers the new endpoint). Frontend **308** (new: the shared vectors with WebCrypto, keeping the key locked with the PIN, wrong tries and the lock, who is offered, replacing and forgetting keys, signed v2 and v7 events, the database upgrade from version 8). ruff, import-linter, ESLint, migrations check and build are clean; OpenAPI regenerated (`/api/v1/approvals/offline-keys`); 3 new error codes.

**Choices to note (tell me if you want them different):**
- **Setting up happens by itself** when a manager approves with their PIN on a till while online. The alternative was a separate "set up offline approval" step on each till; I chose this because managers already type their PIN there, and the till lists who is set up.
- **No separate offline amount limit.** An offline approval allows what the manager could approve online (their discount limit included). If you want, for example, "offline refunds only up to GHS 200", that is a small addition to the rules card.
- **ECDSA P-256 fallback not built.** As decided in S6, only if the phone checks (doc 15) show a target phone without Ed25519. On such a phone the till simply asks for a connection, as before.

**Limits (as in S6):** a 4–6 digit PIN is short, so someone who copies a till's storage could try every PIN on their own computer; the 7-day expiry, removal, PIN-change revocation and the audit trail limit the damage, and a lost till should be removed in **Devices** and its keys on the **Approvals** page. A signature proves which manager approved what, not that it was wise.

### 4.6 Stock transfers, stocktakes and adjustment reasons — done (5 Dec 2026)

| Part | What was done |
|---|---|
| Adjustment reasons | **Products → Count stock** asks why: recount, damaged, expired, theft or loss, found, correction of a mistake. Damaged, expired and theft can only remove stock and found can only add it (`reason_direction`). The reason is on the stock movement and in the audit record. A product's first count is still its opening stock |
| Transfers | **Stock → Transfers**. Sending (`inventory.transfer.send` at the sending branch) takes the stock out at once (`transfer_out` movements) and the transfer shows as **in transit**, numbered TR-000001 onwards. Sending more than the branch has is refused (`not_enough_stock`). The other branch **receives** (`inventory.transfer.receive` there): each line arrives in full unless a smaller number is typed. Less than sent is recorded as a **shortfall** and needs a note; it is not put back anywhere, so the loss stays visible. More than sent is refused (`over_receipt`): the extra is recorded separately. Before it is received, the sender can **call back** a transfer with a reason; the stock returns to the sender (`transfer_in`). Everything is audited |
| Stocktakes | **Stock → Stocktakes**: one open stocktake per branch, numbered ST-000001 onwards, with a count sheet of every stock-tracked product. Each count records what the system expected **at the moment it was counted**, so the shop can keep selling (or receive a transfer) during the count; the difference applied is counted minus expected, added to the stock of the day. Uncounted products are left alone. **Finish counting** applies the differences as `stocktake` movements at once when they are small; otherwise it waits for approval. While waiting, the counter can go **back to counting** (the request is withdrawn) and a manager can **approve and apply** or **send back for recount**. A stocktake approved on the **Approvals** page is applied by the counter with **Apply the approved count**. A count can be thrown away; nothing is posted |
| Approval rule (D12) | New rule **Stocktake differences**: approval is needed when the differences are worth more than **GHS 200 at cost**, or when more than **10%** of the counted items differ; both must be within for no approval. Both numbers are on **Approvals → When approval is needed**. The approver needs the new `inventory.stocktake.approve` permission (branch manager, general manager and owner). It is online only (D9): the rule cannot be set to allow offline approval, and its requests wait **7 days** rather than 10 minutes. Someone who may approve it applies their own count at once, as for other rules |
| Roles | New permissions `inventory.transfer.send`, `inventory.transfer.receive`, `inventory.stocktake.approve`. General and branch managers get all three; the inventory manager sends and receives; supervisors and stock clerks receive; inventory managers and stock clerks may ask for approval. Existing businesses get them through the template sync. A stock clerk now lands on **Stock** after signing in |
| Data | New tables StockTransfer (+ lines) and Stocktake (+ lines); approval rules gain `threshold_percent`. New endpoints `/api/v1/stock-transfers` (send, `receive`, `cancel`) and `/api/v1/stocktakes` (start, `count`, `submit`, `approve`, `decline`, `reopen`, `apply`, `cancel`); `/api/v1/stock-adjustments` takes a `reason`. All are online API calls, not sync events (D9). The data export includes the four new tables. 15 new error codes in `contracts/errors.json` |

**Checked in the browser (demo):** as the general manager, sent 5 Rice from Accra to Kumasi (TR-000001, in transit; Accra 50 → 45). As the new demo stock clerk (`stock@demo.test`, Kumasi only), received 4 with the note "One bag torn on the bus" (the screen asked for the note first); the transfer shows "5 sent, 4 received (1 missing)". Started ST-000001 at Kumasi and counted Milo 0 against 18 recorded: GHS 513.00 at cost, so it waited for approval and the request appeared on the branch manager's **Approvals** page. As the branch manager, **Approve and apply**: applied. Afterwards every one of the 22 stock levels in the demo equalled the sum of its movements. The rules card shows the stocktake rule with GHS 200 and 10%, and no offline option.

**Tests:** backend **430 pass on SQLite and on PostgreSQL**, and the 3 PostgreSQL-only concurrency tests pass (20 new in `test_stock_transfers_stocktakes.py`: loss and found reasons, transfer sent then received, shortfall with note, over-receipt refused, too much or the same branch or a repeated product refused, call back, only the receiving branch receives, small value but many items differing, within both limits applied at once, a large difference approved by a branch manager and not by the clerk, approved on the Approvals page then applied, declined and recounted, reopening withdraws the request, a manager's own count applied at once, stock moving during the count is not a difference, one open stocktake per branch and cancel, changing the share; each checks that every level equals the sum of its movements; the isolation suite covers both new endpoints). Frontend **313** (5 new: what to send on receipt, merging transfer lines, difference text, the count sheet filter). ruff, import-linter, ESLint, migrations check and build are clean; OpenAPI regenerated.

**Choices to note (tell me if you want them different):**
- **A shortfall is not returned to the sender.** It is recorded on the transfer and in the audit as lost in transit, so it is never hidden in either branch's stock. If you would rather put it back to the sender until someone investigates, that is a small change.
- **Counting is blind:** the sheet shows the recorded quantity only after a product is counted, so counters type what they see rather than what the system says.
- **Differences are valued at the cost when the stocktake started**; products with no cost price add nothing to the value (the 10% rule still counts them).
- **Large stock adjustments by hand do not need approval** in this step (only stocktakes do, per D12). Say if you want a rule for adjustments too.

### 4.7 Suppliers and goods received — done (5 Dec 2026)

| Part | What was done |
|---|---|
| Suppliers | **Suppliers** in the menu (`purchasing.supplier.view`). A supplier has a name, phone, email, address and note; names are unique per business (`duplicate_supplier`). An amount already owed can be entered when the supplier is added; it is the first line of the supplier's history ("Owed when added"). A supplier can be archived; an archived supplier cannot get new orders or goods (`supplier_archived`) |
| Supplier balance | The balance is a projection of an append-only **supplier ledger** (database triggers refuse UPDATE and DELETE), updated in the same transaction as each entry: opening balance, goods received, payment. The history shows each entry with who recorded it and the amount owed afterwards |
| Purchase orders | **Suppliers → Purchase orders**, numbered PO-000001 onwards, for one supplier and one branch. Draft (can be edited) → **sent to supplier** → partly received → received. A draft or sent order can be **cancelled**; a partly received order can be **closed** with a reason when the rest will not come. The agreed unit cost is optional |
| Goods received | **Suppliers → Goods received**, numbered GR-000001 onwards, with or without an order, and with the supplier's invoice number. Each line is a `receipt` stock movement (source: the goods receipt) at the receiving branch, keeps its own unit cost, and sets the product's cost price to that cost (D11; audited as `product.cost_updated`). Against an order: the supplier and branch come from the order, the agreed cost is used when none is typed, a product not on the order is refused (`not_on_order`), and more than is still expected is refused (`over_receipt`). Without an order a cost is required (`cost_required`). The total is added to what the business owes the supplier. A receipt is never edited: a mistake is corrected with a stock adjustment |
| Payments | **Record payment** on the supplier: amount, how (cash, mobile money, bank transfer, cheque, other) and a reference. It is **recorded, not sent**: the app does not pay anyone. Paying more than is owed is refused (`overpayment`) |
| Roles | New permissions `purchasing.supplier.view`, `.supplier.manage`, `.order.manage`, `.goods.receive`, `.payment.record`. General manager: all. Branch manager: view, orders, receive. Inventory manager: view, manage suppliers, orders, receive. Accountant: view and record payments. Cashiers and stock clerks: none. Existing businesses get them through the template sync |
| Data | New tables Supplier, PurchaseOrder (+ lines), GoodsReceipt (+ lines), SupplierLedgerEntry. Endpoints `/api/v1/suppliers` (+ `ledger`, `payments`), `/api/v1/purchase-orders` (+ `place`, `cancel`, `close`) and `/api/v1/goods-receipts`. Online API calls, not sync events (D9). The data export includes the six tables, and the import check compares each supplier's balance with the sum of its ledger. 7 new error codes. Numbering (PO-, GR-, TR-, ST-) now shares one helper that retries on a clash |

**Checked in the browser (demo):** as the general manager, added **Tema Wholesale** owing GHS 100. Created PO-000001 for 10 Rice at GHS 48 for Accra and marked it sent. Received 6 against it with invoice TW-5521: GR-000001, GHS 288.00; the order shows partly received (6 of 10) and the supplier owes GHS 388.00. Paying GHS 500 was refused ("That is more than the 388.00 owed to Tema Wholesale."); GHS 150 by mobile money (reference MM-7781) was recorded, leaving GHS 238.00, and the history shows all three lines. Afterwards the supplier balance equalled its ledger sum, the receipt line equalled its stock movement, and all 22 stock levels equalled the sum of their movements.

**Tests:** backend **446 pass on SQLite and on PostgreSQL**, and the 3 PostgreSQL-only concurrency tests pass (10 new in `test_purchasing.py`: a supplier with an opening balance, editing and archiving, goods received adding stock and what is owed (linked both ways), a cost and stock-tracked products required, the ledger cannot be changed, an order received in two deliveries, draft edits and cancelling or closing an order, payments that never go beyond what is owed, who may do what, receiving at a branch outside one's scope; the isolation suite covers the three new endpoints). Frontend **319** (6 new: the lines to send, the total with agreed costs, rows from an order, balance text). ruff, import-linter, ESLint, migrations check and build are clean; OpenAPI regenerated.

**Choices to note (tell me if you want them different):**
- **No prepayments:** a payment larger than what is owed is refused, so a supplier never owes the business. Deposits and supplier credit can come later.
- **Supplier payments are not tied to a till shift.** Paying a supplier in cash from the drawer should still be recorded as a pay-out on the shift; the two are not linked yet.
- **Cost price becomes the latest received cost** (D11); each movement keeps its own cost, so an average cost can be worked out later.
- **A goods receipt cannot be edited or reversed.** Wrong quantities are fixed with a stock adjustment; a wrong amount owed has no correction entry yet (a supplier credit note would be the way, with supplier returns, which D10 leaves out).
- **Stock clerks cannot receive supplier goods**; the branch and inventory managers do it. Say if clerks should.

### 4.8 Variants and scanners — done (5 Dec 2026)

| Part | What was done |
|---|---|
| Sizes and options | **Products → Add a size** on any product. Each size (variant) has its own name, selling price (with its own price history), SKU, barcodes, cost price and stock at each branch. Adding the second size asks for a name for the one already sold (e.g. 330ml), which keeps its price, stock and barcodes. Names are unique within the product (`duplicate_variant`) and needed once there are two sizes (`variant_name_required`); SKUs and barcodes stay unique across the business. A size can be edited (name, price, SKU, barcodes, cost) and other sizes can be taken off sale; the first size stays on sale while the product is (`default_variant`). Up to 50 sizes per product. Audited as `variant.created`, `variant.updated` and `price.changed` (naming the size) |
| Products page | A product with sizes shows them under it, each with price, SKU, cost, stock at the chosen branch, **Edit** and **Count stock**. The product's own **Edit** then keeps name, category and "for sale"; prices, SKUs, barcodes and costs are set on each size. Products without sizes look and work as before |
| Selling, counting, reporting | Sizes already sold, synced and kept stock separately (every product has had a default variant since Phase 2), so the till needed no new data: each size is its own button and search result ("Fanta 500ml"), a sale line keeps the size's id, name and price version, and stock moves for that size only. Transfers, stocktakes, stock counts and supplier lines pick a size ("Key Soap Large"); stock levels from the API now name the size. Searching products finds a size by name, SKU or barcode. Messages that name a product now name the size too |
| Scanners | A keyboard-wedge scanner works **anywhere on the till**, not only in the search box: a fast run of at least 4 characters (each within 50 ms) ending in Enter is a scan. Whatever field had the focus gets its text back, the Enter does not submit anything, and the item is added (a scan after a sale starts the next one). An unknown barcode says so. Password and PIN fields are left alone, and scanning is paused while the manager-approval prompt is open. Typing by hand is never taken for a scan |
| Plan limits (D15) | Sizes count as one product: the products limit and the plan usage count products, not sizes |
| Data | No new tables or migrations. Products from the API carry a `variants` list; new endpoints `POST /api/v1/products/{id}/variants` and `PATCH /api/v1/products/{id}/variants/{variant_id}` (`catalogue.product.edit`; cost needs `catalogue.cost.view` as before). 4 new error codes. The demo seed adds **Fanta** in 330ml and 500ml |

**Checked in the browser (demo):** as the general manager, added a **Large** size to Key Soap (named the existing one **Small**; Large GHS 11.00, SKU KEY-SOAP-L, barcode 6001020) and counted 8 Large at Accra; the product shows both sizes with their own price and stock (Small 30). On the till, sent a scanner-speed burst of the Large barcode while the cursor was in the **Cash in the drawer** field: Key Soap Large went into the sale, the field kept its 50, and the Enter was stopped. The same digits typed at a person's speed did nothing; an unknown code showed "No product has the barcode 9990001112." Sold the Large for GHS 11.00: Accra's Large went 8 → 7 and Small stayed 30. **Stock → Send stock** lists "Key Soap Small" and "Key Soap Large" separately. Afterwards all 23 stock levels in the demo equalled the sum of their movements, and the supplier balance its ledger.

**Tests:** backend **451 pass on SQLite and on PostgreSQL**, and the 3 PostgreSQL-only concurrency tests pass (5 new in `test_variants.py`: adding a size names the existing one and keeps each size's details, unique names, SKUs and barcodes, editing a size and its price and taking it off sale, a size sells, counts, reports and syncs on its own, sizes count as one product and need the edit permission; the isolation suite covers the new size endpoint; the demo test checks Fanta's sizes). Frontend **329** (10 new: the scan detector, size names and pickers). ruff, import-linter, ESLint, migrations check and build are clean; OpenAPI regenerated.

**Choices to note (tell me if you want them different):**
- **The first size cannot be taken off sale on its own.** To stop selling it, take the product off sale, or keep it and sell the other sizes. Making another size the "first" one is a small change if you need it.
- **Each size is a separate button on the till.** A shop with many sizes per product may prefer one button that then asks which size; that can come with the till's layout work.
- **The scanner rule is timing-based** (at least 4 characters, 50 ms apart, then Enter). It suits USB and most Bluetooth scanners; a very slow Bluetooth scanner may need the search box, which still works as before.
- **Reports by product and size** come in 4.9; today the sale lines and stock already keep each size apart.
- **Found while checking:** the project's ESLint setup does not report undefined names (`no-undef`), so a missing import reached the build and was caught in the browser, not by lint. I suggest turning that rule on in 4.10 (hardening).

### 4.9 Core reports and CSV — done (5 Dec 2026)

| Part | What was done |
|---|---|
| Reports | A new **Reports** page with a period (from, to, and quick buttons: today, yesterday, last 7 days, this month, last month; up to 366 days) and a branch. **Sales:** by product (and size), by category, by staff member, by till, by day. **Money:** payment methods, discounts, voids and returns, shifts. **Stock:** stock on hand (now) and stock movements. Each report is a table with a **Total** row that is the sum of its rows; record lists (discounts, voids and returns, shifts) add up their amounts |
| Figures | The same rules as the daily summary: records are placed by the time the device recorded them, in the business's timezone; a void or return counts on the day it was made; takings are after change; credit is a taking but not money in; profit is an estimate from today's cost prices and leaves out products without a cost (the report says how many). Sales count for the person who sold; voids, returns and refunds for the person who gave them. Lines from before discounts (step 4.3) count at their full price |
| CSV | **Download CSV** gives the same table: the same column names, rows and Total row, as UTF-8 that Excel and Google Sheets open directly. Money is written as plain numbers (12.50). Text a spreadsheet would run as a formula (starting with =, +, -, @) is written with a leading apostrophe |
| Who sees what | New permissions `reporting.sales.view` (sales, money and shift reports) and `reporting.stock.view` (stock reports). Owner, general manager, branch manager, accountant and auditor get both; the inventory manager gets the stock reports; supervisors, cashiers and stock clerks get none. Members limited to branches see only those branches (asking for another branch says not found). Profit, cost and value columns need `catalogue.cost.view`. Existing businesses get the permissions through the template sync |
| Data | No new tables. Endpoints `GET /api/v1/reports/sales/{report}` and `/api/v1/reports/stock/{report}` with `from`, `to`, `branch` and `download=csv`. Read-only queries were added to sales, cash management, inventory and accounts for the reporting module (no module reads another's tables directly). 1 new error code (`period_too_long`) |

**Checked in the browser (demo):** as the general manager, **Reports → Sales by product** for today shows the Key Soap Large sale; **This month** shows 6 products, GHS 322.00 before discounts, GHS 6.71 discounts, GHS 153.00 refunds and GHS 162.29 net sales, with the profit notes. **Download CSV** downloaded the file. On the demo database, each of the 5 days of **Sales by day** equalled that day's daily summary (sales, refunds, net sales, discounts), the totals of sales by product, category, staff, till and day were identical, and the CSV had the same rows and Total as the screen. Stock on hand: 23 rows, value at cost GHS 8,655.20.

**Tests:** backend **459 pass on SQLite and on PostgreSQL**, and the 3 PostgreSQL-only concurrency tests pass (8 new in `test_reports.py`, on a day with discounts, MoMo, credit, a return, a void and a shift: sales reports add up and agree with the daily summary (sales, refunds, net, discounts, profit); every grouping has the same totals; payment methods match the summary's takings and money in; discounts, voids and returns and shifts list the right records; the CSV is the same table as the screen; CSV text cannot run as a formula; stock on hand and movements match the stock records; who sees which report and branch; periods, too-long periods and unknown reports). Frontend **333** (4 new: which reports a person sees, quick periods, report addresses, cell display). ruff, import-linter, ESLint, migrations check and build are clean; OpenAPI regenerated.

**Choices to note (tell me if you want them different):**
- **Reports need a connection.** They are worked out by the server from every till's records; **Today** still works offline for the till's own figures.
- **Profit uses today's cost prices**, as the daily summary does. Each stock movement keeps its own cost since 4.7, so a profit from the cost at the time of sale can come later.
- **Refunds count on the day they were given**, by the person who gave them, not on the sale's day or the seller.
- **Stock on hand is as it is now**; a report of stock on a past date is not in this step.
- **No PDF** (D14), and no charts yet.

### 4.10 Hardening — done (5 Dec 2026)

| Part | What was done |
|---|---|
| Concurrency on PostgreSQL | 3 new race tests, run on PostgreSQL only: **two tills returning the same sale at the same moment** (both kept, exactly one flagged as an over-return; stock shown as it really moved); **two payments to one supplier at once** (70 + 70 against 100 owed: one refused as an overpayment, 30 still owed); **two deliveries against one order at once** (6 + 6 against 10 ordered: one refused), and **8 deliveries at once** get 8 different receipt numbers. The existing tests now stop a stuck worker after 60 seconds instead of hanging the run (the 2-hour stall in 4.7) |
| Export format 1.1 | The manifest's totals add the Phase 4 records: discounts, voids and returns (count, by kind, refund total), refunds by method, shifts (count by status, opening float, counted, expected, difference), cash moves by kind, stock movements (count, quantity by reason), transfers, stocktakes and purchase orders by status, goods received (count, total) and approvals. A package is checked against the totals its manifest has, so **1.0 packages still validate and import**; a 1.1 package must have every total. Doc 06 §10 updated |
| Permission review | Every route is in the isolation and permission suites. The 4 routes keyed by a name rather than an id (approval rules, discount limits, the two report routes) were skipped by the isolation tests and are now tested: another business's role cannot get a limit, changing an approval rule changes only one's own business, and no report shows another business's figures. **Every kind of till event** (9) is now tested: someone without the permission still has what they did recorded, flagged for a manager. The auditor role is tested to only view. The role templates were reviewed for Phase 4 (who may receive goods, pay suppliers, approve stocktakes, see reports and costs); no change |
| Fixed during the review | **Reports and Today** accepted another business's branch id and showed an empty table; they now say "Branch not found", like a branch outside one's scope. **Manager flags** said "Sold by someone who is no longer allowed to sell" for every permission flag, including returns, payments, expenses and shift actions; each now says what was done (older flags still read as sales). **ESLint** now reports a name used without being imported (`no-undef`), which would have caught the missing import found in 4.8 before it reached the browser |
| Demo | Reset and rehearsed (doc 12): sections 8a–8h on fresh data. Doc 12 notes that a reset does not set a manager PIN |

**Rehearsal on reset data (5 Dec 2026):** as the cashier, opened a shift with GHS 100, sold Milo for cash, Frytol Oil with 5% off and Bread, Sugar by MoMo and a Fanta 500ml; paid out 10 (porter) and dropped 20; voided the Milo sale (own sale, no approval) and returned one Sugar as damaged with the manager's approval; the server's expected cash was GHS 100.10, which is right by hand. As the general manager, sent 5 rice to Kumasi (TR-000001); the stock clerk received 4 with a note; the clerk's stocktake (ST-000001, Milo counted 0) waited for approval and the Kumasi branch manager applied it. Supplier Tema Wholesale with 100 owed; PO-000001 for 10 rice at 48 received 6 (GR-000001, partly received), owed 388.00; paying 500 was refused, 150 by MoMo left 238.00. Reports: sales by product, category, staff, till and day had the same totals, and net sales equalled **Today** (GHS 66.10 before the Fanta sale); payment methods, discounts, voids and returns, shifts, stock on hand and movements listed the right records; the CSV had the screen's rows and total; the Kumasi branch manager saw only Kumasi; the cashier has no reports. Afterwards: 26 stock levels, each equal to the sum of its movements; the supplier balance equal to its ledger. In the browser (rebuilt app): Reports, Suppliers (GHS 238.00 owed) and Stock (TR-000001, "5 sent, 4 received (1 missing)", both Fanta sizes in Send stock) as the general manager, with no errors.

**Tests:** backend **465 pass on SQLite and on PostgreSQL**, and the **6** PostgreSQL-only concurrency tests pass (3 new). New: the 3 races; 3 export tests (a business with every kind of Phase 4 record re-imports with identical totals; a 1.0 package still validates and imports; a 1.1 package missing a total is refused); isolation of the 4 name-keyed routes; every event type flags a sender without the permission; the auditor only views. Frontend **335** (2 new: permission flag messages). ruff, import-linter, ESLint (now with `no-undef`), migrations check and build are clean; OpenAPI unchanged.

### Exit criteria review (Phase 4A)

| # | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | Concurrent checkout on PostgreSQL keeps ledger and stock consistent | **Met** | 20 parallel sales of one item (4.0); same event pushed twice at once; pulls during writes; and, from 4.10, parallel returns, supplier payments and deliveries (`test_postgres_concurrency.py`, 6 tests) |
| 2 | A refund above the threshold is blocked until approved; before and after recorded | **Met** | 4.2 and 4.4 (`test_approvals.py`, `test_reversals.py`) |
| 3 | Shift close: expected against counted; the difference is audited | **Met** | 4.1 (`test_shifts.py`, `shift-cash.json` vectors); rehearsed in 4.10 |
| 4 | *(4B)* Two tills on a local server keep selling | **Not started** | Phase 4B, after spike S7 |
| 5 | An offline manager approval is verified; an invalid one never loses the sale | **Met** | 4.5 (`test_offline_approvals.py`, `offline-approval.json` vectors) |
| 6 | Voids and returns never edit the sale; nothing refunded twice without a flag; everything agrees | **Met** | 4.4; parallel returns on PostgreSQL in 4.10 |
| 7 | Golden vectors for discounts, reversals and expected cash pass in pytest and Vitest | **Met** | `contracts/test-vectors/` discounts, reversals, shift-cash, run by both suites |
| 8 | Transfers, stocktakes and goods received keep level = sum of movements; receipts link to movements | **Met** | 4.6, 4.7; checked again on the rehearsal data in 4.10 |
| 9 | Isolation and permission suites cover all new endpoints and events; export 1.1 re-imports with identical totals | **Met** | 4.10 (above) |
| 10 | Demo script updated and rehearsed on reset data | **Met** | 4.10 (above); doc 12 |

### Phase 4A wrap-up

Phase 4A (the business till) is built: shifts and cash, approvals (online and offline), discounts and held sales, voids, returns and refunds, transfers, stocktakes and adjustment reasons, suppliers and goods received, sizes and scanners, and reports with CSV. Still open:
- **Phase 4B** (local multi-till server, criterion 4): spike S7 first.
- **Phase 3 results** (usability sessions and phone checks, §2): with you. Phase 3 closes, and anything they find is fixed, when they are in.
- **Carried forward (§9):** row-level security and separate database roles (S5) before real customer data is hosted; push throughput (S4); GRA E-VAT (S11).
- **Known limits** of the Phase 4A features are listed in doc 12 under "Known limits to mention if asked".


## 11. Phase 4B plan: local multi-till server

### Spike S7 — done (5 Dec 2026)

Written up in `docs/spikes/S7-local-server.md`. In short: the backend runs in `local` mode on PostgreSQL on a Windows PC with no changes, and two tills sold 500 sales through it in parallel (median 102 ms per sale, no errors). Tills keep selling when the server is down through the outbox they already have, **but only on a secure address**, so the server must serve HTTPS that each till trusts. The spike also found and fixed a **deadlock between tills selling the same items in a different order** (cloud too): every stock change now takes the change counter before the stock level. New PostgreSQL test; all 7 race tests pass.

### Decisions for you

| # | Question | Recommendation |
|---|---|---|
| D-B1 | How is the local server installed? | **Native on a Windows PC used only as the shop's server** (PostgreSQL, the app and the HTTPS front as Windows services). A Linux appliance can follow with the Phase 8 bundle |
| D-B2 | How do tills trust the server's HTTPS? | **A private certificate authority made at install, one per shop**; each till installs its certificate once from a setup page (file, QR code, steps per device). A public name is rejected: it fails when the internet is down. The HTTPS front is **Caddy** (open source); downloading it needs your yes |
| D-B3 | Which plan does a local server's business have? | **Set by the installer, Business by default**, until signed licences in Phase 8 |

**Agreed 5 Dec 2026** ("Accept, start 4B.1"): D-B1 native Windows install on a PC used only as the shop's server; D-B2 a private certificate authority per shop, with Caddy as the HTTPS front (download approved); D-B3 the installer sets the plan, Business by default.

### Increments

| # | Increment | Done when |
|---|---|---|
| 4B.1 | Local server mode: serve the app and API together in `local` mode; a setup command (business, owner, plan); health page; nightly backup to a second disk with 14 kept, and a restore command | A fresh install comes up from the command line on this PC; backup and restore round-trip with identical export totals |
| 4B.2 | HTTPS on the LAN: the shop's certificate authority and server certificate made at install (LAN address and name in the certificate); Caddy in front; a setup page with the certificate, QR code and steps for Windows, Android and iPhone | The app opens on `https://<server>` from another device, installs, and opens with the server off |
| 4B.3 | Install runbook and Windows installer: services, firewall rule for the LAN, fixed address, power settings, update and uninstall (data kept) | Installed on a clean Windows PC from the runbook alone |
| 4B.4 | Two-till rehearsal on a real network (with you: two devices, one can be a phone), following **doc 18** | **Criterion 4:** with the internet off, both tills sell through the server and share stock; with the server off, both keep selling; back on, everything arrives once and the books agree |

**What I need from you along the way:** allowing the server through Windows Firewall when asked (4B.2), a second device on the same network, and the certificate step on each device (4B.4). Hybrid (local server linked to the cloud) stays in roadmap Phase 10.

### 4B.1 Local server mode, setup and backups — done (5 Dec 2026)

| Part | What was done |
|---|---|
| Local mode | `python localserver.py serve` runs the API and the built app from one process in `local` mode, on PostgreSQL only (it refuses SQLite). The app-serving settings are now shared by the demo and the local server (`config/settings/serving.py`); the demo is unchanged |
| Setup | `localserver.py setup --business … --owner … --email …` creates the tables and the one business with its owner, first branch and till, on the **Business** plan unless `--plan` says otherwise (D-B3). The password is asked for and never shown. On a local server the app's sign-up screen never creates a business, not even the first (someone else on the network could get there first); a second setup is refused |
| Backups | `localserver.py backup`: a PostgreSQL dump plus a `.json` file with its checksum and every business total at that moment, taken from **one snapshot**, so it is safe while tills sell. The newest 14 are kept (`BACKUP_KEEP`) |
| Restore | `localserver.py restore <file>`: refuses a damaged file or a running server, **backs up the current data first**, restores, and compares every business total with the backup's; it says plainly if they differ |
| Status | `localserver.py status`: database, business and plan, app built, backups (count, age of the newest, overdue after 26 hours, free space) |
| Runbook | New **doc 17** (local server runbook): what the server PC needs, settings, setup, run, back up, restore, and what a restore loses |

**Checked on this PC (fresh install):** a new empty database; setup in 9 seconds; the app's sign-up refused; the owner signed in on two tills and sold 100 sales; backup while serving; 20 more sales; status "All good"; restore refused while the server ran; with it stopped, restore gave back exactly the backup (120 sales → 100, all totals identical, the 120-sale state kept in the safety copy); after restarting, the owner signed in in the browser and the reports showed the restored sales and new ones.

**Tests:** backend **466 pass on SQLite and on PostgreSQL**, and the **10** PostgreSQL-only tests pass (4 new in `test_local_server.py`: setup on the chosen plan with sign-up closed; backup and restore round-trip with identical totals, with a safety copy; a damaged backup refused and old backups pruned; status). 1 new error code (`already_set_up`). ruff, import-linter and the migrations check are clean; OpenAPI unchanged.

**Choices to note (tell me if you want them different):**
- **A restore loses what was recorded after the backup**, including sales the tills had already sent: tills do not send them again. They are kept in the safety copy. Asking tills to send recent sales again after a restore could come later.
- The sign-in page of a local server still shows **Create a business**; it is refused if tapped. The setup page in 4B.2 replaces it.
- Nightly backups are run by hand or a Windows scheduled task until the installer sets one up (4B.3).

### 4B.2 HTTPS on the shop's network — done (5 Dec 2026)

| Part | What was done |
|---|---|
| Shop certificate authority | `localserver.py certificates --ip <LAN address> --name <name>` makes the shop's own authority (D-B2) and a server certificate for those addresses plus `localhost`. The authority is **limited by name constraints** to the shop's names, `localhost` and private addresses, so it cannot vouch for any public website. Server certificate 800 days (under Apple's 825-day limit); running the command again renews it and keeps the authority, so tills need nothing new. Public addresses and wildcards are refused |
| HTTPS front | The same command writes a `Caddyfile`: HTTPS on 443 to the app; plain HTTP only for the connect page, everything else moved to HTTPS (308). The server now listens on this PC only and trusts the front's "this came over HTTPS" header from this PC only (HSTS is sent) |
| Connect page | `http://<server>/connect/`: a QR code of its own address, the shop certificate to download, its fingerprint, and steps for Windows, Android and iPhone; it says when the page was opened over HTTPS. Only on a local server with certificates (404 elsewhere) |
| Sign-in page | A new public `GET /api/v1/auth/installation` says whether a business can be created here. On a local server the sign-in page shows "This is your shop's own server. Ask the owner for an account." instead of **Create a business** (replaces the 4B.1 note) |
| Status | `status` shows the HTTPS addresses and certificate expiry, and **RENEW NOW** in the last 30 days |
| Runbook | Doc 17 §7: HTTPS for the tills |

**Checked on this PC:** certificates for `pos.local` and the PC's LAN address; Caddy 2.11.9 in front of the trial server; a client trusting only the shop's authority connected over TLS 1.3 by the address, the name and `localhost`; a client trusting only public authorities refused it; HTTP → HTTPS redirect; the connect page and certificate download over plain HTTP; HSTS present (the server sees HTTPS); the sign-in page without "Create a business"; status "All good".

**Found and fixed on the way:** Waitress drops the HTTPS front's `X-Forwarded-Proto` header unless told to trust it, so the server did not know requests were secure. It now trusts that header from `127.0.0.1` only (a till cannot fake it). Also, the local server's secret key file (from 4B.1) was not git-ignored; `backend/.local_secret_key` and `backend/.local_tls/` now are.

**Tests:** backend **475 pass on SQLite**, **475 on PostgreSQL**, and the **10** PostgreSQL-only tests pass (9 new in `test_local_https.py`: a real TLS handshake trusting only the shop's authority, by address and by name; the authority's name constraints; public addresses and wildcards refused; renewal keeps the authority unless a new name needs one; renewal warning; the Caddyfile; the command; the connect page only on a local server with certificates; the installation endpoint). Frontend **338** tests pass (3 new for the installation check). OpenAPI regenerated (`/auth/installation`). No new error codes.

**Choices to note (tell me if you want them different):**
- If the sign-in page cannot reach the server, it shows **Create a business** (as in the cloud); tapping it is still refused on a local server.
- The connect page is served over plain HTTP on purpose: a till needs it before it trusts the shop's certificate. Comparing the fingerprint shown there with the one printed at setup guards against a fake page.
- Not yet proved: a second device installing the certificate and opening the app with the server off. That is step 4B.4, and needs you and a second device.

### 4B.3 Windows install, update and removal — built (5 Dec 2026); real install waiting

| Part | What was done |
|---|---|
| How it runs | Windows' own tools only, nothing more to download. **Task Scheduler** starts the server and Caddy with Windows (before anyone signs in) and restarts them within a minute if they stop; a third task makes the nightly backup (02:00, `--backup-at`). All three run as **LOCAL SERVICE**, a built-in account with few rights: it may read the program and certificates and write only the logs and backups |
| `install` | `localserver.py install` (as administrator; `--dry-run` shows the steps and changes nothing). Refuses until the business, built app, certificates and Caddy exist, and refuses a Python inside a user's folder (the service account cannot read it) unless `--allow-user-python`. Firewall: ports 80 and 443 for Caddy only, **private networks and local subnet only**. Power: never sleep or hibernate on mains. Shows the addresses for tills, the address and MAC to reserve in the router, and warns about a Public network or PostgreSQL not starting automatically. Safe to run again |
| `start`, `stop` | Start and stop the installed server and HTTPS (used for restores and updates) |
| `update` | After the new version is in place: stop, back up (`before-update`, never pruned), install packages, update the database, start. **If the database update fails, the backup is restored** and the server left stopped |
| `uninstall` | Removes the tasks and the firewall rule; the database, backups, certificates, logs and program are kept |
| Logs | The server logs to `backend\logs\app.log` and Caddy's errors to `https.log`, each at most 5 × 10 MB; the last backup's output to `backup-last.log` |
| Status | A **Tasks** line: App and HTTPS must be Running |
| Runbook | Doc 17: install order for a new PC, §8 install, §9 update, §10 remove; Python "for all users" and Caddy in §1 |

**Checked on this PC, without changing it:** `install --dry-run` on the trial server; Windows' Task Scheduler parsed all three tasks (LOCAL SERVICE; no time limit and restart every minute for App and HTTPS; 2 hours for Backup); a folder grant reaches files already inside it (no slow walk through every file); Caddy accepted the Caddyfile with its log; the served app wrote its log file; `status` showed the Tasks line.

**Found and fixed on the way:** the server's log file stayed empty, because Django sets up logging again when the app starts; the file log is now attached after that.

**Tests:** backend **488 pass on SQLite**, **488 on PostgreSQL**, and the **12** PostgreSQL-only tests pass (15 new in `test_local_windows.py`: the tasks' account, start-up, restart and time limits; the nightly backup; the firewall rule private and local-subnet only; the folder rights; install order; uninstall keeps the data; Python in a user's folder; the network warnings; Caddy's log; dry-run changes nothing; install refused until ready and outside local mode; the log file; update backs up then migrates; **a failed update puts the data back exactly**). OpenAPI unchanged. No new error codes.

**Not yet done (needs you):** the real `install` as administrator and the "done when" check, both on a **clean Windows PC from the runbook alone** (decided 5 Dec 2026: not on this development PC).

**Choices to note (tell me if you want them different):**
- Task Scheduler instead of Windows services: built in and enough here (start with Windows, restart on failure, no sign-in). A true Windows service would need a downloaded service wrapper (for example WinSW) or more Python packages.
- `update` expects the new version to be put in place by hand (or `git pull`) and the app built; a packaged release (one download) comes with the installer packaging, not yet planned.
- After a failed update the server is left stopped, on purpose, so nobody sells on a half-updated system.

### 4B.4 Two-till rehearsal — script ready (5 Dec 2026)

**Doc 18** is the step-by-step script for the product owner: install on a clean PC (also the 4B.3 check), connect two tills with the shop certificate, sell with the internet cut, sell with the server stopped (and reopen both apps with no server), bring it back, then check the books against fixed figures (6 sales, GHS 260.00, stock Milo 7, Sugar −2 with its flag, Bread 15) and restart the server PC. A results table to fill in, and what to note if something goes wrong.

Found while writing it: **staff accounts could not be added from the app** (only through the API, as the tests and the demo seed do). Fixed by the Staff screen below; the rehearsal now adds a cashier for Till 2.

### Staff screen — done (5 Dec 2026)

| Part | What was done |
|---|---|
| Staff page | New **Staff** in the menu (owners, general and branch managers: `access_control.member.view`). Everyone who can sign in, with each role and where it applies (whole business, branches or tills); people whose access is off are marked and listed last. Online only |
| Add a person | Name, phone or email (one box), a password typed twice, a role and where. An existing account (someone who works at another business too) is linked and keeps its own password. The owner role is offered only to owners |
| Change | Give another role, remove a role, **Forgot their password?** (a new password; the person is signed out on every device), **Turn off access** / **Turn access back on** (off signs them out at once; their records stay). Not offered on your own card, nor on an owner's card unless you are an owner |
| My password | **Settings → My password** for everyone: current password, new password twice. Other devices are signed out; this one stays signed in |
| Server | `POST /api/v1/members/{id}/password` (permission `access_control.member.edit`) and `POST /api/v1/auth/me/password` (any signed-in person; rate-limited like sign-in). Passwords are checked by the same rules everywhere (10 characters or more, not common, not only numbers), now also when adding a person. The audit records that a password changed, by whom, and how many sessions ended, never the password |
| Safety | A manager cannot set a password for an account that is **also used for another business** (`shared_account`): that would open the other business's data. Nobody can set their own password here (`self_change`) or an owner's unless they are an owner (`owner_only`) |

**Checked in the browser (demo, as the general manager):** the list showed the five demo people with roles and places; added a cashier for Till 1 by phone, who could then sign in; set a new password (the old one refused); turned access off (the new password refused too), then back on (signed in); the owner's card had no Change button and the role list had no Business Owner; Settings → My password refused a wrong current password.

**Tests:** 7 new backend tests in `test_staff.py` (adding a cashier for one branch who signs in; weak passwords refused; a new password signs the person out everywhere and is audited without the password; who may set one; an account shared with another business keeps its password; changing my own keeps this session and ends the others; turning access off). 7 new frontend tests for the screen's rules. 2 new error codes (`wrong_password`, `shared_account`). OpenAPI regenerated.

**Choices to note (tell me if you want them different):**
- A forgotten password is reset by a manager who tells the person the new one; there is no "forgot password" email or SMS (that needs an email or SMS service, and a local server may have no internet).
- People are not deleted, only have their access turned off, so their sales and records keep their name.
- A shared account (one person at two businesses) must change its password itself, in Settings.
