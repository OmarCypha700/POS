# 13 — Phase 3 Plan: Mobile POS MVP

**Date:** 2 December 2026
**Status:** Approved by the product owner with the §8 defaults (2 Dec 2026: "Approve, start 3.1"). Built (all increments done, 2 Dec 2026). Closes when the usability sessions (criterion 1, doc 14) and phone checks (doc 15) are in; they run alongside Phase 4 (doc 16 §2). See §10.
**Builds on:** Phase 2 (doc 11), roadmap Phase 3 (doc 03), PRD §5.1A, §7

## 1. Goal

A small shop owner can run the shop day to day from one phone, with or without internet:

> sign up, set the shop up, add products, sell for cash, mobile money, card or bank transfer (recorded, not processed), sell on credit to known customers and collect their debts, record expenses, and see at the end of the day what came in and what went out. At any time the owner can download all of the shop's data.

## 2. Already done in Phase 2 (not repeated)

Products, prices, barcodes, stock ledger and counts; cash checkout with receipts; offline selling with exactly-once sync; sales history; manager flags; install as an app; plan limits mechanism.

## 3. Scope

**In**

| Area | Delivered |
|---|---|
| Payment methods | Cash, plus **recorded** MoMo, card and bank transfer (optional reference number), and **split payment** across methods. Recorded methods are labelled "recorded, not verified" everywhere (PRD §7.7). No gateway |
| Customers and debts | Customer records (name, phone). **Sell on credit** to a customer (whole or part of a sale). **Record debt payments** (any method). Balance and statement per customer, derived from a ledger. All of it works offline |
| Expenses | Expense categories and expenses (amount, category, note, paid by cash or another method). Works offline |
| Categories | One level of product categories; filter by category at the till |
| Daily summary | Per day, in the business's timezone: sales count and total, totals by payment method, credit given, debts collected, expenses, cash expected in the drawer, estimated gross profit (labelled as an estimate when cost prices are missing). On the device for its own sales (offline), and on the server for the business (managers) |
| Receipts | Business name, address, phone and optional TIN on receipts; **share as text** (WhatsApp or any app, via the phone's share sheet) in addition to print |
| Getting started | A short setup checklist after sign-up (business details → first products → first sale); plan usage page (e.g. "Products 12 of 300") with limits from plan data |
| Data export | Owner downloads all business data as a zip: one file per kind of record plus a manifest with counts and checksums. This is the migration package format v1 (doc 06 §10), so it also starts Phase 9 |

**Out (later phases)**

Returns, refunds and voids (Phase 4, see D8); shifts and cash-up; discounts; tax calculation (see D2); payment gateways (Phase 6); multi-branch features beyond what exists; loyalty; supplier purchasing; SMS receipts.

## 4. Design

### 4.1 Events (contract changes)

| Event | Version | Change |
|---|---|---|
| `sale.completed` | **v3** (3.1, done) | Tender methods `cash`, `momo`, `card`, `bank_transfer`, each with an optional `reference`. v1 and v2 stay accepted |
| `sale.completed` | **v4** (3.3) | Adds the `credit` tender and `customer_id` (required when any tender is `credit`). Kept out of v3 so no app can send credit sales before the server can record customer debts |
| `customer.created` | v1 | New. A customer can be created offline (the device makes the id) |
| ~~`customer.updated`~~ | — | **Not built (3.3 decision, see §10).** Editing a customer's details is online only, with a version check |
| `customer.payment_recorded` | v1 | New. A debt payment (method, amount, optional reference) |
| `expense.recorded` | v1 | New (3.4, done). Amount, optional category, method, optional reference and note, who recorded it |

Each new event gets a JSON Schema in `contracts/sync/` (validated on both sides) and the same push guarantees as sales: idempotent, own transaction, never silently dropped.

### 4.2 Backend modules

| Module | Contents |
|---|---|
| `payments` (new, minimal) | Tender method catalogue and rules for recorded methods. Gateway attempts come in Phase 6 |
| `customers` (new) | Customer, CustomerLedgerEntry (append-only: debit on credit sale, credit on payment), balance projection, statement |
| `expenses` (new) | ExpenseCategory, Expense |
| `catalogue` | Category (one level) |
| `sales` | Split tenders; credit tenders write customer ledger entries in the same transaction |
| `reporting` (new) | Daily summary (server side), from sales, tenders, ledger and expenses |
| `migration` (new, export only) | Package exporter: JSONL per entity, manifest, SHA-256 checksums, counts and totals |

### 4.3 Rules that protect money

- A credit sale and its ledger entry are written together; a customer's balance always equals the sum of their ledger.
- A debt payment never reduces a balance below zero silently: an overpayment is recorded as customer credit and flagged.
- Customers created offline on two devices with the same phone number are both kept and flagged `possible_duplicate_customer`; merging comes later.
- A sale paid partly by recorded MoMo/card counts that part as "recorded, not verified" in every total.
- All calculations use the shared decimal rules; new golden vectors cover split payments and credit.

### 4.4 Frontend

| Screen | Change |
|---|---|
| Checkout | Payment panel: cash, MoMo, card, bank transfer, credit (with customer picker or quick-add), split amounts, optional reference; category filter |
| Customers (new) | List with balances, customer page with statement, "record payment" |
| Expenses (new) | Quick add, list for today |
| Today (new) | Daily summary for this device (offline) and, for managers, the whole business (online) |
| Receipt | Business details; Share button (Web Share API, falling back to copying text) |
| Settings (new) | Business details for receipts, plan usage, "Download my data" |
| Getting started | Checklist after sign-up |

Local database version 3 adds `customers`, `customer_ledger`, `expenses` and `categories`; the upgrade is tested with unsent sales present, as in Phase 2.

## 5. Work increments

Each ends with tests passing and is shown to you before the next.

| # | Increment | Done when |
|---|---|---|
| 3.1 | Payment methods and split payment (event v3, server, till UI, receipt) | Split and recorded-method sales sync once; totals by method correct; vectors pass both sides |
| 3.2 | Categories and faster product setup (category filter, quick add) | Owner adds a product in under 30 seconds |
| 3.3 | Customers and debts (ledger, events, credit sale, debt payment, statement) | Offline credit sale + payment sync once; balance = ledger sum; duplicate-phone flag |
| 3.4 | Expenses | Offline expense syncs once; appears in today's summary |
| 3.5 | Daily summary (device and server) | Summary equals the sum of the day's records, in business timezone, with estimates labelled |
| 3.6 | Receipts, getting-started checklist, plan usage page | Share works on Android Chrome; checklist guides a new owner to a first sale |
| 3.7 | Data export | Zip validates (checksums, counts, totals) and re-imports into an empty test instance with identical totals |
| 3.8 | Hardening: usability session script, demo update, phone-browser checks (S2 remainder) | Exit criteria reviewed |

## 6. Exit criteria

1. A new owner registers, adds a product and records a sale in **5 minutes or less without help**. Usability session with 5 shop owners, arranged by the product owner; I provide the session script and observation sheet.
2. A full offline day (cash, recorded MoMo, split payment, credit sale, debt payment, expense) syncs once; the server's daily summary equals the device's.
3. Recorded MoMo/card/bank amounts are labelled "recorded, not verified" on receipts, summaries and reports.
4. Every customer's balance equals the sum of their ledger after any mix of offline sales and payments.
5. Golden vectors for split payments and credit pass in pytest and Vitest.
6. Plan limits, including any new ones, are enforced server-side from plan data.
7. The owner can download a complete data export that passes validation and re-imports with identical totals.
8. No payment gateway is needed.
9. Tenant-isolation and permission-coverage suites include all new endpoints.
10. The demo script is updated and rehearsed on reset data.

## 7. Risks

| Risk | Mitigation |
|---|---|
| No way to correct a mistaken sale until Phase 4 | Recommend bringing a simple manager-approved full void forward if pilots need it (D8) |
| Debts disputed by customers | Statement shows every entry with date, receipt and who recorded it; ledger is append-only and audited |
| Offline duplicate customers | Flagged, not merged automatically |
| Owners assume MoMo is verified | Clear "recorded, not verified" labels; real verification only with gateways (Phase 6) |
| Tax obligations for VAT-registered shops | Not calculated in Phase 3 (D2); such shops are not the Phase 3 target and need GRA E-VAT work (S11) first |
| Scope creep from pilot feedback | Changes go through you; out-of-scope list in §3 |

## 8. Decisions — proposed defaults

These are the defaults I will build with unless you change them.

| # | Question | Proposed default | Why |
|---|---|---|---|
| D1 | Customers and debts in the first release? | **Yes**, simple: records, credit sales, debt payments, balances, statements. Optional credit limit per customer, warned but not blocked | Selling on credit ("book") is everyday practice in small Ghanaian shops; it fits the ledger design |
| D2 | Tax? | **Not calculated in Phase 3.** Prices are treated as final; receipts can show the business TIN if entered. Tax rates and VAT invoices come only after the GRA E-VAT assessment (S11) and advice from a tax professional | Avoids presenting unverified tax figures; most micro shops in the target are below the VAT registration threshold (to be confirmed in S11) |
| D3 | Plan limits | See table below (placeholders until you set prices) | Free tier generous enough for a real kiosk; limits stay plan data, changeable without a release |
| D4 | Credit limits | Optional per customer; exceeding warns the cashier and flags the sale for the owner; never blocks | Same principle as stock: offline sales cannot be refused |
| D5 | Reference number for MoMo/card/bank | Optional | Speed at the till; owners can make it required later (setting) |
| D6 | Receipts | On screen, print, and share as a PDF (changed 15 Dec 2026; first plain text). No receipt SMS | SMS costs money per message; sharing is free. A PDF carries the logo and keeps its layout. Receipts are not sent by SMS or email (ADR-065 covers alerts only) |
| D7 | History limits for the free plan | **None**: all history kept and visible | Limiting history risks data loss complaints; storage is cheap |
| D8 | Returns and voids | **Stay in Phase 4**, as in the roadmap. If pilot shops need it earlier, I propose a manager-approved full void as a small addition | Keeps Phase 3 focused; correction flows need approvals and stock reversal done properly |
| D9 | Expenses paid in cash | Reduce "cash expected in the drawer" in the daily summary; full cash-up is Phase 4 | Gives the owner a useful drawer figure now |
| D10 | Currency and timezone | GHS, Africa/Accra (as in Phase 2) | Unchanged |

**D3, proposed plan limits (placeholders)**

| Limit | Free Mobile | Paid Mobile | Business | Enterprise |
|---|---|---|---|---|
| Branches | 1 | 1 | 5 | unlimited |
| Registers (tills) | 1 | 3 | 20 | unlimited |
| Staff | 2 | 5 | 50 | unlimited |
| Devices | 2 | 5 | 50 | unlimited |
| Products | **300** (was 100) | 2,000 | 20,000 | unlimited |
| Customers | 200 | 5,000 | unlimited | unlimited |
| Data export | yes | yes | yes | yes |

## 9. Carried forward from Phase 2 (not part of Phase 3 unless you say so)

- **PostgreSQL** before real production hosting: run the `postgres` tests, safe-watermark rule, RLS (S5), separate DB roles.
- **Phone browsers** (S2 remainder): tested in increment 3.8 on whatever Android/iOS devices are available to you.
- **Push throughput** optimisations (S4), when large shops come on board.
- **GRA E-VAT assessment** (S11) before any VAT features.

## 10. Progress

### 3.1 Payment methods and split payment — done (2 Dec 2026)

| Part | What was built |
|---|---|
| Contract | `contracts/sync/sale.completed.v3.schema.json`: tender `method` is `cash`, `momo`, `card` or `bank_transfer`; amount must be above zero; optional `reference` (up to 100 characters). Credit moved to v4 in 3.3 (§4.1) |
| Shared rule | `tender_cases` in `contracts/test-vectors/sale-totals.json` (10 cases). Only cash gives change, from the cash payments in order. Same results from `apps/sales/calc.py` `allocate_tenders` (pytest) and `src/domain/sale.js` `allocateTenders` (Vitest) |
| Server | `SaleTender` gains `reference` and `verification` (`not_required` for cash, `recorded` for the others; migration `sales/0002`). New flag **`non_cash_overpaid`**: more paid by MoMo/card/bank than the total. The sale is recorded and flagged, never refused. A short split payment still raises `payment_short`. The sales API returns each payment's method, reference and verification |
| Till | Payment panel: Cash / MoMo / Card / Bank buttons. Choosing a non-cash method fills in the amount owed, with an optional reference field and the warning "Recorded, not verified. Check … before completing." **Split payment** adds a row for the amount still owed. The sale cannot be completed if MoMo/card/bank together exceed the total |
| Receipt and history | One line per payment, with its reference. Non-cash lines are starred: "* Recorded by the cashier, not verified by this app." Both sales lists show how each sale was paid; the server list marks "recorded, not verified". Sales saved on the device before 3.1 show as cash |
| Manager flags | Explanations for `non_cash_overpaid`; `payment_short` text is no longer cash-only |

**Tests:** backend 163 pass (10 new in `tests/test_sale_tenders.py`, 10 new vector cases); frontend 117 pass (vectors, recording split and refused payments, panel logic). ruff, import-linter, ESLint, OpenAPI regenerate clean.

**Checked in the browser** (demo build): as the cashier, one Milo sale with MoMo 20.00 plus reference and cash 20.00, giving change 5.00. It reached the server as a v3 event and was stored exactly as entered. At phone width, entering card above the total shows the error and disables Complete sale. The server's sales list shows the MoMo line as "recorded, not verified". No console errors. An offline split sale uses the same outbox path as before, which the engine tests cover; it was not repeated by hand.

### 3.2 Categories and faster product setup — done (2 Dec 2026)

| Part | What was built |
|---|---|
| Server | `Category` (name up to 60 characters, unique ignoring case; till order; archived, never deleted; at most 100). `Product.category` is optional. `/api/v1/categories` lists categories (`catalogue.product.view`); creating and changing them needs `catalogue.product.edit`, so no new permission was added. Products take `category` on create/edit and filter with `?category=<id>` or `?category=none`. New products cannot go into an archived category; existing ones keep their link. Category changes are audited. New error codes: `duplicate_category`, `unknown_category`, `too_many_categories` |
| Sync | Pull sends `categories` and each product's `category_id`. Older app versions ignore the new key |
| Device | Local database **version 3** adds a `categories` store. The upgrade forgets the pull cursor so the next sync downloads the whole catalogue again, giving products already on the device their category. Sales and the outbox are untouched (tested) |
| Till | Category buttons (All + each active category, in the owner's order). A search always looks across all categories and says so. A category archived while selected falls back to All |
| Products page | **Quick add**: name, price, category (or "New category…" created in the same step) and opening stock. SKU, barcodes and cost are under "More details". After saving it confirms "Added …", keeps the category and puts the cursor back on Name for the next product. If the product saves but the opening stock fails, it says so instead of hiding it. **Categories** card: add, rename, move up/down, archive, restore. Product list: category filter (including "No category") and a category label; product edit has a category picker |
| Demo seed | Drinks, Food, Household, Services, with all 12 products assigned |

**Tests:** backend 172 pass (9 new in `tests/test_categories.py`; the tenant-isolation fixture now includes a category); frontend 123 pass (upgrade v2→v3 with unsent sales, category filter and search, reorder). ruff, import-linter, ESLint, OpenAPI regenerate clean.

**Checked in the browser** against the existing demo data and the existing browser database:
- The app updated through "Reload to update" and the local database moved to version 3. The earlier sale was kept, and all 12 products were re-downloaded with the new category field.
- As the owner, I added "Plantain Chips" at GHS 5.00 with opening stock 20 in a new category "Snacks", all from one quick-add submit, in 7.7 seconds of automated input. The product, category and stock were saved; the form kept "Snacks" and returned to Name.
- I added "Drinks", moved it above Snacks, and moved Milo into it.
- On the till, the buttons read All / Drinks / Snacks. Each filter shows only its products. Searching "sug" while on Drinks found Sugar 1kg and showed "Searching all categories."
- The till layout was checked at phone width.

The exit-criterion target (an owner adds a product in under 30 seconds) still needs real people. It is part of the usability sessions in 3.8.

### 3.3 Customers and debts — done (2 Dec 2026)

| Part | What was built |
|---|---|
| Contracts | `sale.completed` **v4**: tender method `credit` and an optional `customer_id`, required when any part is on credit. New events **`customer.created` v1** (the device makes the id, so a credit sale can name a customer created offline) and **`customer.payment_recorded` v1** (method cash/MoMo/card/bank, amount, optional reference, who took it). 3 credit `tender_cases` added to the shared vectors (13 in total). Credit never gives change |
| Server | New `customers` module. `Customer` (name, phone stored as digits, optional credit limit, archived flag, balance). **`CustomerLedgerEntry`**: append-only, with database triggers like the other ledgers. Each entry has `balance_after`. The balance changes only together with a ledger entry, in the same transaction, with the customer row locked. The tests check that the balance equals the sum of the entries. A credit sale and its debt are one transaction: if the sale is rejected, no debt is written |
| Flags (never refusals) | `possible_duplicate_customer` (same phone), `credit_limit_exceeded`, `credit_not_allowed` (seller lacks `sales.credit.give`), `customer_overpaid` (the extra is held as the customer's credit), `archived_customer_used`, `unknown_customer` (the sale is kept without the customer), `plan_limit_exceeded` (`limits.customers`: Free 200, paid 5,000, Business/Enterprise unlimited) |
| Permissions | `customers.customer.view/create/edit`, `customers.payment.record`, `sales.credit.give`. Cashiers and supervisors can view, create, take payments and give credit. Branch managers and general managers can also edit. Accountants view. Existing businesses' roles gain these at start-up |
| API | `/api/v1/customers`: list (search by name or phone digits, `owing=true`, `active`), detail, edit, and `/statement` (latest 200 entries, newest first). Edits send `details_version`; a stale edit gets `stale_customer` (409). New error codes: `unknown_customer`, `customer_id_conflict`, `payment_id_conflict`, `invalid_phone`, `stale_customer` |
| Sync | Push results carry `customer_id` and `customer_version`, plus `payment_id` for payments. Pull sends `customers` with their balance, only to users who can view customers |
| Device | Local database **version 4** adds `customers` and `customer_entries`. The upgrade forgets the pull cursor so the next sync downloads everything, including customers. A resync never clears customers created here that have not been sent. **Balance shown** = the pulled balance plus this device's entries that the server has not yet included (worked out from `customer_version`). Nothing is counted twice, and rejected entries are not counted. Every write goes into the outbox in the same transaction |
| Till | **Add customer to sale**: search by name or phone, or create one with a name and optional phone, offline included. A **Credit** button appears for staff allowed to give credit. Credit can be split with cash, MoMo and so on. A credit amount needs a customer, and credit cannot exceed the total. Going over the credit limit shows a warning and the sale can still be completed. The receipt shows "On credit", the customer, and "Now owes" |
| Customers page | List with search, **Owing only**, and the total owed. Add a customer (works offline; the credit limit is a warning only). The detail page shows the balance and **Record a payment** (works offline, MoMo/card/bank marked "recorded, not verified", "All owed" button). The **statement** comes from the server with the running balance, plus this device's unsent entries marked "Not sent yet". **Edit details** works online only |
| Elsewhere | Needs attention handles customer and payment events. The sync line says "N waiting to send" and "Everything sent". Manager flags explain all the new flag types |

**Decisions made while building (for review):**
- **There is no `customer.updated` event.** Editing a name, phone, limit or archived flag needs a connection and uses a version check. Merging offline edits field by field would add a lot of complexity for little gain, since details change rarely and debts are what must work offline. Creating customers, selling on credit and taking payments all work offline.
- **Devices hold balances, not full ledgers.** The full statement loads from the server, so devices stay small however long a customer's history is.
- The D3 product limit is still left for 3.6, as planned (done in 3.6).

**Tests:** backend 195 pass (20 new in `tests/test_customers.py`, covering the offline day, balance against the ledger sum, atomic rejection, overpayment, duplicate phone, credit limit, credit without permission, exactly-once payments, append-only ledger, stale edit, permissions, pull, plan limit and audit). Frontend 151 pass (28 new: customer creation, credit sales, payments, balances before and after sync, rejected payment, upgrade to v4, panel rules). ruff, import-linter, ESLint, OpenAPI regenerate and build are clean.

**Checked in the browser** (demo, with the server stopped to be offline):
- The app updated and the local database moved to version 4.
- At the till I created "Ama Serwaa" (phone 024 412 3456) and sold 2 × Milo for GHS 70.00: cash 20.00 and credit 50.00. The receipt showed "On credit 50.00 · Customer Ama Serwaa · Now owes 50.00".
- On Customers I recorded a MoMo payment of 15.00 with reference MP2612. It showed "Owes GHS 35.00" with two "Not sent yet" entries.
- I restarted the server. The three events synced in one go, all accepted. The pulled balance was 35.0000 and was not double-counted.
- The statement loaded from the server with running balances 50.00 then 35.00.
- Setting a 30.00 credit limit online showed "Over the credit limit".
- A bug found here was fixed: the statement did not load on first open.

Exit criteria met: the customer's balance equals their ledger sum (server test plus device check), and an offline day synced once.

### 3.4 Expenses — done (2 Dec 2026)

| Part | What was built |
|---|---|
| Contract | **`expense.recorded` v1**. The device makes the id. Required: amount (above zero), method (cash, MoMo, card or bank transfer) and who recorded it. Optional: category, reference (non-cash only) and a note of up to 200 characters. The register is given, or null on a device that is not a till |
| Server | New `expenses` module. **`ExpenseCategory`**: up to 50 per business, unique ignoring case, ordered, archived rather than deleted. **`Expense`** is **append-only** with database triggers: never edited or deleted, and corrections come in Phase 4. Expenses record the branch (from the register or the till device, or none for a business-wide expense), who recorded them, device time and server time, and verification (`not_required` for cash, `recorded` for the others). Recording is audited, and so are category changes |
| Rules | Nothing recorded on a device is refused for business reasons. An unknown category is kept without a category and flagged `unknown_expense_category`. A category archived after it was chosen offline is kept. Recording without permission is kept and flagged `permission_changed`. Only contradictions are refused: an id already used (`expense_id_conflict`, checked across all businesses so nothing leaks) and the wrong currency |
| Permissions | `expenses.expense.record`, `expenses.expense.view`, `expenses.category.manage`. Supervisors, branch managers and general managers record expenses. **Cashiers don't by default**, because the money leaves the drawer; owners can add it to the Cashier role. Managers manage categories. Accountants and auditors view |
| Defaults | Every new business starts with Transport, Utilities, Rent, Shop supplies, Wages and Other. Businesses created before 3.4 (the current demo data) start with none; a manager adds them on the Expenses page |
| API | `/api/v1/expense-categories` (list, add, rename, reorder, archive). `/api/v1/expenses` lists newest first, with `from`, `to`, `branch`, `category` (an id or `none`) and `method` filters. `/api/v1/expenses/totals` gives the count, total and totals by method for the same filters. Staff limited to some branches see only those branches |
| Sync | Push results carry `expense_id`. Pull sends `expense_categories` |
| Device | Local database **version 5** adds `expense_categories` and `expenses`. As before, the upgrade forgets the pull cursor so everything downloads again. A resync may clear categories (the server owns them) but never expenses recorded here. The expense and its outbox event are saved in one transaction |
| Expenses page | **Record an expense**: amount, category buttons, paid with Cash / MoMo / Card / Bank (non-cash adds a reference field and "Recorded, not verified"), and a note. It works offline. **Today on this device** shows the count, total, totals by method and each expense, marked "Not sent yet" until synced. Managers online also see **Today, all devices (on the server)** with who recorded each expense, and the **Expense categories** card (the products categories card, reused) |
| Elsewhere | "Expenses" link in the menu for those who record or view expenses. Needs attention and manager flags handle expenses |

**"Appears in today's summary":** the Expenses page already shows today's totals on the device and on the server. The full daily summary (sales, payments, credit, expenses and cash expected in the drawer, in the business's timezone) is step 3.5. Since 3.5, "today" on the Expenses page is the business's day (Africa/Accra), not the device's local day.

**Tests:** backend 209 pass (14 new in `tests/test_expenses.py`, covering default categories, an offline day syncing once, filters and totals, unknown and archived categories, missing permission, who recorded it, contradictions, a cross-business id, append-only, category management and permissions, branch scope, pull and audit; the isolation fixture now includes an expense and an expense category). Frontend 162 pass (11 new: recording, references, no category or no till, refused input, today's list and totals, syncing once, rejection, upgrade from v4 keeping customers and unsent events). ruff, import-linter, ESLint, OpenAPI regenerate (`--fail-on-warn`) and build are clean.

**Checked in the browser** (demo; the server was stopped for the offline part):
- The app updated and the local database moved to version 5.
- As the owner, I added the categories Transport and Utilities on the Expenses page. They reached the device at the next sync.
- Offline, I recorded GHS 15.00 cash for Transport ("Trotro to the market") and GHS 120.00 MoMo for Utilities (reference ECG-778). Today on this device showed 2 expenses, GHS 135.00 (MoMo starred "recorded, not verified"), both "Not sent yet".
- I restarted the server. Both events synced once and were accepted with no flags. "Today, all devices" on the server showed the same GHS 135.00, by method, with "Ama Mensah" as the recorder.

### 3.5 Daily summary — done (2 Dec 2026)

| Part | What was built |
|---|---|
| One rule, two places | The sums are written once in Python (`apps/reporting/calc.py`) and once in JavaScript (`src/domain/summary.js`), and both run the same 8 golden cases in `contracts/test-vectors/daily-summary.json` |
| What a day shows | Sales count and total; takings by method net of change (cash, MoMo, card, bank transfer) plus credit; credit given; debts collected (count, total, by method); expenses (count, total, by method); money in (takings plus debt payments, excluding credit); **cash expected in the drawer** (cash in minus cash expenses, D9); and **estimated gross profit** |
| The day | Midnight to midnight in the business's timezone (`Africa/Accra` by default, D10). Records are placed by the time the device recorded them, the same on both sides, so an offline sale lands on the day it was made, not the day it synced. Records the server rejected are left out on both sides |
| Profit | Labelled an **estimate**. It uses each item's **current** cost price, not the cost when the stock was bought (stock valuation is later). Lines whose item has no cost price are left out, and the page says how many and how much of sales was counted. The device shows profit only if it has cost prices |
| Server | New `reporting` module (layer between sync and sales); reads other modules only through their selectors. `GET /api/v1/reports/daily-summary?date=&branch=&device=`. Permission `reporting.summary.view`: general managers, branch managers, supervisors, accountants and auditors. **Not cashiers**. Staff limited to some branches see only those; a branch outside their scope is 404 |
| Device | `deviceDaySummary` reads this device's sales, customer payments and expenses, works offline and counts records not yet sent. The till context now carries the business's timezone. The Expenses page's "today" now uses it too |
| Today page | New **Today** menu item. A day picker (previous/next, back to today). **This device**, always, with "N records have not reached the server yet" when relevant. For managers online, the **server** card with **Whole business** or **This device only**. MoMo, card and bank are starred "recorded, not verified"; cash expected says the opening float is not included |

**Tests:** backend 224 pass (15 new in `tests/test_daily_summary.py`: the golden cases, day bounds in Accra and Tokyo, an offline day adding up on the server and the same figures with the device filter, timezone placement, rejected events not counted, permissions and branch scope, bad parameters, default date). Frontend 177 pass (15 new: the golden cases, business date and day bounds including a DST change, the same offline day on the device giving the same figures as the server, timezone placement, rejected and unsent records, sales from before split payments). ruff, import-linter, ESLint, OpenAPI regenerate and build are clean.

**Checked in the browser** (demo; the server was stopped for the offline part):
- After the update, Today showed the same figures on the device and on the server: 2 sales, GHS 105.00, cash expected GHS 20.00, estimated profit GHS 19.50.
- Offline, I sold one Milo for cash. This device went to 3 sales, GHS 140.00, cash expected GHS 55.00, with "1 record has not reached the server yet".
- I restarted the server. The sale synced, and the server's **This device only** figures were identical to the device's, line for line.

Exit criterion 2 is met: a full offline day syncs once, and the server's daily summary equals the device's.

### 3.6 Receipts, getting started and plan usage — done (2 Dec 2026)

| Part | What was built |
|---|---|
| Receipt details | The business gets a **phone** (up to 30 characters) and a **receipt message** (up to 120), next to the existing TIN. The address printed is the **branch's** address. Changes are audited. `/auth/me` now sends these with the branch name and address, so the device caches them and **offline receipts show them too** |
| Receipt | Business name, address, "Tel …", "TIN …" (only what is set), receipt number and date in the **business's timezone**, lines, payments (recorded methods starred), change, customer and what they now owe, and the message at the bottom |
| Share | A **Share** button next to Print. It opens the phone's share sheet (WhatsApp or any app) with the receipt as a PDF file (changed 15 Dec 2026; first plain text). Where files cannot be shared (most desktops), it saves the PDF and says "Receipt saved as a PDF. Attach it in WhatsApp or a message." If the PDF cannot be made, it shares the plain text as before. Closing the share sheet does nothing more. No SMS (D6) |
| Settings (new page) | **Business details on receipts**: name, the till's branch address, phone, TIN ("Shown as given. This app does not calculate tax.") and the message. Saving refreshes this device's receipts at once, and other devices at their next start. **Your plan**: for example "Products 13 of 20000", with a bar per limit, "no limit" where unlimited, and "Limit reached". Menu link for those who edit the business or view the plan. Online only. "Download my data" comes with 3.7 |
| Plan usage | `GET /api/v1/reports/plan-usage` (permission `subscriptions.subscription.view`). Limits come from plan data, including per-business overrides. Each count comes from the module that enforces that limit (new selectors in accounts, catalogue, customers and organisations), so the page and the enforcement always agree |
| D3 limits | Products limit raised to **300** on Free Mobile and **2,000** on Paid Mobile, in the seed and by a data migration that changes only values still at the old seed value (an edited value is kept) |
| Getting started | A checklist at the top of the till for those who can edit the business: (1) business details for receipts, linking to Settings, (2) first products, linking to Products, (3) first sale. It shows "N of 3 done", then "You're set up" with Close. It can be hidden at any time (remembered on the device). Worked out from the device, so it also works offline |

**Tests:** backend 231 pass (7 new in `tests/test_receipts_and_usage.py`: receipt details reach `/auth/me` and are audited, length limits, only editors change them, usage counts match what the limits count, usage follows plan data and plan changes, only those who see the plan see usage, and the D3 migration keeps edited values). Frontend 187 pass (10 new: the receipt text with and without optional details, the date in the business timezone, share then copy fallback, a closed share sheet, neither available, and the checklist from nothing to a first sale). ruff, import-linter, ESLint, OpenAPI regenerate and build are clean.

**Checked in the browser** (demo):
- After the update the till showed **Getting started, 2 of 3 done**, with the business details step open (the demo already had products and sales).
- The link opened **Settings**. Plan usage showed Business POS: branches 2 of 5, tills 2 of 20, staff 4 of 50, devices 2 of 50, products 13 of 20000, customers 1 (no limit).
- I saved the address "Shop 12, Makola Market, Accra", phone, a demo TIN and "Thank you for buying!". Back at the till the checklist read **You're set up**.
- A cash sale's receipt showed all the new details and the message.
- **Share** passed the plain-text receipt to the share sheet. I stood in a stub for it because this desktop browser has none. Without it, the receipt was copied and the page said so.

**Still to check:** "Share works on Android Chrome" needs a real phone. It is on the 3.8 list (phone-browser checks), together with the usability session. The code uses the standard Web Share API, which Android Chrome supports over HTTPS or on localhost.

### 3.7 Data export — done (2 Dec 2026)

| Part | What was built |
|---|---|
| Package | Migration package **format 1.0** (doc 06 §10). A zip holding `manifest.json`, one JSONL file per kind of record (29 kinds, in import order) and `validation.json`. The manifest has the format, migration id, source installation and schema version, tenant and organisation ids, export time, change sequence, each file's count and SHA-256, the totals and a `not_included` list with reasons |
| What is in it | The business, branches, tills, people and their roles and scopes, devices, plan, categories, products, variants, prices, barcodes, stock movements and levels, customers and their ledger, expense categories and expenses, sync batches and received events, conflicts, sales with lines and payments, and the full audit trail. Every record keeps its id |
| What is not | **Password hashes, PINs and sign-in tokens** (people set a new password on the new system), the platform-staff flag, and the audit chain head (rebuilt on import). Platform data (permission catalogue, plans) is not copied: the destination has its own, and plans are matched by code |
| Explicit format | Each kind of record has its fields listed in `apps/migration/entities.py`, not taken from whatever the models look like. A test fails if a model or a field is neither exported nor deliberately left out |
| Validation | Format and major version (unknown major versions are refused), checksums, counts, every reference points inside the package, each record belongs to this business, **customer balance = sum of their ledger**, **stock level = sum of its movements**, the **audit hash chain** is intact, and the totals recomputed from the files equal the manifest. A forger who edits a file and fixes its checksum is still caught by the totals |
| Totals | Sales count and total, sale lines total, payments by method (net of change), expenses (count, total, by method), customer balances and ledger total, and stock on hand per item and branch. Computed from the database at export, from the files when validating, and from the destination after import. All three must be equal |
| Import | `import_package` into an installation that does **not** have this business yet. It is **all or nothing** (one transaction), keeps ids and timestamps, gives everyone an unusable password, rebuilds the audit chain head and moves the change counter past the imported records, then **reconciles** counts, totals and the audit chain before committing. Refused if the business or any of its people (same id, email or phone) are already there, or if a plan or permission is unknown |
| Download | `GET /api/v1/data-export`, permission `migration.data.export`, which only the **owner** has by default. The package validates itself before it is sent; if it does not pass, nothing is sent. The export is audited (`data.exported`, with counts). **Settings → Your data → Download my data**, online |
| Commands | `export_business <tenant> <file>`, `validate_package <file>`, `import_package <file> [--database]` |
| Layering | New `migration` module at the top layer. It is the one module that reads other modules' records directly, because a complete export has to |

**Tests:** backend 271 pass (40 new in `tests/test_data_export.py`: every model and field is accounted for (30 parametrised), the owner's download validates with the expected counts and totals, no secrets inside, only this business's records, only the owner downloads and it is audited, damaged and newer-version packages refused, consistent tampering caught by the totals, **re-import into an empty second database with identical totals, counts and audit chain**, a business imported only once, nothing half-imported when refused). The tenant-isolation suite now also unpacks the export and checks it holds nothing of another business. Frontend 188 pass (1 new: raw file responses in the API client). ruff, import-linter, ESLint, OpenAPI regenerate and build are clean.

**Checked for real** (command line, on the demo database):
- I exported the demo business: 411 records in 29 files. `validate_package` said ok.
- I made a **new, empty installation** (a new SQLite file, `migrate` from scratch) and ran `import_package`. It imported and reconciled.
- In the new installation: 5 sales, GHS 208.00; expenses GHS 135.00; customers owe GHS 35.00 (equal to their ledger); stock on hand identical for all 23 item-branch pairs; payments by method identical. The audit chain verifies there.
- The download button in Settings was not clicked in the browser: the demo pane was in use (signed out) at the time, and a browser download would save a file to your computer. The endpoint behind it is covered by the tests above.

**Later (Phase 9):** a background export for very large businesses, delta packages and cutover, encrypted transport, PostgreSQL `REPEATABLE READ` for the export snapshot, and a way for moved staff to set their password.

### 3.8 Hardening — done, with two checks left for you (2 Dec 2026)

| Part | What was done |
|---|---|
| Usability session | **Doc 14**: consent text, the task card ("register, add a product, sell it"), a facilitator script that gives no help, an observation sheet with timings and stumbles, and the rule for criterion 1: **at least 4 of 5 owners finish in 5:00 or less without help**. §6 records my own dry run on a phone-sized screen. It is not evidence, but it found three problems, all fixed (below) |
| Fixes from the dry run | On a phone the menu is now one row that scrolls sideways, with the business name and **Sign out** above it (it used to wrap onto three lines). An empty till says "No products yet. **Add your first product**" to those who can add products. The "Added …" message after a new product links to **Sell it at the till** |
| Phone checks | **Doc 15**: how to reach the demo from a phone over a secure address (hosted HTTPS, or Android over USB with `chrome://inspect` port forwarding), a 12-step checklist (install, airplane mode, app restart, phone restart, sync once, Share, Print, 3 days unused, rotation) and a results table per phone. Spike S2 now points to it |
| This device | **Settings → This device**, for every role and offline: secure address, app saved for offline use (service worker), storage kept by the browser (asks once), space used and available, installed as an app, share sheet. Settings is now in everyone's menu for this |
| Demo | The seed now gives both branches fictional addresses, the business a phone and a receipt message (no TIN). **Doc 12** is updated for Phase 3 and was rehearsed on reset data |

**Tests:** backend 272 pass (1 new: the demo seed has receipt details and six expense categories). Frontend 191 pass (3 new: a ready phone; storage asked to be kept only once, with what is missing explained; an iPhone home-screen app counted as installed, and storage errors not breaking the page). ruff, import-linter, ESLint, OpenAPI regenerate and build are clean.

**Rehearsed** on freshly reset demo data, at phone size (375 × 812):
- As **cashier**: chose Till 1, the menu fitted on one scrolling row, sold Milo for GHS 50.00 cash (change GHS 15.00). The receipt showed the Accra address, "Tel 030 000 0000" and the message. **This device**: secure ✓, offline ✓, space ✓; storage kept, installed and share ✗, as expected in a desktop browser pane.
- As **owner**: **Today** showed the cashier's sale on the server (1 sale, GHS 35.00, cash expected GHS 35.00, estimated profit GHS 6.50). **Settings** showed the receipt details, the plan (branches 2 of 5, tills 2 of 20, staff 4 of 50, devices 2 of 50, products 12 of 20000) and Your data.

#### Exit criteria review (§6)

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | New owner registers, adds a product and sells in ≤ 5 min without help | **Waiting for you** | Needs the 5 real sessions in doc 14. My dry run is not evidence |
| 2 | Full offline day syncs once; server summary equals device | Met | 3.5: offline sales synced once and **This device only** on the server matched the device line for line; `tests/test_daily_summary.py` and the JS twin |
| 3 | Recorded MoMo/card/bank labelled "recorded, not verified" | Met | Receipts (3.1), Today (3.5), shared receipt text (3.6) star them with the note |
| 4 | Customer balance = sum of ledger after any mix of offline sales and payments | Met | 3.3 tests and browser check; the export validator checks it for every customer (3.7) |
| 5 | Golden vectors for split payments and credit pass in pytest and Vitest | Met | `contracts/test-vectors/` run by both suites (3.1, 3.3, 3.5) |
| 6 | Plan limits enforced server-side from plan data | Met | Limits read from plan data; tests change a plan and see the effect; plan usage counts come from the same selectors (3.6) |
| 7 | Owner downloads an export that validates and re-imports with identical totals | Met | 3.7 tests (second database) and the command-line run on demo data |
| 8 | No payment gateway needed | Met | Other methods are recorded only; nothing calls a provider |
| 9 | Tenant-isolation and permission-coverage suites include all new endpoints | Met | Both suites walk every registered URL pattern, so new endpoints are included automatically; the isolation suite also unpacks the export (3.7) |
| 10 | Demo script updated and rehearsed on reset data | Met | Doc 12, rehearsed above |

**Also still open from earlier steps** (not exit criteria, but promised): "Share works on Android Chrome" (3.6) is step 9 of doc 15, and the phone storage results finish spike S2.

**Phase 3 can close** when the doc 14 sessions meet criterion 1 and the doc 15 phone checks have no blocker (no offline sale lost or sent twice). If a session shows friction, I fix it and you rerun only what is affected.
