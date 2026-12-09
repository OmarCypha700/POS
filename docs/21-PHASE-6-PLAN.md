# 21 — Phase 6 Plan: Payments, Reconciliation and the Pricing Assistant

**Date:** 6 December 2026
**Status:** Accepted by the product owner on 6 December 2026, with the defaults in §8. Progress in §12.
**Builds on:** Phase 4 (doc 16), Phase 5 (doc 19), roadmap Phase 6 (doc 03), PRD §7.7–7.8 and §9.3, doc 05 §8–9 (provider interface, fee model, gross-up), doc 08 (webhook threats and payment tests), ADR-020.

## 1. Goal

A shop can **take mobile money or card payments through its own payment-provider account** and see them **confirmed by the provider, not by the cashier**. It can then **match what the provider says it paid** against its sales, and **work out what payment fees cost it**. A manager can then **plan prices that absorb those costs**. Nothing is ever added as a surcharge, and no price changes without approval.

> A customer at Till 1 pays GHS 46.00 by mobile money. The cashier presses **Request payment**, and the customer approves the prompt on their phone. The till shows **Paid, confirmed by the provider**, and the sale completes. At the end of the week the owner sees every confirmed payment and what the provider settled. Anything paid but not attached to a sale, or recorded but never confirmed, is listed. Fees cost about N% of sales on the shop's real payment mix. The assistant suggests new prices that keep the margin, and the general manager approves them before they apply.

Manual recording (cash, "MoMo recorded by the cashier", card on a separate machine) stays exactly as it is, offline too. Phase 6 adds a **verified** path beside it. It does not replace the manual one.

## 2. Where things stand

- **Phase 5** is complete except exit criterion 6 (two-step sign-in, paused by you on 6 Dec 2026).
- **Phase 4B:** the clean-PC install and the two-till rehearsal (doc 18) are still with you. **Phase 3:** usability sessions and phone checks, also with you.
- Phase 6 does not depend on them. Anything those checks find still comes first.

## 3. What exists already

| Area | Today | Missing for Phase 6 |
|---|---|---|
| Tenders | Cash, MoMo, card, bank transfer, credit, split payments. Each electronic tender is marked `recorded`, shown with a star on receipts and in reports ("recorded by the cashier, not verified") | A `verified` tender linked to a provider payment |
| Refunds | Returns and voids record the refund method. Electronic refunds are done by hand outside the app | A refund sent through the provider for a verified payment |
| Reports | Payment methods, discounts, voids and returns, shifts, sales by many cuts; CSV | Verified against recorded; provider settlements; fees |
| Prices | `PriceVersion` is append-only, with who changed it. Products are edited online with `catalogue.product.edit` | Recommendation runs, preview, approval before applying |
| Approvals | Rules per action with a threshold, waiting times, who approves by permission, no self-approval, offline PIN approvals | A "price change" action |
| Secrets | Fernet encryption with a key outside the database (written for two-step sign-in) | Reused for provider keys |
| Background work | None; ADR-044 (Celery) is still only proposed | Checking slow payments (see D6-6) |

## 4. Scope

| In | Out (later, or only if you say so) |
|---|---|
| **S9 check:** Paystack and Hubtel capabilities, onboarding and terms, from official sources only, ending in a provider decision (ADR-052) | Being a payment aggregator, holding or moving merchant funds (PRD non-goal) |
| Provider interface, the business's own provider account, a fake provider for tests | Card numbers or CVV ever touching our servers |
| **Paystack** (if S9 confirms it fits) in test mode first: request a payment at the till, confirmation by signed webhook and by asking the provider directly | Payment terminals and card readers wired to the till (Phase 7 hardware, after S10) |
| A Hubtel **evaluation report and decision**. An adapter only if you choose it | Customer-facing surcharges for any payment method (PRD §7.8) |
| Refunds through the provider for verified payments, with the existing approval rules | Vouchers and gift cards (PRD §7.7 lists them; needs its own design) |
| Reconciliation: confirmed against recorded, paid-not-used, settlements, CSV | Automatic bank-statement matching |
| Fee schedules entered by the business with where and when they were checked; effective fee cost | Shipping any fee values ourselves |
| Pricing assistant: run, preview, approve, apply as new price versions, with history | Changing prices on a schedule or automatically |
| Data export format 1.4; isolation, matrix, escalation, demo script | Tax on fees and VAT (waits for S11) |

## 5. Design

### 5.1 Provider check first (S9, step 6.0)

Before any adapter code, a written check of each provider from its **official documentation and terms only**. Nothing is assumed now (doc 05 §8):

