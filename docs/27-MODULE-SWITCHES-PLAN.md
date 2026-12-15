# 27 — Module Switches Plan: Turn Features On and Off per Business

**Date:** 14 December 2026
**Status:** Accepted by the product owner on 14 December 2026, with the defaults in §8. Progress: M.0 to M.6 built (§6): the plan is complete.
**Builds on:** PRD §3 (principle 8, "configurable, not forked"), §4 ("industry-specific functionality must be modular") and §7.1 (MUST support enabled modules), Architecture Spec §2 (`industry_modules`), ADR-040 (entitlements), ADR-057 (licences), doc 06 §7 (offline work), roadmap Phase 10 (doc 03).

## 1. Goal

A business chooses **what kind of business it is** at setup and gets a sensible set of features. The owner can turn a feature **on or off later**, without reinstalling and without losing data.

> A provision shop signs up and picks "Shop or mini-mart". Expenses and suppliers are on. Credit sales are off. Six months later the owner starts selling on credit, opens Settings, and turns **Credit sales** on. At the next start, each till offers "Credit" as a way to pay. A year later the owner turns it off again. No new credit can be given, but the money already owed is still listed and can still be collected.

This plan builds the switches. It builds **no new industry feature**: no tables or kitchen screens, no batch or expiry tracking, no price lists.

## 2. Words used

| Word | Meaning | Who decides |
|---|---|---|
| **Entitlement** | What the plan (or licence) allows | Alfa Calix |
| **Module switch** | Whether the business uses an allowed feature | The owner |
| **Permission** | Whether one person may do something | The owner, through roles |

A feature works for a person only when all three say yes.

## 3. What exists today

| Area | Today | Where |
|---|---|---|
| Plan features | `features.labels`, `features.payments_gateway`, `features.cloud_sync`; per-business `overrides` | `backend/apps/subscriptions/services.py:13-69`, `models.py:39` |
| One owner switch | Till shifts. `use_shifts` null = plan default, true/false = owner's choice | `backend/apps/organisations/models.py:47`, `services.py:123-129` |
| Permissions | Every API view declares a permission; one class enforces them | `backend/apps/platform_core/policy.py:91-145` |
| What the till knows | `/me` sends the person's permissions and `shifts_on`; the till caches both for offline use | `backend/apps/accounts/api/views.py:261,279`, `frontend/src/features/sync/sync-provider.jsx:50` |
| Screens | The sidebar and checkout already show things by permission | `frontend/src/features/shell/signed-in-shell.jsx:281-283`, `checkout/checkout.jsx:142-143` |
| Business type | Not recorded. Every signup gets the same setup | `backend/apps/onboarding/services.py:101-148` |
| Stock tracking and unit per product | The server accepts both; the product screens offer neither | `backend/apps/catalogue/services.py:165-193`, `frontend/src/features/products/` |

## 4. Scope

### 4.1 Always on (core)

Selling, sales history, returns and voids, products, stock and stocktakes, reports, staff and roles, approvals, audit log, branches and tills, settings, offline sync, data export.

### 4.2 Switchable in this plan

| Module key | Name shown | Permissions it covers | Plan needed | Cannot be turned off while |
|---|---|---|---|---|
| `shifts` | Till shifts | none; keeps today's behaviour, including the plan default (§5.6) | any | no new rule |
| `customers` | Customers | `customers.*` | any | any customer's balance is not nil (they owe, or you hold their money), or credit sales are on |
| `credit` | Credit sales (needs `customers`) | `sales.credit.give` | any | nothing. Payments can still be taken |
| `expenses` | Expenses | `expenses.*` | any | nothing |
| `purchasing` | Suppliers and purchasing | `purchasing.*` | any | a purchase order is placed or partly received, or a supplier's balance is not nil |
| `transfers` | Stock transfers | `inventory.transfer.*` | any | stock is in transit |
| `labels` | Price labels | `labels.*` | `features.labels` | nothing |
| `customer_display` | Customer screen | none (a screen, not a permission) | **off** until turned on (doc 29) | nothing |
| `pricing` | Pricing assistant | `pricing.recommendation.run`, `pricing.price_change.approve` | any | a price change is waiting for approval |

Provider payments (Paystack or Hubtel) get no switch: connecting a payment account already turns them on. The same goes for **payment fees** (`pricing.fees.manage`): the payment reports use the fee schedules (`backend/apps/reporting/payment_reports.py`), so they stay on whatever the pricing assistant is set to.

### 4.3 Also in scope

- Business type at setup.
- A "Features" card in Settings.
- **Stock tracking** and **unit** on the product screen (§5.7).

### 4.4 Out

Every industry module; hiding individual fields or buttons; switches per branch or per till; charging per module; changing plan limits.

## 5. Design (ADR-062: module switches)

### 5.1 One list of modules, in code

A registry, `organisations/modules.py`, lists each module: key, name, one-line description, permission codes, entitlement key (or none), **default** (on, or taken from a plan value), what it depends on. Higher apps register their "cannot turn off while…" check with it, the same way `me` sections register today (`platform_core/me.py`), so `organisations` imports no higher app.

The owner's choices are one JSON field, `Organisation.modules`, for example `{"credit": false, "labels": true}`. A missing key means **the module's default**. The default is "on" for every module except shifts, which keeps taking it from the plan (`defaults.shifts_on`, off on both Mobile plans). So every business that exists today sees what it saw before, with no data migration.

A module is **in force** when the plan allows it, the owner has not turned it off, and what it depends on is in force.

### 5.2 Where "off" is enforced

Permission codes of modules that are off are removed in **two places only**:

1. The API permission class (`HasPolicy`), so the server refuses with `module_off` and a plain message.
2. The permission list in `/me`, so the sidebar, screens and offline tills hide the feature.

Also check the `me` sections that call permission checks themselves (the provider-payment section is one, `payments/services.py:823`).

With the pricing assistant off, its payment-mix figures (`backend/apps/reporting/api/views.py:274`) are refused too. They are the assistant's input, not a record of past activity; the payment reports are unaffected.

Found while building M.1:

- A module the **plan** does not include is left as before: its own plan check answers and says which plan has it. Only a module that is **off by choice** is removed.
- `/me` also sends `modules_off`, for screens a permission alone cannot hide. The one so far is the Transfers tab, because listing transfers is a general stock permission.
- The price-runs list had its own shortcut for approvers, now closed when the assistant is off.
- A price change already waiting can still be approved from the Approvals screen. M.2 therefore blocks turning the assistant off while one waits.
- A switched-off screen is gone from the sidebar, but typing its address still opens an empty page, as it does today for someone without the permission.

Deliberately **not** changed:

- **The permission evaluator itself.** Offline sync uses it to check events (`sales/services.py:331,466`, `sync/services.py:436-589`) and raises a high-severity "permission changed" flag when it fails. A credit sale made offline before the switch was turned off must not look like misuse.
- **Roles.** A switch never edits a role. The role screen marks the permissions "off for this business". Turning the module on restores exactly who could do what.
- **Role-editing and two-step rules** that read a person's permissions (`access_control/services.py:200`, `accounts/two_step.py:130`).

### 5.3 Offline tills

- A till learns of a change at its next start, as with shifts today.
- Until then it may still use the feature. Those records are **accepted and counted normally** (doc 06 §7: offline work is never refused), with no flag.
- **Accepted limit:** for anything that arrives by sync (credit sales, expenses, new customers), "off" is enforced by the till only. A till that is never restarted, or runs an older app, keeps the feature with no time limit. A low-level note on such records, so a manager can see them, can be added later if wanted.
- Turning a module off never deletes anything. Its records still count in reports and exports, and return to view when it is turned on.

### 5.4 Business type

`Organisation.business_type`, chosen in `_create_business`, so cloud signup, local-server setup and demo data all go through one place. Optional; blank behaves as today (everything on).

| Type | Starts with these **off** |
|---|---|
| Shop or mini-mart | credit, transfers, pricing assistant |
| Supermarket | credit |
| Wholesale | nothing |
| Pharmacy or chemical shop | credit, pricing assistant |
| Food takeaway | transfers, labels, pricing assistant |
| Salon or services | purchasing, transfers, labels, pricing assistant |
| Other | nothing |

A type only sets the starting switches, and never sets shifts. Changing it later never flips a switch by itself: the screen shows what the type suggests and the owner confirms.

The setup screen must not suggest the system does more than it does. It does not have pharmacy batch and expiry tracking or restaurant table service.

### 5.5 Screen

**Settings → Features.** One row per module: name, one line on what it does, and a switch. A module the plan does not include says which plan has it. A blocked switch says why ("3 customers still owe money"). Every change is written to the audit log with who and when. Changing switches needs `organisations.organisation.edit`.

### 5.6 Till shifts