- Channels in Ghana: which mobile money networks, cards, bank, QR.
- Whether a shop can **use its own account** and receive settlement directly, and how our system connects (the shop's API keys, or a partner or OAuth-style model).
- How a payment is started at a counter. For example, a prompt sent to the customer's phone, a link or QR code the customer opens, or a terminal.
- Webhook authentication, the server-to-server status check, idempotency, timeouts, test mode and sandbox, rate limits.
- Refunds: full and partial, timing, whether they can fail.
- Settlement reports: available by API or download, and in what form.
- Published fees, caps and minimums, **with the page and date**. These go into the report as a reference only. The business still enters its own schedule (§5.6), because rates can be negotiated and can change.
- Terms affecting us as software for merchants. For example, whether a platform must register as a partner. Anything that looks like a licensing or regulatory question is **marked for professional advice**, not answered by us.

Output: `docs/spikes/S9-payment-providers.md` and **ADR-052 (payment provider)**, brought to you for a decision before 6.2.

### 5.2 Accounts, attempts and events

- **ProviderAccount** (per business): provider, test or live, display name, credentials **encrypted** with `PAYMENTS_KEY` (falls back like `MFA_KEY`; on a local server, a key file backed up with the secret key), status, last check. The key is never shown again after it is saved; you can only replace it. Managed by the owner only (new permission `payments.account.manage`).
- **PaymentAttempt**:
  - who asked, till, branch, the sale's id from the till (made on the device before the sale completes), amount and currency, channel (for example MoMo and network), the customer's number (masked when shown);
  - provider reference; status `requested → pending → succeeded | failed | expired | cancelled`;
  - `verified_at` and `verification_source` (`signed_webhook` or `server_check`), and the amount the provider confirmed.
- **ProviderEvent**: every webhook stored **raw, before anything else**. It is unique on the provider's event id, and its signature result is recorded. It is then processed once. A duplicate is stored as a duplicate and changes nothing.
- A payment counts as **succeeded only after a server-to-server check** agrees with the webhook (doc 05 §8). Nothing the customer's phone, a redirect or a screenshot says ever counts (PRD §7.7).

### 5.3 At the till

1. The cashier chooses **Request payment** (shown only when the business has an account, the till is online and the cashier may use it: `payments.gateway.use`, which cashiers get). They choose the channel (for example MoMo, and the customer's number) and confirm the amount.
2. The server creates the attempt and asks the provider. The till shows **Waiting for the customer to approve…** and a **Cancel** button, and asks the server for the status every few seconds. The server checks with the provider on those requests, at most once every few seconds per attempt.
3. **Paid, confirmed by the provider:** the till completes the sale with a tender marked `verified`, linked to the attempt. The receipt prints "Confirmed by <provider>, reference …" instead of the star.
4. **Failed, cancelled or timed out:** the cashier can try again, or take cash or record a payment by hand as today. **A sale is never blocked** by a provider problem.
5. **The internet drops while waiting:** the attempt stays on the server. When the till is back online it shows the result. If the customer was charged but the sale was finished some other way, the payment shows up as **paid, not used** (§5.5).

On sync, the server checks a verified tender against its attempt. It must belong to the same business, have succeeded, have the same amount, and not already be used by another sale. If anything is off, the sale is **kept** and flagged for a manager (`payment_unverified`), like every other till problem since Phase 2.

**Split payments** work as today. One tender can be a verified payment and the rest cash or recorded.

### 5.4 Refunds

- A return or void of a sale paid by a verified payment offers **Refund through <provider>** (online only). Otherwise the cashier refunds by hand as today.
- The existing refund approval rules apply unchanged. The provider refund is only sent after approval.
- The refund has its own status. A refund the provider rejects is shown to a manager. It is never marked as done when it is not.
- Partial refunds only if S9 confirms the provider supports them.

### 5.5 Reconciliation

On a new **Payments** page (owner, general manager, accountant; branch managers for their branches: `payments.reconciliation.view`):

- **Confirmed payments** by day, till, channel and status, with references.
- **Recorded, not confirmed:** electronic payments typed in by cashiers, which are a reminder to check them against the provider's own app.
- **Paid, not used:** provider payments that succeeded but are on no sale. These are refunded through the provider with approval, or attached to a sale by a manager, and the action is audited.
- **Still waiting:** attempts pending for longer than the timeout, with **Check now**.
- **Settlements:** what the provider says it paid into the shop's account and for which payments. It is fetched by API or uploaded as the provider's own file, depending on what S9 finds. Differences are listed. Nothing is changed to make them match.
- Everything downloads as CSV, like the other reports.

### 5.6 Fees and their cost

- **Fee schedules** per business, per provider and channel: rate, fixed amount, cap, minimum, start and end dates, and **where it was checked and when** (a required field). The owner or general manager enters them (`pricing.fees.manage`). **We ship none.** The S9 report only shows where to look.
- **Effective cost report:** for a period, the payment mix (from real sales, or a mix you type in), and the fee for each channel and in total as a share of sales.
  - When the provider reports the actual fee on a payment, that figure is used.
  - Otherwise the fee is worked out from the schedule and labelled **estimated**.
  - Manual and cash payments have no fee unless the business enters one, for example for its own card machine.
- The calculation follows doc 05 §9 exactly: fee on the gross amount, caps and minimums, and the gross-up worked out with `Decimal`. Tests use **made-up example rates**, named as examples.

### 5.7 Pricing assistant

- **Run** (`pricing.recommendation.run`, for the owner, general manager and inventory manager):
  - choose products or categories;
  - choose a strategy: keep the profit amount, keep the margin %, or a manager's own % change;
  - use the payment mix and fee schedules;
  - set rounding (for example up to the next 0.10), a minimum margin, a largest increase, and exclusions.
  Each run is saved and never changed.
- **Preview:** old price, new price, cost, margin before and after, and why. Products without a cost price are listed and left out.
- **Ask to apply:** the selected changes go to the approvals engine as one request (new action `pricing.price_change`). It is approved by someone with `pricing.price_change.approve` (owner and general manager by default), **never by the person who ran it**.
- **On approval** new `PriceVersion`s are written with who ran it, who approved it, the reason and the run, then sent to the tills at their next sync. Nothing is applied before approval or applied on its own. A one-off price edit on Products works as today.
- **History:** every price change with old and new values, who and why, already in the audit log. The run adds "suggested by the pricing assistant, run N".
- The screen says plainly that this is **planning, not a surcharge**: the same price for every way of paying (PRD §7.8).

### 5.8 Safety and records

- Webhook endpoint per account (`/api/v1/payments/webhooks/<provider>/<account id>`). It is public but verified, rate-limited, and answers quickly; the work happens after the raw event is stored.
- **A local server on a shop's network usually cannot receive webhooks** from the internet. There, payments are confirmed by the server-to-server check only (§5.3 step 2). This is slower but needs no open port, and it is stated in doc 17.
- No card numbers or CVV are ever sent to us. Customers' phone numbers are kept masked in lists. Provider secrets never appear in logs, exports, the audit log or error messages.
- Every account change, payment result, refund, attached payment, fee schedule, recommendation run and approval is in the audit log with a sentence.
- **Data export 1.4:** payment attempts, events (without secrets), refunds, settlements, fee schedules, recommendation runs. Provider accounts are exported **without credentials**, so the owner re-enters keys after a move.

## 6. Increments

| Step | What | Done when |
|---|---|---|
| 6.0 | **S9 provider check** (§5.1): Paystack and Hubtel from official sources; ADR-052 | You have read the report and chosen the first provider (and whether to build Hubtel) |
| 6.1 | Accounts, attempts, events, the provider interface and a **fake provider** (tests and demo); webhook endpoint; encryption; permissions; matrix and escalation tests | A full payment, a duplicate webhook, a forged webhook and a server-check mismatch each behave as §5.2 says, against the fake provider |
| 6.2 | **The chosen provider's adapter** in test mode. Needs your test account and keys (§10) | A test payment succeeds and fails in the provider's test mode, confirmed by its webhook and by the server check |
| 6.3 | **At the till** (§5.3): Request payment, waiting, cancel, verified tender, receipts, sync checks, offline fallback | A sale paid this way completes with a verified tender; a dropped connection and a timed-out payment never lose or block a sale |
| 6.4 | **Refunds** through the provider (§5.4) | A verified payment is refunded after approval; a refused refund is shown, never marked done |
| 6.5 | **Payments page and reconciliation** (§5.5) | Confirmed, recorded, paid-not-used, waiting and settlements match the records; CSV |
| 6.6 | **Fee schedules and effective cost** (§5.6) | Fees only from entered schedules with their source; figures match hand-worked examples, caps and minimums included |
| 6.7 | **Pricing assistant** (§5.7) | A run's prices match hand-worked examples; nothing applies before approval; self-approval refused; tills get the new prices |
| 6.8 | **Hardening:** isolation, matrix and coverage for new endpoints, export format 1.4, demo script sections, rehearsal on reset data, exit review | All exit criteria reviewed |

6.1, 6.5 (from recorded payments), 6.6 and 6.7 do not need a provider account. If your test account takes time, they can go ahead in that order.

## 7. Exit criteria

1. A payment counts as confirmed only when the server's own check with the provider (server to server) says it is paid, for the amount asked. A signed webhook makes that check happen at once but never decides alone; a local server, which cannot receive webhooks, relies on the check alone. A redirect, a screenshot, the till's word or a webhook on its own, forged or genuine, never confirms one. *(Wording follows ADR-052, accepted 6 Dec 2026; it read "the signed webhook **and** a server-to-server check agree".)*
2. Duplicate webhooks and repeated checks change nothing (idempotent), tested by replaying them.
3. Confirmed and recorded payments are told apart everywhere: till, receipt, sale, reports, export.
4. A provider failure, a timeout or a lost connection never blocks or loses a sale. A payment taken but not used is always listed.
5. Money goes to the business's own provider account. The platform never holds it, and the code has no path that could.
6. Fee values come only from schedules the business entered, each with where and when it was checked. Effective cost and gross-up figures match hand-worked examples.
7. Price recommendations are tested against worked examples and applied only after approval by someone other than the requester. No surcharge on any payment method, by default or otherwise.
8. Provider secrets are encrypted, never shown again, never in logs, exports or the audit log.
9. Tenant isolation, the permission matrix and escalation tests cover every new endpoint. The demo script is updated and rehearsed on reset data (with the fake provider, and the real one in test mode if available).

## 8. Decisions — accepted 6 December 2026 (the proposed defaults)

| # | Question | Proposed default | Why |
|---|---|---|---|
| D6-1 | First provider | **Decide after 6.0**, Paystack expected (PRD) | Its fit must be checked, not assumed |
| D6-2 | How a business connects | **Its own account and API keys**, entered by the owner, encrypted. A partner or OAuth model if S9 finds one | Merchant-owned settlement (PRD §7.7); no funds through us |
| D6-3 | Payment types at the counter first | **Mobile money prompt to the customer's phone**, then whatever card or QR path S9 finds that needs no hardware | MoMo is how most small Ghanaian shops are paid; terminals wait for Phase 7 |
| D6-4 | Who may request a payment | **Cashiers and up** (`payments.gateway.use`); on plans that include it (new entitlement `payments.gateway`, Business plan and up) | It is part of selling; a cost and support item on the plan |
| D6-5 | Who connects the account | **Owner only** | It decides where the shop's money goes |
| D6-6 | Checking slow payments | **The till's status requests trigger the server check**, plus `manage check_payments` for a scheduled task. No Celery yet | Avoids a new service; ADR-044 stays proposed |
| D6-7 | Timeout for a waiting payment | **3 minutes**, then the cashier is offered other ways to pay. The attempt keeps being checked for 24 hours | Long enough to approve on a phone, short enough for a queue |
| D6-8 | Refunds through the provider | **Offered, not forced**, under the existing refund approval rules | Some shops refund in cash anyway |
| D6-9 | Who approves price changes | **Owner and general manager** (`pricing.price_change.approve`); never the person who ran it | Prices are business-wide |
| D6-10 | Rounding default | **Up to the next 0.10** (the shop can change it) | Matches how shelf prices look; never rounds below cost |
| D6-11 | Hubtel | **Evaluation report only** unless you choose to build it after 6.0 | PRD: "next provider to evaluate" |
| D6-12 | Test webhooks on this PC | **Signed test events in the test suite**, and the server check against the provider's test mode. No tunnel software installed | Needs no new software; the live path is checked when hosted (Phase 8) |

## 9. Risks

| Risk | Mitigation |
|---|---|
| The customer is charged but the sale is finished another way | "Paid, not used" list; refund through the provider with approval; audited |
| A provider's terms make merchant-owned accounts hard for software like ours | Found in 6.0 before any code; you decide; fall back to manual recording, which keeps working |
| Regulatory questions about payment software in Ghana | We hold no funds. Anything unclear is marked for professional advice; no claim of compliance is made |
| A webhook is forged | Signature check, raw storage first, and success only after the server check (exit criterion 1) |
| Secrets leak through logs or exports | Encrypted, masked, excluded; a test searches logs, exports and audit entries for a test key |
| Local-server shops cannot receive webhooks | Confirmation by server check only; documented |
| Fee schedules go out of date | Each carries its check date; the report shows when a schedule is over 6 months old |
| Price suggestions look like surcharging | The same price for all payment methods; wording reviewed; PRD §7.8 shown on the screen |
| Provider test accounts take time | 6.1, 6.5, 6.6 and 6.7 go ahead with the fake provider |

## 10. What I need from you

- **Decisions** in §8 (or "accept the defaults").
- After 6.0, the **provider choice**.
- For 6.2:
  - a **test account** with the chosen provider, which you create, since I don't create accounts;
  - its **test keys** in `backend/.env` (already ignored by git). I will add the variable names to `.env.example`. **Live keys never go on this PC.**

## 11. Carried forward (not in Phase 6 unless you say so)

- **Two-step sign-in** (paused) and its exit criterion.
- **Row-level security (S5), separate database roles, production hosting**: Phase 8, before real customer data, and before any live payment keys are used outside your own tests.
- **GRA E-VAT (S11)**, including tax on fees.
- **Payment terminals and printers** (Phase 7, S10).
- **Phase 3** usability sessions and phone checks; **Phase 4B** clean-PC install and two-till rehearsal.

## 12. Progress

### 6.0 Provider check (S9) — done (6 Dec 2026)

Report: [spikes/S9-payment-providers.md](spikes/S9-payment-providers.md). Proposed decision: [ADR-052](adr/ADR-052-payment-provider.md). Read from the providers' official documentation, pricing pages and terms only; nothing tried against an account yet.

| Finding | Effect on this plan |
|---|---|
| Paystack: Ghana MoMo (MTN, AT/Airtel, Telecel) by Create Charge, with 180 seconds to approve. Hosted checkout link for MoMo and cards. Verify endpoint. **Signed, timestamped webhooks, sent only for successes.** Partial refunds with our own reference. Settlements API. Actual fee on each payment. No IP allowlist | Fits §5.2–5.5 as designed. Failures are found by Verify; the 3-minute timeout (D6-7) matches the 180-second network limit; a local server confirms by Verify alone |
| Paystack published Ghana pricing (reference only): 1.95% local, next-working-day settlement, volume discounts | Shops still enter their own schedule (§5.6); nothing shipped |
| Paystack terms: the merchant must not share secret keys "with any unauthorised persons"; nothing on third-party POS software. Charge and checkout need an email | **Questions for Paystack before live use** (S9 §7); test mode is unaffected |
| Hubtel: unsigned callbacks, a mandatory per-merchant IPv4 allowlist (max 4), a possible OTP step for walk-in MoMo, whole-order refunds within 45 days, pricing behind a sign-in; an excellent sandbox | Not built now; revisit after Phase 8 hosting (this is the roadmap's "Hubtel evaluation report") |
| A second way to pay: a QR code of the provider's checkout link, paid on the customer's phone | Added to 6.3; needs a QR library (small dependency decision then) |

**Decided:** ADR-052 accepted on 6 Dec 2026 (Paystack first, test mode; Hubtel not built now).

### 6.1 Accounts, attempts, events and the fake provider — done (6 Dec 2026)

New module `apps/payments` (between sales and customers in the layer order). Backend only; the till and settings screens come in 6.3.

- **Provider accounts** (`/api/v1/payment-accounts`, owner only: `payments.account.manage`). Keys are checked by the provider's adapter, saved **encrypted** (`PAYMENTS_KEY`, else derived from the secret key; a different derivation from two-step's) and never returned: the API shows a hint such as "…1234" and the webhook address to paste into the provider's dashboard. **Check** asks the provider whether the keys work. **Live mode is refused** until `PAYMENTS_LIVE_ALLOWED` is switched on, which waits for Paystack's answers (ADR-052).
- **Payment attempts** (`/api/v1/payment-attempts`, `payments.gateway.use`): the till's id makes a retried request ask once; till and branch scope checked; plan feature `features.payments_gateway` (Business and Enterprise). The customer's full number goes to the provider once and is **not kept** (shown as 024\*\*\*\*561). The till's status request runs the **server check** at most every 3 seconds; **Cancel** stops waiting, but the attempt is still checked, so a customer who pays late shows up. `manage check_payments` (D6-6) checks everything still open and expires attempts after 24 hours (D6-7); the 3-minute till timeout is returned for 6.3.
- **The one rule:** an attempt becomes *succeeded* only from the server's own check, for the amount and currency asked. A different amount becomes **mismatch** (never counted as paid; a manager checks it, 6.5). A failure after success never downgrades it.
- **Webhooks** (`/api/v1/payments/webhooks/<provider>/<account id>`, public, 120 a minute): stored raw and committed first, outside the request transaction; signature checked; then the server check runs at once. A **duplicate** is stored pointing at the first and changes nothing; a **forged** one is stored as *bad signature* (HTTP 401) and changes nothing, and cannot use up a real event's id. Over 64 KB is refused. A webhook can only reach payments of its own account.
- **Fake provider** (tests, `dev` and `demo` settings only; never in production settings): the number's last digit picks the outcome (0 declines, 8 confirms a different amount, 9 never answers, others approve after 5 seconds, at once in tests). Its webhooks are signed like Paystack's older scheme. It reports no fees; we invent none.
- **Permissions** (62 now): `payments.account.manage` (owner), `payments.gateway.use` (cashier, supervisor, branch manager, general manager), `payments.reconciliation.view` (general manager, branch manager, accountant). Matrix (doc 20, contracts) and OpenAPI regenerated; the Roles screen shows a "Payments through a provider" group, with a warning on connecting the account.
- **Audit:** 9 new actions in a new area "Payments through a provider", none carrying keys or the full number.
- **Export:** the three tables are listed as left out until format 1.4 (6.8); keys will never be exported.
- **Exit criterion 1** reworded to match ADR-052 (the server check decides; a webhook only speeds it up), see §7.

Tests: `tests/test_payments.py` (33) covers a full payment, duplicate, forged and disagreeing webhooks, a mismatch, a decline, cancel then late payment, expiry, the check rate, plan and account checks, branch scope, a webhook naming another business's payment, a changed server key, and keys absent from responses, the audit log and the logs. Tenant isolation, policy coverage and the permission matrix include the new routes. Backend: 678 passed on SQLite, 690 on PostgreSQL (11 skipped); ruff, import layers and OpenAPI validation clean. Frontend: 370 tests pass.

**Left for later steps:** the Paystack adapter (6.2); till screens, verified tender and sync checks (6.3); a note in doc 17 that a local server confirms by the server check only and should run `check_payments` on a schedule (6.3, with the till screens).

### 6.5 Payments page and reconciliation — done (6 Dec 2026)

A **Payments** page (menu: Payments; `payments.reconciliation.view`) built like Reports: the server builds each table, the screen and the CSV are the same table, with a period, a branch and quick periods.

| List | What it shows |
|---|---|
| Payments through the provider | Every payment asked: till, staff, network, masked number, status, amount asked, amount the provider confirmed, the fee **the provider reported** (blank when none), how it was confirmed, and the sale (or "Not used"). Totals add only confirmed amounts |
| Confirmed payments by day | Count, amount, reported fees, not used, not paid |
| Paid, not used | Confirmed but on no sale, each with **Attach to a sale** |
| Still waiting | Open after the till's 3 minutes, whatever the dates, each with **Check now** |
| Recorded, not confirmed | MoMo, card and bank payments typed in at the till or for a debt, to check against the provider's own app |
| Settlements | What the provider says it paid out, after **Fetch settlements** (the period and the next day). Whole business only |
| Settlement differences | A total that is not the sum of its payments; paid-out not equal to total less fees; a reference we do not have; a settled payment not counted as paid here; a different amount; a payment confirmed over 2 days ago in no settlement fetched. **Nothing is changed to make them match** |

- **Attach to a sale** (new permission `payments.payment.attach`: owner, general manager, branch manager for their branches): the sale's receipt number and a reason. Only a confirmed payment, only once, within the manager's branches. The sale itself is not changed; the link and the reason are audited. Until step 6.3 lets tills use these payments, every confirmed payment is "not used"; 6.3 will mark the payments its sales use.
- **Settlements** are copied from the provider (`/api/v1/payment-settlements/fetch`, at most 366 days). Fetched again, a settlement is updated only if the provider changed it, and that is audited. The fake provider pays out each day's payments the next morning and reports no fees. Paystack's adapter (6.2) will use its Settlements API, so no file upload is needed (S9).
- Refunding a payment that was not used waits for 6.4; the page says to refund by hand until then. (Done in 6.4: a manager can now refund it through the provider.)
- **Permissions:** 63 now. Matrix (146 routes), OpenAPI and doc 20 regenerated. Audit: 3 more actions (attached, settlements fetched, settlement changed). Export: settlements left out until format 1.4 (6.8).
- **Checked in the browser** on the demo (then reset): five fake payments (paid, paid, different amount, waiting, declined), a cash sale rung up at Till 1, one payment attached to it from the page, settlements fetched (one, with the different-amount payment listed as a difference), and Check now on the waiting one. The fee total showed "0.00" when no fee was reported; it is now blank.

Tests: `tests/test_payment_reconciliation.py` (18) covers each list, the CSV, attaching (reason, permission, branch, twice, unpaid), fetching (new, unchanged, changed and audited, the year limit, whole business only), each kind of difference, payments untouched by a fetch, branch-limited viewing, and fees only from the provider. Isolation, policy coverage and the matrix include the new routes. Backend: 699 passed on SQLite, 711 on PostgreSQL (11 skipped). One PostgreSQL run had `test_a_failed_database_update_puts_the_data_back` (the local server's pg_dump rollback) fail once; it passed alone, beside the payment tests and in a full rerun, so it is noted as intermittent, not fixed. Frontend: 375 tests pass and the build is clean.

### 6.6 Fee schedules and effective cost — done (6 Dec 2026)

A **Payment fees** page (menu: Payment fees; new permission `pricing.fees.manage`: owner and general manager) and a **What payments cost** list on the Payments page. New module `apps/pricing` (below sales, above payments in the import layers).

- **Fee schedules** are entered by the business, per provider ("recorded at the till" or a connected provider) and way of paying (cash, mobile money, card, bank transfer): rate %, fixed amount, least and most charged per payment, first and last day, **where it was checked and on what day** (both required). **We ship none.** A provider can only be given a way of paying it takes.
- **Fees never change once entered.** Only the last day and the note can; to change a rate, end the schedule and enter a new one, so past estimates stay explainable. Two schedules for the same way of paying never cover the same day. Entering and changing are audited (new area "Payment fees").
- **The arithmetic** (`apps/pricing/calc.py`) follows doc 05 §9 with Decimal: fee = clamp(rate·G + fixed, least, most), rounded half up to the minor unit as charged. The gross-up (the price that keeps an amount after fees) uses bisection on whole minor units over the expected net of a payment mix; for one schedule it agrees with the closed forms (uncapped, capped, minimum), and the tests check both against hand-worked examples.
- **What payments cost** (period and branch, CSV like the other lists): one row per way of paying with payments, amount, **fees the provider reported**, **fees estimated from your schedule** (payment by payment, with the schedule for that day), fees in all and their share of the amount, the schedule used (with where and when it was checked), and a note. With no schedule nothing is counted (cash has no fee unless the business enters one); a schedule checked over 6 months ago is flagged. Credit sales and debt payments are left out.
- **Try a payment mix** on the Payment fees page: a sale amount and shares by way of paying (adding up to 100 %) give the average fee and the price that would leave the amount after fees. Nothing is saved. Step 6.7 builds the pricing assistant on this.
- **Tax on fees** waits for S11, so there is no tax-on-fee setting yet; the screens say fees exclude it.
- **Permissions:** 64 now. Matrix (152 routes), OpenAPI and doc 20 regenerated. Export: fee schedules left out until format 1.4 (6.8).
- **Checked on the demo** through its API (then reset): two made-up example schedules, an overlapping one refused, the cost list (two fake payments of 46.00 and 12.50 at the 1 % example with a 1.00 minimum: 2.00 estimated, 3.42 %), cashier refused, general manager allowed. **Not checked in the browser:** signing in there needs the demo password, which I may not read; the screens are covered by the build and their logic tests.

Tests: `tests/test_payment_fees.py` (32) covers fees and gross-ups against hand-worked examples (caps, minimums, half-up rounding, a mix where a cap and a minimum both apply, impossible mixes), entering a schedule with its source, each validation, providers and their ways of paying, no overlaps and no changed fees, who may manage fees, the typed mix, and the cost list (reported fees first, then schedules marked estimated, nothing without a schedule, a cash schedule, an old schedule flagged). **Every rate in the tests is a made-up example, named as one.** Isolation and the matrix include the new routes. Backend: 733 passed on SQLite, 745 on PostgreSQL (11 skipped); ruff, import layers and OpenAPI validation clean. Frontend: 380 tests pass and the build is clean.

### 6.2 Paystack adapter, test mode — done (6 Dec 2026)

`apps/payments/providers/paystack.py`, written from Paystack's own documentation (read in the browser on 6 Dec 2026, since the site refuses automated fetches) and checked against Paystack's test mode with your test key.

- **Asking for a payment:** Create Charge with the amount in pesewas, GHS, our reference and the customer's MoMo number; networks map to Paystack's codes (MTN `mtn`, Telecel `vod`, AirtelTigo `atl`). Paystack's answer only starts the wait: even when the charge says "success", the payment is paid only once the **server check** (Verify) agrees, for the same amount and currency.
- **Email:** Paystack needs the customer's email. The till sends one only if the customer has one (new optional `customer_email`, never stored by us); without it the request is refused with `email_required`. Nothing is made up. Still to ask Paystack (S9 §7).
- **The server check** reads Verify: success is paid (with Paystack's own fee kept); failed and reversed are not; abandoned, ongoing and the rest stay open and keep being checked until the 24-hour window ends. A different amount or currency is a mismatch.
- **Declines and outages:** a decline keeps Paystack's reason. If Paystack cannot be reached or answers 5xx or 429, the payment stays "asked" and the server check finds out what happened. A step the till cannot do yet (an OTP) fails the payment with a clear message rather than leaving it waiting.
- **Webhooks:** the new `Paystack-Signature` (HMAC-SHA512 of `t.body` with the whsec_ signing secret, 5-minute window, any of several signatures during a secret rotation) when the owner enters a signing secret; otherwise the older `x-paystack-signature` with the secret key. A resent event is a duplicate. As before, a webhook only makes the server check happen sooner.
- **Settlements:** `GET /settlement` and each settlement's transactions, page by page, in pesewas (total processed, fees, amount paid out).
- **Keys:** only a key for the chosen mode is taken (`sk_test_` in test mode); live mode stays off. Keys never appear in responses, the audit log, stored payment data or logs (tested).
- **Found in test mode:** Paystack approves its test MTN number at once (fee reported: GHS 0.03 on GHS 1.50) and **declines any other number**, so a real test-mode failure is possible after all; S9 is corrected. Test mode lists no settlements.

**Against Paystack's test mode** (`ACPOS_PAYSTACK_LIVE=1 pytest -m paystack`, 5 tests, all pass): the key is accepted; a payment succeeds, confirmed by a webhook and the server check; a payment is declined and the server check agrees; a webhook for a declined payment changes nothing; settlements can be fetched. **Limit:** Paystack cannot send webhooks to this PC, so the webhook in that test is built and signed the way Paystack documents, and the server check then asks the real Paystack. A webhook delivered by Paystack itself needs a public address (production hosting, Phase 8, or a tunnel you approve).

Tests: `tests/test_paystack.py` (27, recorded answers, no network) covers keys and modes, the account check, email, amounts and network codes, success only after the server check, declines, outages, every Verify answer, OTP steps, both signature headers (wrong secret, too old, too new, malformed, missing, during rotation), duplicates, settlements over two pages, and keys absent everywhere. `tests/test_paystack_live.py` (5) is opt-in and is skipped in normal runs. Backend: 760 passed on SQLite, 772 on PostgreSQL (11 skipped, plus the 5 opt-in Paystack tests); ruff, import layers and OpenAPI validation clean.

**Left for 6.3 (done, below):** the owner's screen to connect a provider account and show the webhook address to paste into Paystack (today it is API only); the till screens, including the optional customer email.

### 6.3 At the till — done (6 Dec 2026)

- **Request payment** on the checkout screen, shown only when the till is online, the plan includes provider payments, the business has an active account and the cashier may use it at this till (a new `/me` section, `payment_gateway`, which the till keeps). The cashier confirms the amount (what is still owed), picks the customer's network, types their MoMo number and, for Paystack, the customer's email only if they have one.
- **Waiting:** the till asks the server every 3 seconds, and the server asks the provider. It shows the seconds left and a **Cancel** button. After **3 minutes** the till stops waiting and cancels; the server keeps checking, so a customer who pays late shows up as "paid, not used". With no internet the till says so and keeps the attempt; the result shows when it is back.
- **Paid:** a locked payment row for exactly what the provider confirmed, first in the list. The cashier adds cash or another way for the rest (split payments), and **Hold** is off while a confirmed payment is on the sale. **Not paid or timed out:** "Try again" or "Take payment another way". A sale is never blocked.
- **Receipt:** a verified payment prints "Confirmed by <provider>, reference …" and no star; the star stays for payments the cashier records by hand.
- **On sync** (sale event version 8, with the tender's `payment_attempt_id`): the tender is **verified** only if the payment belongs to this business, the provider confirmed it, for this amount and currency, it was asked as this way of paying, and no other sale used it. The payment is then marked used by the sale (audited: "A sale (receipt) used a payment of … the provider confirmed"). Otherwise the sale and the tender are kept as recorded and a manager sees **payment_unverified** with the reason. Sending the same sale again is a duplicate and changes nothing.
- **Payment account** (new page, owner only, `payments.account.manage`): connect an account (provider, mode, keys; live mode is offered only where the server allows it, which it does not), the keys are checked at once, then **Check the keys**, **Turn off / on** and **Replace the keys**. Keys are typed, never shown again. The page shows the full **webhook address** with a Copy button, and warns when the address is not public https (this PC, a shop network), since the provider cannot reach it then. New endpoint `GET /api/v1/payment-accounts/providers` lists what can be connected and which keys each needs.
- **Doc 17 §11:** a local server confirms payments by its own check only, needs the internet to take them, and should run `check_payments` every 15 minutes (the `schtasks` line is given; `install` does not add it yet).
- **Found and fixed while testing:** a payment asked as MoMo could be marked used by a card tender before the method check refused it; the check now runs before anything is marked.

**Checked on the demo** (fake provider, through the API: sign-in in the browser pane was not possible because the demo password cannot be read here): the providers list and key check; `/me` gives the till the gateway; a MoMo request was confirmed by the server check and a no-answer request cancelled; a sale of MoMo (confirmed) plus cash synced with a **verified** MoMo tender; the same payment on a second sale kept that sale, recorded the tender and raised the flag. The screens themselves were not tried in the browser.

Tests: `tests/test_till_payments.py` (18): the till's `/me` section (and none without an account, with the account off, or without the permission), a verified tender, a split with cash, declined and unanswered payments, a different amount, a smaller payment, one payment for two sales, an unknown id, another business's payment, a card tender with a MoMo payment, a resent sale, a payment still waiting when the sale arrived, the audit entry, the providers list and its permission. Frontend: 394 tests (new: the Request-payment logic, payment rows that cannot be changed, a split with a confirmed payment, the receipt line, the version-8 sale event, the payment-account page logic); lint and build clean. Backend: 779 passed on SQLite, 791 on PostgreSQL (16 skipped, including the 5 opt-in Paystack tests); ruff, import layers, permission matrix and OpenAPI validation clean.

**Added to 6.3 on your go-ahead (6 Dec 2026): pay by QR code.** The second way to pay from the 6.0 findings.
- **At the till:** Request payment now offers "Prompt on their MoMo phone" or "QR code: they scan it and pay by MoMo or card" (shown when the provider has a checkout page). The QR code needs no number or network; Paystack still needs the customer's email (never made up). The till shows the code, the seconds left and Cancel, as for a prompt.
- **Paystack:** Initialize Transaction (`POST /transaction/initialize`, channels mobile money and card) makes the checkout page; its `authorization_url` becomes the QR code. Read from Paystack's documentation on 6 Dec 2026. The **server check** (Verify) still decides, and its `channel` says how the customer paid.
- **How they paid counts:** the payment keeps `paid_method` (MoMo or card) from the server check. The locked row at the till uses it, and on sync a tender is verified only if it is that way of paying (a QR payment paid by MoMo cannot verify a card tender). Payments and the cost report show "QR code, Card"; card fee schedules can now be entered for Paystack and the fake provider.
- **Fake provider:** a QR page that does not exist (no money moves), approved after the usual delay, by card when the amount's last digit is 7, otherwise by MoMo.
- **New dependency:** `qrcode-generator` 2.0.4 (MIT, no dependencies of its own, pinned), chosen over `qrcode` because that one brings a command-line tool and PNG code the till does not need. The till draws the code as an SVG itself.
- **Timeout:** the QR code uses the same 3 minutes as the prompt. A customer who pays on the page after the till stops waiting shows as "paid, not used", like a late MoMo approval.

Tests: 4 more in `tests/test_paystack.py` (the page asked for in pesewas with our reference and channels, a card payment through it with Paystack's fee, the email rule, no page made), 4 more in `tests/test_till_payments.py` (the till told what a QR page takes, a card tender verified, a MoMo-paid QR payment refused for a card tender, a prompt still needing the number), 1 more opt-in test against Paystack's test mode (the page is made and an unpaid page stays waiting: **6 of 6 pass** against Paystack). Frontend: QR drawing and the QR request logic. **Checked on the demo** through the API: a QR payment paid by card verified a card tender, split with cash. The QR screen itself was not tried in the browser (sign-in not possible here), and no phone has scanned a code yet. Backend: 787 passed on SQLite, 799 on PostgreSQL (17 skipped, including the 6 opt-in Paystack tests); ruff, import layers, permission matrix and OpenAPI validation clean.

### 6.4 Refunds through the provider — done (6 Dec 2026)

- **At the till (void or return):** when the sale was paid by a payment the provider confirmed, the MoMo or card refund row offers **"Send it back through <provider>"**, only when the till is online and the business has an active account. It is off by default (D6-8: offered, not forced); left off, the refund is recorded and sent by hand as before. The refund receipt says "Sent back through <provider>" for that row and shows no star.
- **Sync:** void and return events version 3 name the payment (`payment_attempt_id`) on the refund. The void or return is **always recorded**. The server then checks the payment: it belongs to this business, the provider confirmed it, this sale used it, it was paid this way, and the amount is no more than what is left of it. If any check fails, nothing is sent and a manager sees **provider_refund_problem** ("Give the money back another way").
- **Approval:** the existing refund approval rules apply unchanged. When the void or return met them (within the rules, or approved by a supervisor), the refund is sent right after the reversal is saved. When it was recorded without an approval the rules needed, the refund **waits for a manager** (`payments.refund.manage`, general and branch managers) to approve it on the Payments page. Nobody approves their own refund.
- **Its own status:** waiting for a manager, approved and being sent, sent (provider processing), provider needs the customer's details, refunded, refused by the provider, closed without refund. A refused refund stays on the list as refused and is **never counted as refunded**; a manager closes it with a note saying how the customer got the money back. Closing never marks it refunded. Everything is audited.
- **Paid, not used:** a manager can refund such a payment through the provider (all or part) with a reason; the manager asking is the approver. A payment on a sale is refunded from its void or return instead.
- **Partial refunds** are allowed, never more than what is left of the payment; refused and closed refunds use up nothing.
- **Payments page:** a new list, **Refunds through the provider** (unfinished ones whatever the dates), with Approve, Close and Check now; **Paid, not used** gets "Refund through the provider" and a refunded column.
- **Paystack:** `POST /refund` with our reference (`acr_…`) and the amount in pesewas; a resend gets 409 and the refund is looked up by its reference, so it is never sent twice. Refund webhooks (`refund.pending|processing|needs-attention|failed|processed`) and a server check (`GET /refund?reference=`) move the status. Read from Paystack's documentation on 6 Dec 2026. When the provider cannot be reached the refund stays approved and `check_payments` sends it later.
- **Limits:** when Paystack needs the customer's bank details ("needs attention"), the refund is finished in Paystack's dashboard; the app does not collect those details. The amount refunded through the provider is not yet taken off the confirmed-payments totals in reports.

**Checked on the demo** (fake provider, through the API): a void of a sale paid by a confirmed MoMo payment plus cash sent the MoMo part back through the provider and it became refunded; a refused refund showed as refused and was closed with a note, never refunded; a paid-not-used payment was refunded by the owner and a second refund was refused (nothing left). The screens themselves were not tried in the browser (sign-in not possible here).

Tests: `tests/test_provider_refunds.py` (14): a void within the rules, a refund waiting for a manager (a cashier cannot approve), a return approved by a supervisor sent at once (partial), a refused refund shown and closed, four refunds that cannot go through the provider (flagged, nothing sent), a resent reversal refunding once, an unreachable provider sent later by `check_payments`, a paid-not-used refund, a payment on a sale refused there, no self-approval, and the Payments page lists. `tests/test_paystack.py`: the refund request in pesewas with our reference, a resend (409), Paystack's three answers, Paystack down, and the signed refund webhook (a duplicate changes nothing). One more opt-in test against Paystack's test mode: a real test refund was accepted (**7 of 7 pass**; it stayed "pending" in test mode). Frontend: 403 tests (new: the v3 void with a refund through the provider, a MoMo refund sent by hand as before, the Payments page refund helpers); lint and build clean. Backend: 817 passed on SQLite, 827 on PostgreSQL (the 7 opt-in Paystack tests skipped there and run on their own); ruff, import layers, migrations, permission matrix and OpenAPI validation clean. **Found and fixed while testing:** asking to refund or close another business's payment or refund with a bad body answered 400 instead of 404; it now looks the record up first.

### 6.7 Pricing assistant — done (6 Dec 2026)

- **Pricing assistant** page (menu: Pricing assistant). New permissions: `pricing.recommendation.run` (owner, general manager, inventory manager) and `pricing.price_change.approve` (owner and general manager, D6-9). The page says plainly that this is planning, not a surcharge: one price for every way of paying.
- **Run:** all products on sale or chosen categories (the API also takes products and exclusions); a strategy; a minimum margin after fees, a largest increase, and rounding up to the next 0.01, 0.05, **0.10 (default, D6-10)**, 0.50 or 1.00. The **payment mix** starts from how customers paid over the last 30 days (new `GET /api/v1/reports/payment-mix`, the whole business, with the fee schedule that applies today) and the shares can be changed. Running needs sight of cost prices. Each run is numbered and its suggestions never change.
- **The arithmetic** (`apps/pricing/calc.py`, Decimal, the fee model of 6.6):
  - *Keep the profit amount:* what the shop makes on an item now (price − cost) stays the same after the expected fees: the smallest P with net(P) − cost ≥ price − cost.
  - *Keep the margin %:* each item's margin now, or a target typed, is kept after fees: the smallest P with net(P) − cost ≥ margin × P. (Doc 05 §9 writes this as T = cost / (1 − margin); with the item's own margin that would only gross up the old price, so the margin is applied to the new price instead.)
  - *Change by a %:* the old price × (1 + %), no fee arithmetic.
  - Then the minimum margin raises it, rounding goes **up** (never below cost), and the largest increase holds it back (to a whole step, never below the old price, with a note when that leaves it under the minimum margin). Products without a cost or a price, or that would sell below cost after fees, are **listed and left out** with the reason.
- **Preview:** old price, cost, suggested price, margin after fees before and after, and why. All suggested changes are ticked; untick any to leave them out.
- **Ask to apply:** the ticked changes and a reason go to the approvals engine as **one request** (new action `pricing.price_change`, waiting up to 7 days). This rule **cannot be turned off**, and nobody who ran or asked for it may approve it: not on this page, not on the Approvals page. The approver must hold the right for the whole business.
- **Approve and apply** (or **Decline** with a note) on the page; a run approved on the Approvals page gets an **Apply** button. On approval each change becomes a new price version; the audit entry names the run, who ran it, the approval and the reason ("Suggested by the pricing assistant, run N"). **A price changed by hand since the run is left as it is**, with a note on the line. Tills get the new prices at their next sync. **Take back the request** returns the run to choosing.
- **Found and fixed while testing:** a payment mix with one way of paying at 100 % was refused, here and in 6.6's "Try a payment mix" (the share was checked like a fee rate, which must be under 100 %).
- **Not done:** stale shelf labels (doc 05 §9) wait for labels in Phase 7. Runs and their lines were left out of exports until format 1.4 (done in 6.8).

**Checked on the demo** through its API (then reset): with a made-up example card fee of 2 % and a typed 50/50 card and cash mix, keep-the-profit suggested 13 new prices (Bread 12.00 → 12.20: 12.00 ÷ 0.99 = 12.13, up to the next 0.10) and left out the one product with no cost; an all-cash mix suggested no change. The cashier could not see runs; the owner who ran it could not approve it; the general manager's approval applied the 3 prices asked for, and a till's next pull had them. The demo had no sales in the last 30 days, so the real-sales mix was empty there (the tests cover it). The screen itself was not tried in the browser (sign-in not possible here).

Tests: `tests/test_pricing_assistant.py` (20): eight hand-worked suggestions (each strategy, a target margin, a minimum margin, a largest increase, other rounding), products left out and why, margins after fees, a run previewed and nothing applied before approval, approval applying the prices and tills pulling them with the audit entry, no self-approval (on the page or on the Approvals page), only owners and general managers approving, a price changed by hand kept, only the ticked changes applied, declined and taken-back runs changing nothing, the rule that cannot be turned off, checks on what a run is given, the payment mix from real sales, and a mix of one way of paying. **Every rate in the tests is a made-up example, named as one.** Isolation and the permission matrix (doc 20) include the new routes. Frontend: 409 tests (new: the pricing assistant's logic and the 100 % share); lint and build clean. Backend: 842 passed on SQLite, 852 on PostgreSQL (opt-in Paystack tests skipped); ruff, import layers, migrations, permission matrix and OpenAPI validation clean.

### 6.8 Hardening and exit review — done (6 Dec 2026)

| Area | What was done |
|---|---|
| Data export **1.4** | The package now carries provider accounts, payment attempts, webhook events, settlements and their lines, provider refunds, fee schedules, and pricing runs with their lines; tenders and till refunds keep which provider payment they used. Left out on purpose and named in the package's `not_included`: the provider keys (encrypted on this server only), and each webhook's raw body and signature. An imported account arrives **turned off** with the message "Moved from another system: enter the keys again, then turn it on." New checked totals: provider payments by status, confirmed total and how many were used on sales; provider refunds by status and the total refunded; tenders by verification; settlements; fee schedules; pricing runs by status. Each kind of record now says which format it arrived in, so an older package (1.3 and before) imports with those kinds empty |
| Keys after a move | Checked: with no keys, the account still lists, a key check fails cleanly ("The owner must enter them again"), payments already recorded still open, and **Replace the keys** then **Turn on** brings it back and the check passes |
| Escalation | 9 new cases in `test_escalation.py`: someone who may edit roles cannot give any of the 8 payment and pricing permissions they lack, to a new role or to their own; and price approval held for one branch approves nothing (new prices reach every branch). Self-approval of a price run and of a refund were already covered (6.4, 6.7) |
| Isolation and permission coverage | Checked rather than added: the cross-business tests walk every route from the URL list, and their test business already holds a provider account, a payment, a fee schedule, a provider refund and a pricing run, so every Phase 6 detail route is called as the other business (a detail route without a test record fails the test). The webhook route is public by design: only a valid signature for that account's own secret reaches anything (`test_payments`). Every endpoint declares its permission (`test_policy_coverage`); the matrix now covers 167 routes, 9 events and 67 permissions (doc 20) |
| Demo script | Doc 12 sections **8n** (payment account), **8o** (payment confirmed by the provider, QR code, cancel and late payment), **8p** (Payments page, settlements and refunds), **8q** (payment fees), **8r** (pricing assistant) and **8s** (moving the data); the title is now Phases 2–6 and the known limits are updated. Every fee in it is a made-up example, said to be one |

**Rehearsed on freshly reset demo data, through its API** (the screens were not tried in the browser: sign-in there is not possible here, because the demo password cannot be read in this session): the owner connected the fake provider with made-up keys (the answer showed only the last 4 characters) and the key check passed; a cashier could not connect one. A QR payment paid by card was verified on its sale. Declined, different-amount and no-answer payments were not counted; a payment cancelled at the till and paid seconds later was listed as paid, not used. A void sent its MoMo part back through the provider and it became refunded; a refused refund showed as refused and was closed with a note; the paid-not-used payment was refunded once and a second refund was refused. Settlements were fetched (one, no differences). A card fee schedule (made-up 2 %) was entered, an overlapping one refused, and the cost report marked its fees as estimates. A pricing run suggested 13 prices; the owner who ran it could not approve it, the general manager's approval applied the 3 asked for, and a till's next pull had them. The data download was format 1.4 with all the new kinds and no keys or webhook bodies. The demo was then reset again (manager PIN restored), so it starts clean.

**Tests:** 3 new in `test_data_export.py` (Phase 6 records round trip without secrets; an account moved without keys takes them again; a 1.3 package imports), 9 new in `test_escalation.py`. Backend: 863 passed on SQLite and 873 on PostgreSQL (opt-in Paystack tests skipped). Frontend: 409 tests; lint clean. Ruff, import layers, migrations, permission matrix and OpenAPI validation clean.

#### Exit criteria review (§7)

| # | Criterion | Met? | Evidence |
|---|---|---|---|
| 1 | A payment counts as confirmed only after the server's own check | Yes | `test_payments.py`: a full payment confirmed by the server check; a webhook saying paid while the server check does not, the check wins; a different amount never counted. `test_till_payments.py`: a tender is verified only by a confirmed payment for that amount and way of paying |
| 2 | Duplicate webhooks and repeated checks change nothing | Yes | `test_payments.py`: a repeated webhook stored as a duplicate, a forged one stored and ignored, asking twice with the same id asks once, the till's frequent checks reach the provider at most every few seconds. `test_till_payments.py`: the same sale sent again stays verified; one payment cannot pay two sales. `test_provider_refunds.py`: a reversal sent again refunds once |
| 3 | Confirmed and recorded payments are told apart everywhere, the export included | Yes | Each tender keeps its verification (verified, recorded, not required); the Payments page lists them apart (`test_payment_reconciliation.py`); the receipt line (6.3); the export carries them and totals tenders by verification (`test_data_export.py`) |
| 4 | A provider failure never blocks or loses a sale; a payment taken but not used is listed | Yes | `test_till_payments.py`: a payment not confirmed keeps the sale and flags it, an unknown payment keeps the sale, a payment confirmed after the sale still flagged, not lost. `test_payments.py`: a cancelled request that is paid later still shows. `test_payment_reconciliation.py`: paid, not used and still waiting. `test_provider_refunds.py`: a provider that cannot be reached gets the refund later. Rehearsed |
| 5 | Money goes to the business's own account | Yes, by design | Each business connects its own provider account with its own keys (ADR-052); payments are asked through that account only, and we never hold the money. `test_payments.py`: only the owner connects an account, one per provider and mode; a webhook cannot reach another business's payment; `test_till_payments.py`: another business's payment cannot be used |
| 6 | Fee values come only from entered schedules; figures match hand-worked examples | Yes | `test_payment_fees.py`: fees and gross-up against hand-worked examples, schedules entered with where and when they were checked, no fee counted without one, reported fees first and estimates marked. `test_pricing_assistant.py`: eight hand-worked suggestions. Every rate in the tests is a made-up example, named as one |
| 7 | Price recommendations applied only after approval by someone else; no surcharge | Yes | `test_pricing_assistant.py`: nothing applied before approval, no self-approval on either page, the rule cannot be turned off; `test_escalation.py`: approval held for one branch approves nothing. One price for every way of paying: nothing anywhere adds a charge by way of paying |
| 8 | Provider secrets are encrypted and never in logs, exports or the audit log | Yes | `test_payments.py`: keys never shown again, replaced keys audited without them, a changed server key makes them unreadable, not wrong, and they never reach the logs. `test_data_export.py`: no key, encrypted value, webhook body or signature anywhere in the package. Rehearsed on the demo's download |
| 9 | Isolation, the permission matrix and escalation tests cover every new endpoint; demo script updated and rehearsed on reset data | Yes, through the API | `test_tenant_isolation.py` and `test_policy_coverage.py` walk every route; `test_permission_matrix.py`; `test_escalation.py` (Phase 6 cases above). Doc 12 §8n–8s rehearsed on reset data through the API with the fake provider; the screens wait for a run-through in the browser by you |

**Phase 6 is complete.** Not claimed: any regulatory compliance. Still open outside the code: the S9 §7 questions to Paystack (live mode stays off until they are answered), the screens of §8n–8s tried by a person in the browser, and from earlier phases the clean-PC install and two-till rehearsal (doc 18) and the Phase 3 usability sessions and phone checks.

**Waiting for you:**
1. Send the S9 §7 questions to Paystack (and to Hubtel if you want it kept open).
2. ~~Paystack test account and key~~: done (6 Dec 2026). Optionally make a new test key in the Paystack dashboard, since the first one passed through a file git does not ignore (never committed).