Shifts already work as a switch with a plan default. The `use_shifts` column **stays as it is** (export, plan changes and tills read it). The registry reads it for the `shifts` module (null = the plan's default, never the `modules` field), and the shifts card in Settings moves into the Features card. No behaviour changes.

### 5.7 Stock tracking and unit

On the add and edit product forms: **"Count stock for this item"** (on by default) and **Unit** (each, kg, litre, pack). Without this, a takeaway or salon cannot sell a plate of food or a haircut without it being flagged as selling stock it doesn't have. Turning counting off for a product that has stock keeps its history; the screen says so before saving.

Found while building M.5: goods are only received for counted products, so counting cannot be turned off while a purchase order (draft, ordered or partly received) still expects the product (`product_on_order`). Transfers in transit need no block: receiving one does not ask. Known limit, not changed: a refund follows the product's setting on the day of the refund, so refunding a sale made while the item was not counted, after counting is back on, adds stock that was never taken away. Count the item after turning counting on.

### 5.8 What else the change touches

- `/me` organisation section and the till context.
- Organisation API, `contracts/openapi.yaml`, audit sentences (`audit/sentences.py`).
- Data export format **1.6 → 1.7** (`migration/entities.py`): `modules` and `business_type`. Older files import with both blank.
- Move and plan-change reports (`migration/arrival.py`, `change_plan.py`): a plan that no longer includes a module hides it and keeps the data. (M.6: `change_plan` now names them. `arrival.py` needed no change: it already reports price labels, the only module a plan can lack, when they are in use.)

### 5.9 How an industry module plugs in later

A new registry entry, its own permission prefix, an entitlement key if plans differ, and a place in the business-type table. The app behind it is still real work: restaurant ordering, for example, is a different way of selling, not a switch.

## 6. Steps

| Step | What | Done when |
|---|---|---|
| M.0 ✅ | Registry, the two fields, "in force" rules; both fields in data export 1.7 (moved here from M.6: every field must be exported or deliberately left out) | Done 14 Dec 2026: `organisations/modules.py`, migration `0008_modules`. Nothing is enforced or shown yet |
| M.1 ✅ | Enforcement in `HasPolicy` and `/me` | Done 14 Dec 2026: `tests/test_module_enforcement.py` walks every module permission, and offline records sync unflagged with their modules off |
| M.2 ✅ | Turn-off checks, and `modules.set_switches`, the one way to change a switch (all of a change or none of it, audited). The API and screen that call it are M.3 | Done 14 Dec 2026: `tests/test_module_rules.py` |
| M.3 ✅ | Features card in Settings, role-screen marking. Today the role screen greys out an off module's permissions unless the role already has them (nothing is lost on save); mark them and let the owner tick them. The card must not call a plan default (shifts) the owner's choice. The new endpoint asks for `organisations.organisation.edit` and calls `set_switches`; `modules` never becomes a writable field of the organisation serializer, which would skip the turn-off checks. The older `use_shifts` update stays a second way to set shifts. Check how the audit log words a change to `modules` | Done 14 Dec 2026: turned on and off in the running app as owner; the cashier's screens followed. `GET`/`PATCH /api/v1/organisation/features` |
| M.4 ✅ | Business type at signup and local setup | Done 14 Dec 2026: `tests/test_business_types.py`. Sign-up, `setup_local --business-type` and `setup_dedicated` take it; Settings suggests the switches when it is changed. The demo business has none |
| M.5 ✅ | Stock tracking and unit on the product screens | Done 14 Dec 2026: `tests/test_stock_tracking.py`; sold in the running app with no flag |
| M.6 ✅ | Move checks, openapi, demo script | Done 14 Dec 2026: the switches arrive with a full package and with a later delta, a 1.6 file imports with none, and `change_plan` names the features a plan hides or brings back |

## 7. Tests that matter most

1. A sale, expense or payment recorded offline **before and after** a switch is turned off syncs once, is counted, and raises no flag.
2. An existing business, upgraded, sees exactly the screens it saw before.
3. A switch never changes a role; off then on gives each person the same permissions.
4. One business's switches never affect another's.
5. A switch cannot turn on what the plan or licence does not include.
6. The owner, who holds every permission, is also refused when a module is off.

Where they are (`backend/tests/`), in the same order: `test_module_enforcement.py::test_what_a_till_recorded_offline_is_kept_and_not_flagged`, `::test_a_business_that_chose_nothing_loses_no_permission`, `::test_turning_it_on_again_gives_back_what_each_person_had`, `::test_one_business_turning_a_module_off_leaves_another_alone`, `test_module_rules.py::test_only_what_the_plan_includes_can_be_turned_on` and `test_module_enforcement.py::test_a_module_that_is_off_is_refused_and_absent`.

## 8. Choices (defaults accepted 14 December 2026)

| # | Question | Accepted |
|---|---|---|
| D-M1 | Is the list in §4.2 right? Anything to add, or keep always on? | As listed |
| D-M2 | Is the business-type list and what each turns off (§5.4) right? | As listed |
| D-M3 | Should switches follow the plan, beyond labels? For example, purchasing only on Business plans | No: only labels, as today |
| D-M4 | Who may change switches? | Anyone with `organisations.organisation.edit` |
| D-M5 | Should an off module's past figures stay in reports? | Yes |
| D-M6 | When is this built: before launch (Phase 11), or with the industry modules (Phase 10)? | Before launch. PRD §7.1 marks it MUST |

Recorded as ADR-062 in doc 04 and as a step before Phase 11 in doc 03.
