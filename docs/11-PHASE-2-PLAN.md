# 11 — Phase 2 Plan: Offline Data and Sync, with a Minimal Sale

**Date:** 1 December 2026
**Status:** Complete 1 December 2026 (all 9 exit criteria met; review in §12). Approved with the §10 defaults; progress per step in §11.
**Builds on:** doc 06 (offline sync design), doc 05 (data model), M1 (doc 09), demo hosting (doc 10)

## 1. Goal

Prove the offline foundation with a real sale, not a dummy record.

> A cashier turns the network off, rings up cash sales, reloads the app, and still sees them. When the network returns, every sale reaches the server **exactly once**, stock is deducted through the ledger, and anything the server could not accept is shown for review, never lost.

This takes a thin slice of Phase 3 (products and cash checkout) forward as the vehicle for the Phase 2 sync work. Everything runs on **SQLite with the demo setup**, by product-owner direction.

## 2. Scope

**In**

| Area | Delivered |
|---|---|
| Products | Products with one default variant (the variant structure exists so sizes and colours can be added later without migration), SKU, optional barcode, unit, selling price, cost price (hidden from cashiers), active flag. Managed online by owner and managers |
| Prices | Immutable price versions; a new price creates a new version. Sale lines keep the price version they used |
| Stock | Append-only stock ledger (opening stock, sale, manual adjustment) and a per-branch stock level kept in step in the same transaction |
| Checkout | Works offline: product search/grid from the local copy, cart, quantities, cash tendered, change, complete, on-screen receipt |
| Sales history | This device's sales with sync status, plus the server's sales list for managers |
| Offline layer | Local IndexedDB store (Dexie) behind the repository contract (doc 06 §2); outbox written atomically with the sale; sync worker with retry and back-off; sync status indicator; "Needs attention" list |
| Server sync | Push (batch of events, per-event acknowledgement, idempotent), pull and bootstrap (catalogue, prices, stock for the device's branch), conflict records with a simple list and "mark resolved" |
| App works offline after reload | Service worker caching the app shell, plus an install manifest (PWA) |
| Demo | Seeded products with opening stock; a demo walkthrough script |

**Out (later phases)**

Manual MoMo, card and bank tender recording; split tender; discounts; returns, refunds and voids; tax; customers and debts; printed receipts; shifts and cash-up; offline catalogue editing; Capacitor/Electron packaging; payment gateways.

## 3. Design decisions for this phase (proposed ADRs)

| ID | Decision | Reason |
|---|---|---|
| ADR-047 | Phase 2 includes the minimal products, stock and cash-sale slice | A real sale is the meaningful test of sync, and it makes the demo useful |
| ADR-048 | Hand-written service worker. A small post-build script lists the exported files to pre-cache; no Workbox or Serwist dependency | Works with the static export and Turbopack without a bundler plugin. Settles the ADR-033 open point |
| ADR-049 | Change sequence for pull cursors uses a counter row updated in the same transaction (portable to SQLite). On PostgreSQL it becomes a sequence with the safe-watermark rule from doc 06 §5.2 | SQLite has no sequences; it serialises writes, so the watermark gap cannot occur there |
| ADR-044 (amend) | No Celery/Redis in Phase 2. Stock levels and conflicts are updated synchronously in the sync transaction | Keeps the no-Docker demo to one process; background jobs return when there is real asynchronous work |
| — | Decimal maths on the client with `big.js` (small; supports half-up rounding). Amounts travel as decimal strings | ADR-031: never JavaScript floating-point numbers for money |
| — | Session tokens move from localStorage to the Dexie `meta` store | Doc 08 §3 |

## 4. Backend design

### 4.1 New modules (layering per doc 05 §2)

```text
onboarding                      (top)
sync  ──► sales ──► inventory ──► catalogue
            │                         │
access_control, accounts, organisations, subscriptions, audit, platform_core
```

| Module | Models |
|---|---|
| `catalogue` | `Product`, `Variant` (one default per product for now), `PriceVersion` (variant, amount, currency, effective_from, created_by), `Barcode` |
| `inventory` | `StockMovement` (append-only, DB triggers as for audit: variant, branch, qty_delta, reason, source_type/source_id, unit_cost), `StockLevel` (variant + branch, on_hand; projection) |
| `sales` | `Sale` (id from device, register, device, membership, receipt_no, device_seq, totals, currency, status, `device_created_at`, `server_received_at`, `customer_id` reserved nullable, `fiscal_no`/`fiscal_status` reserved), `SaleLine` (snapshot of name, qty, unit price, price version, line total), `SaleTender` (method = cash, amount, change) |
| `sync` | `SyncBatch`, `InboxEvent` (unique per tenant + idempotency key, stored result), `ConflictRecord`, `ChangeCounter`, `DeviceSyncState` (last device_seq, last pull cursor, last sync time) |

Every synced model carries `server_version` from the change counter, so pull can return "everything changed since cursor N".

### 4.2 Sync API

| Endpoint | Purpose |
|---|---|
| `POST /api/v1/sync/push` | Batch of up to 200 events. Each event is applied in its own savepoint and gets its own result: `accepted`, `accepted_with_conflict`, `duplicate`, `rejected:<code>` or `deferred` |
| `GET /api/v1/sync/pull?cursor=N` | Changes since N for this device's scope: products, variants, current prices, stock levels for its branch. Cost price only if the member may see it |
| `GET /api/v1/sync/bootstrap` | Full snapshot plus cursor, for a new or recovering device |
| `GET /api/v1/sync/status` | Server view of the device: last device_seq received, gaps, open conflicts |
| `GET /api/v1/conflicts`, `POST /api/v1/conflicts/{id}/close` (`resolved` or `dismissed`, with a note) | List and close conflicts |
| `GET /api/v1/sales`, `GET /api/v1/sales/{id}` | Sales history (scoped by branch) |
| REST for products, prices and stock adjustments | Online management |

**First event type:** `sale.completed` v1, defined as JSON Schema in `contracts/sync/sale.completed.v1.schema.json` and validated on both sides.

**Rules applied to each pushed sale**

| Situation | Result |
|---|---|
| Malformed event, or register/variant not in this tenant | `rejected` with a code; the device marks it "needs attention"; the server keeps the InboxEvent |
| Same idempotency key seen before | `duplicate` with the original result; nothing applied twice |
| Valid sale | Saved; stock ledger entries written; totals **recomputed by the server**; audit event written |
| Stock goes below zero | Accepted, plus a `negative_stock` conflict |
| Price used is not the price current when the sale was made, or client totals differ from the server's | Accepted, plus a `price_mismatch` conflict |
| Member or device lost the right to sell after the sale happened | Accepted, plus a `permission_changed` conflict (a completed cash sale is never refused, doc 06 §7) |
| Gap in the device's sequence numbers | Accepted, and the gap is recorded and shown in sync status |
| Business frozen for migration | 423 for the whole batch; the device keeps the events and retries |
| Device app too old | 426; the device keeps the events and shows "update the app" |

**Receipt numbers:** `{branch code}-{register code}-{device sequence}`, unique per device, assigned offline. A server-issued fiscal number field is reserved for GRA E-VAT (spike S11).

### 4.3 Permissions added (and role templates updated)

`catalogue.product.view/create/edit`, `catalogue.cost.view`, `inventory.stock.view/adjust`, `sales.sale.create`, `sales.sale.view`, `sync.conflict.view/resolve`.

The cashier role gets product view, sale create and its own register's sales; no cost or stock adjustment.

## 5. Frontend design

| Piece | Location |
|---|---|
| Repository contract and Dexie adapter | `src/offline/repo/` |
| Stores | `meta` (device, session, cursor, permissions), `products`, `variants`, `prices`, `stock`, `sales`, `sale_lines`, `outbox`, `conflicts` |
| Outbox and state machine (`pending → sending → acked`, `failed`, `requires_review`) | `src/offline/outbox/` |
| Sync worker | `src/offline/sync/` |
| Sale calculation (pure JavaScript, `big.js`) | `src/domain/sale.js`, checked against `contracts/test-vectors/sale-totals.json` (also run by pytest) |
| Service worker and manifest | `public/sw.js`, `public/manifest.webmanifest`, `scripts/build-sw-manifest.mjs` (run after `next build`) |
| Screens | Checkout, Receipt, Sales history, Products and stock (manager), Needs attention, plus a sync indicator in the header |

**Sync worker triggers:** app start, tab becoming visible, network coming back, 2 seconds after a sale, and every 30 seconds while anything is pending. Two tabs never sync at once (Web Locks). Back-off is exponential with jitter, from 2 seconds up to 5 minutes. Events are acknowledged only by an explicit server response.

## 6. Work increments

Each increment ends with its tests passing and is shown to you before the next.

| # | Increment | Done when |
|---|---|---|
| 2.1 | Catalogue and inventory backend: models, append-only stock ledger, REST, permissions, role templates | API tests pass; isolation and permission-coverage suites include the new endpoints automatically |
| 2.2 | Sync backend: change counter, push with `sale.completed`, conflict rules, pull/bootstrap/status, sales and conflict APIs | Idempotency, replay, lost-response, partial-failure and conflict tests pass |
| 2.3 | Frontend local store: Dexie repository, session moved to `meta`, catalogue download via bootstrap/pull, sale calculation with shared test vectors | Repository contract tests run on fake IndexedDB; vectors pass in both languages |
| 2.4 | Outbox, sync worker, sync indicator, "Needs attention" | Worker tests with fake timers and a fake server: retry, back-off, no double send, rejected → needs attention |
| 2.5 | Screens: checkout, receipt, sales history, products and stock | Manual walkthrough in the browser (online and offline) |
| 2.6 | Service worker and install manifest | App reloads with the network off and still checks out |
| 2.7 | Hardening: spikes S2 (browser storage) and S4 (10,000-event replay on SQLite), demo seed with products, docs | Spike notes written; demo walkthrough works from `python demo.py reset` |

## 7. Exit criteria (Phase 2 done)

1. With the network off, a cash sale completes, appears in history, and survives a page reload (the app itself loads offline).
2. When the network returns, the sale reaches the server once. Replaying the same batch 5 times still gives one sale. A response lost after the server saved it gives `duplicate`, not a second sale.
3. A failed or rejected sync never deletes a local sale; rejected sales appear under "Needs attention" with a reason.
4. A sale deducts stock through the ledger. Two devices selling the last unit while offline: both sales accepted, one `negative_stock` conflict listed for the manager.
5. Upgrading the local database version with unsent sales present keeps them.
6. Client and server compute identical totals for every test vector; the server's figure is the one stored.
7. A cashier's device never receives cost prices.
8. Tenant-isolation and permission-coverage suites pass with the new endpoints, without editing those tests except to add fixture objects.
9. `python demo.py reset --yes` then `serve` gives a demo where all of the above can be shown.

## 8. Testing

- **Backend (pytest):** sync idempotency and replay, partial batch failure, schema rejection, cross-tenant references, write-frozen 423, conflict rules, device sequence gaps, pull scope (no cost for cashiers), stock level always equals the ledger sum (property test), append-only stock ledger.
- **Frontend (Vitest):** repository contract on `fake-indexeddb`, outbox atomicity (a failed write leaves neither the sale nor the event), worker state machine with fake timers, calculation vectors, local schema upgrade.
- **Manual end to end** in the in-app browser against the demo server, with the network switched off and on. Automated Playwright end-to-end tests stay planned for Phase 3.
- **Marked as pending, not silently skipped:** PostgreSQL-only concurrency tests (pull watermark under concurrent writers, `select_for_update` on stock). They are written as tests marked "requires PostgreSQL".

## 9. Risks and limits

| Risk | Mitigation |
|---|---|
| **Offline only works over HTTPS or on localhost.** Browsers allow service workers only in secure contexts, so a LAN demo over `http://<PC IP>:8000` will not load offline | Demo offline on the same PC (localhost), or host the demo behind HTTPS (doc 10 §3) |
| iOS Safari may evict IndexedDB data | Ask for persistent storage, warn when sales stay unsent, test on Android Chrome and desktop first (S2). iOS is "supported with caveats" until tested |
| SQLite allows one writer at a time; concurrency results do not carry over to PostgreSQL | Keep the PostgreSQL-only tests ready and run them when PostgreSQL is added |
| Client and server totals drift | Shared test vectors; the server recomputes and flags differences |
| Scope creep into Phase 3 | Out-of-scope list in §2; anything new goes back to you first |

## 10. Decisions needed from you

These are the defaults I'll use unless you say otherwise:

| # | Question | Default |
|---|---|---|
| D1 | Plan limits | Keep the placeholders and add `limits.products` (free plan: 100, placeholder) |
| D2 | Customers and debts in the first release? | Not in Phase 2. The sale keeps an empty customer field so adding them later needs no data change. Decide before Phase 3 |
| D3 | Currency, timezone, rounding | GHS, Africa/Accra, half-up to 2 decimal places, no cash rounding |
| D4 | Selling more than recorded stock | Allowed, with a warning on screen and a conflict for the manager (offline selling cannot be blocked reliably) |
| D5 | Tax | None in Phase 2. Prices are treated as final, tax-inclusive prices; tax comes with Phase 3 |

## 11. Progress

### Step 2.1 — Catalogue and inventory backend (done, 1 Dec 2026)

- **Modules:** `catalogue` (Product, Variant, PriceVersion, Barcode) and `inventory` (StockMovement, StockLevel). Layering is enforced by import-linter: `inventory` above `catalogue` above `access_control`.
- **Endpoints:** `/products` (list/search, create, patch, `/{id}/prices`, `/{id}/price`), `/stock-levels`, `/stock-movements`, `/stock-adjustments`. A product's first count at a branch is recorded as opening stock.
- **Base pieces:** change counter and `VersionedModel` (ADR-049), reusable `AppendOnlyModel`, money/quantity validation (`platform_core/money.py`), and `limits.products` in plans.
- **Permissions:** 6 new permissions added to the role templates. Existing businesses' role copies receive newly added template permissions once, after each migration (audited as `role.template_updated`). Permissions an owner removed are not re-added.
- **Tests:** 26 new tests (93 backend total, all passing). The isolation and permission-coverage suites picked up the 9 new endpoints automatically.

**Found and fixed during 2.1**

| Finding | Fix |
|---|---|
| On SQLite, adding a column rebuilt the stock-ledger table and silently dropped its append-only triggers | `reapply_append_only_operation()` plus a test that checks every append-only table has its triggers (ADR-049) |
| Stock movements recorded in the same instant had no reliable order, so running balances were ambiguous | `StockMovement.seq` from the change counter; lists ordered by it |
| Audit records showed prices with mixed precision ("35.0000" vs "37.50") | `format_money()` at currency precision |
| Existing businesses would never receive new role-template permissions | Template sync after migrations |

### Step 2.2 — Server sync (done, 1 Dec 2026)

- **Modules:** `sales` (Sale, SaleLine, SaleTender, calculation in `sales/calc.py`) and `sync` (InboxEvent, SyncBatch, DeviceSyncState, ConflictRecord). Layering: `sync` above `sales` above `inventory`.
- **Endpoints:** `/sync/push`, `/sync/pull`, `/sync/bootstrap`, `/sync/status`, `/sales` (read), `/conflicts` (list, `close`).
- **Contracts:** `contracts/sync/sale.completed.v1.schema.json` (validated on the server with `jsonschema`), `contracts/test-vectors/sale-totals.json` (9 cases, passing in pytest; Vitest in step 2.3).
- **Push guarantees, tested:** a batch replayed 5 times records one sale; a lost response followed by a retry gives `duplicate`; one bad event never undoes the others; rejected events are remembered with their reason; a reused device sequence number is refused, and gaps are reported in `/sync/status`; a frozen business gets 423 and an outdated app 426, with nothing stored.
- **Conflict rules, tested:** `negative_stock` (two tills selling the last unit both succeed), `price_mismatch`, `totals_mismatch` (server figure stored), `payment_short`, `permission_changed` (sale kept), `register_mismatch`, `clock_skew`. Closing a conflict needs `sync.conflict.resolve` within the branch and is audited.
- **Pull, tested:** only changes since the cursor; paging with `has_more`; removed barcodes arrive as inactive; till devices get only their branch's stock and no cost prices without permission; a cursor ahead of the server returns `resync_required`.
- **Permissions:** `sales.sale.create/view` and `sync.conflict.view/resolve`, added to the templates. Existing businesses received them through the template sync (checked on the real demo database: 8 roles updated and audited).
- **Tests:** 36 new (129 backend total, all passing).

**Found and fixed during 2.2**

| Finding | Fix |
|---|---|
| Pull read the counter head after querying rows, so a change committed in between could be skipped for good | Head read first; rows limited to it (ADR-049 note) |
| After a database reset, a device cursor ahead of the server would never receive anything | `resync_required` (409), so the device bootstraps again |
| A till clock running slightly behind raised false price alarms on new products and fresh price changes | Prices in force within the ±5-minute clock allowance are accepted |
| Refusing a sale because the cashier's permission was removed after an offline sale would leave it stuck forever | Recorded and flagged `permission_changed` (doc 06 §7) |

### Step 2.3 — Browser local store (done, 1 Dec 2026)

- **Libraries:** Dexie 4.4 (IndexedDB), big.js 7.0 (exact decimals), fake-indexeddb 6.2 (tests). None has install scripts.
- **Local databases** (`frontend/src/offline/db.js`): `acpos-device` (installation id, session) and one `acpos-t-<tenant>` per business (meta, products, variants, barcodes, stock levels). Versions are listed in `TENANT_DB_VERSIONS`; existing versions are never edited.
- **Repository contract** (`src/offline/repo/`): the Dexie adapter passes the shared contract suite (`repository.contract.js`), including rollback of a failed transaction. A Capacitor SQLite adapter must pass the same suite.
- **Session moved to IndexedDB:** reads come from an in-memory copy loaded once at start-up (`AppBootstrap`); writes are awaited, so a rotated refresh token is saved before use. A Phase 1 localStorage session is moved over automatically and removed.
- **Catalogue download** (`src/offline/sync/catalogue-download.js`): bootstrap on first run, then incremental pulls page by page; each page is saved together with its cursor; `resync_required` wipes the catalogue and starts again; a network failure keeps the old cursor.
- **Till lookups** (`src/offline/catalogue.js`): sellable items with branch stock, search by name / exact SKU / active barcode, and barcode scan lookup. Fully offline.
- **Shared calculation** (`src/domain/sale.js`, `money.js`): identical results to the server for all 9 golden vectors.
- **Backend:** `/auth/me` now returns the device's `branch_id`.
- **Visible change:** the business screen shows "Products on this device: N · updated HH:MM".
- **Tests:** 32 new frontend tests (39 total); backend still 129, all passing.
- **Checked in the browser against the demo server:** the first visit bootstraps; a reload pulls from the saved cursor; IndexedDB holds the products, prices, barcodes, stock and cursor; localStorage is empty; the session survives a reload.

### Step 2.4 — Outbox, sync engine, status (done, 1 Dec 2026)

- **Local database version 2** adds `sales` and `outbox` stores (version 1 untouched).
- **Recording a sale** (`src/offline/sales/record-sale.js`): one local transaction writes the sale, its `sale.completed` event, the next device sequence number and the local stock deduction. The event is checked against the shared JSON Schema (Ajv, bundled copy kept identical by `npm run contracts:sync` and a drift test). A failed check writes nothing.
- **Receipt numbers:** `{branch}-{register}-{last 4 of device id}-{sequence}`, e.g. `ACC-R1-ABCD-000012`. The device part keeps two devices on one register from producing the same number.
- **Sync engine** (`src/offline/sync/engine.js`): sends oldest first in batches of up to 200, acknowledges only on an explicit server result, and retries network/5xx/408/429 failures with exponential back-off and jitter (2 s up to 5 min). It waits on 423/426, keeps a whole batch for review if the request itself is refused, puts rejected sales under "Needs attention" (never deleted), and resends sales interrupted mid-send after a restart. Concurrent sync calls share one run, and other tabs wait on a Web Lock. It pulls the catalogue after pushing, and compacts acknowledged entries after 30 days (sales stay in history).
- **Scheduler:** syncs at start, on `online`, when the tab becomes visible, 2 s after a sale (debounced), every 30 s while anything is waiting, and every 5 min otherwise. Background Sync is not relied on.
- **UI:** a signed-in shell with navigation and a sync status line (online/offline, "N sales waiting (oldest X ago)", needs-attention link, products updated time, Sync now, and a warning after 24 h unsent). A **Needs attention** page lists rejected sales with plain reasons and lets you download their details. The till context (register, branch, codes, currency) is cached so the app can start offline.
- **Backend:** `/auth/me` adds `register_code` and `branch_code` for receipt numbers.
- **Tests:** 35 new frontend tests (74 total), including an upgrade test proving unsent sales survive a future schema version (exit criterion 5). Backend 133, all passing.
- **Live check against the demo server** (temporary test, deleted afterwards): a sale recorded locally was synced and acknowledged; the server holds it with the right total and receipt number; a replay came back as `duplicate` with still one sale on the server; stock pulled back dropped by exactly the quantity sold.

**Found and fixed during 2.4**

| Finding | Fix |
|---|---|
| **SQLite "database is locked" (500 errors)** when a page made 4 requests at once: concurrent read-then-write transactions cannot upgrade their locks, and the busy timeout does not apply to that case | All SQLite settings use IMMEDIATE transactions (writers queue and wait) and WAL. Re-tested: 40 parallel writing requests, all succeeded with no errors. A settings test guards it |
| Dexie read the global IndexedDB before the test fake was installed | fake-indexeddb is installed in Vitest's setup |
| The status line computed "N min ago" from the clock during render (React purity rule) | The engine stamps `checkedAt` on each status |

### Step 2.5 — Screens (done, 1 Dec 2026)

- **Checkout** (`/checkout/`): works from the local catalogue, so offline too.
  - Search by name/SKU, or scan: a barcode followed by Enter adds the product.
  - Product grid with branch stock, and a cart with −/+/typed quantities.
  - A warning (not a block) when selling more than recorded stock (D4).
  - Cash received with "Exact" and suggested notes; change, or the amount still to pay.
  - An on-screen receipt that follows its sync state, with Print.
  - A device that is not a till yet shows a register chooser (register and branch names). It uses the new `POST /api/v1/devices/current/register`, which requires `sales.sale.create` at that register and is audited.
- **Sales** (`/sales/`):
  - "This device" works offline, shows each sale's sync state, and tapping a sale reopens its receipt.
  - "All sales" comes from the server and is shown to people with `sales.sale.view`.
- **Products** (`/products/`, online only):
  - add a product (with optional opening stock at a named branch);
  - edit name, price, SKU, barcodes, cost (with permission) and whether it is for sale;
  - count stock per branch.
  - Each change triggers a sync so the device's copy updates.
- **Navigation:** shows only the screens the member's permissions allow. Sign-out lives in the navigation and first tries to send waiting sales. Sign-in lands on the till; members who do not sell go to the business screen.
- **Tests:** 7 new cart tests (81 frontend total) and 3 backend tests for the register endpoint (136 total), all passing.

**Walkthrough on the demo server (in-app browser):**
1. Chose "Till 1" for this browser.
2. Rang up Milo × 2 (tapped) and Peak Milk (scanned by barcode + Enter), then paid 100 against 82.50. The receipt showed change 17.50 and switched to "Sent to the server" within seconds.
3. **Stopped the server**, then sold Sugar 1 kg: the receipt read "Saved on this device…" and the header showed "1 sale waiting to send".
4. Restarted the server (the tab reloaded): the waiting sale was sent automatically; history shows both as "Sent"; the server's list holds each sale once.
5. Added "Bread (sliced)" on Products, then counted 24 at Accra; the till showed "24 in stock" after the automatic sync.
6. Checked the phone layout (375 px). No server errors were logged.

**Found and fixed during 2.5**

| Finding | Fix |
|---|---|
| "Stock at" on Products defaulted to the first branch alphabetically (Kumasi) because it was chosen before the till's details loaded, so opening stock went to the wrong branch | The branch is derived (choice, else the till's branch, else the first) and named on the form ("Opening stock at Accra branch") |
| The register chooser showed two identical-looking "R1" registers from different branches | The branch name is shown with each register |
| With the server down, the header still said "Online" (the browser was online) | It shows "Can't reach the server" when sends fail with a network error |
| Two display spots used JavaScript numbers for money/quantities | Exact helpers (`amountDue`, `formatQuantity`) with tests |

**Known limitation — resolved 1 Dec 2026 by ADR-050 (see below):** sales still waiting at sign-out are sent at the *next* sign-in on that device, and the server records them under that person, because the seller is taken from the sign-in token. Sign-out now tries to send everything first and warns if anything is left. A proper fix records the seller in each `sale.completed` event, which the server verifies against the device's sign-ins. That is a contract change (event schema v2) proposed for after Phase 2.

### Step 2.6 — Works offline after reload; installable (done, 1 Dec 2026)

- **Service worker** (`frontend/public/sw.js`, ADR-048, hand-written). It precaches the whole static app; after `next build`, `scripts/build-sw.mjs` injects the file list with content hashes. `npm run build` now runs both steps.
  - App files are served cache-first, ignoring query strings.
  - Pages are listed by directory URL (`/checkout/`), because the server redirects `/x/index.html` to `/x/` and browsers refuse cached redirects for page loads.
  - Segment-prefetch names map to the exported files.
  - **`/api`, `/healthz` and `/readyz` are never intercepted or cached.**
  - Unknown pages offline get the app's "Page not found" (now with a link back to the till).
- **Updates:** a new version installs in the background and waits. The app shows "A new version of the app is ready. Finish the current sale, then reload." Reloading switches over and deletes the old cache, so code is never swapped under an open sale.
- **Registration** (`ServiceWorkerManager`): production builds only, in secure contexts only (HTTPS or localhost), with `updateViaCache: "none"`. It also asks the browser to persist local data (`navigator.storage.persist()`).
- **Install manifest** (`src/app/manifest.webmanifest`): name, `start_url` `/checkout/`, standalone display, and three icons. The "AC" icons are placeholders until a real logo exists.
- **Demo server:** `sw.js` and the manifest are served `Cache-Control: no-cache`; `.webmanifest` gets `application/manifest+json`.
- **Tests:** 8 new (89 frontend total), covering the precache list, versioning, injection, and the worker's routing loaded in a sandbox. Backend 136, all passing.

**Walkthrough on the demo server:**
1. The worker installed and controlled the page; 89 files were cached, none from `/api`.
2. **Stopped the server and reloaded:** the till opened with products and stock, and the header said "Can't reach the server". Navigating to Sales and back worked.
3. Sold a loaf of bread offline, then **reloaded again while offline**: the sale was still there as "Not sent yet" (**exit criterion 1 met**).
4. Restarted the server: the sale was sent automatically, and Bread stock went 24 → 23.
5. Rebuilt (new version): the open app showed the update banner while the old version kept serving; "Reload to update" switched over, leaving only the new cache. No server errors.

**Notes**
- `navigator.storage.persisted()` returned false in this browser. Chrome usually grants persistence only to installed or frequently used sites, so data stays at normal eviction risk until then. The 24-hour "unsent sales" warning covers the practical risk; spike S2 (2.7) records the behaviour per browser.
- As planned (§9), offline reload works only on `localhost` or over HTTPS. A plain-HTTP LAN address cannot run the worker.

### Step 2.7 — Hardening, spikes, demo (done, 1 Dec 2026)

- **Demo data:** 12 products of a Ghanaian provisions shop with barcodes, costs and opening stock at both branches. It includes a low-stock item (Coca-Cola, 2 at Accra), a weighed item (rice per kg) and an untracked service (phone charging).
- **Spike S4** (`docs/spikes/S4-sync-load.md`): 10,000 sales pushed and replayed. All correct, about 29 sales/s on SQLite, about 42 queries per sale; optimisations listed for later.
- **Spike S2** (`docs/spikes/S2-browser-storage.md`): atomicity confirmed in a real browser; quota ample; persistent storage not granted to an uninstalled site. Phone browsers are still to be tested on real devices.
- **PostgreSQL-only tests** (`tests/test_postgres_concurrency.py`): three concurrency tests, marked `postgres` and skipped on SQLite.
- **Test markers:** the default run excludes `slow` and `postgres` (`pytest -m slow`, `pytest -m postgres` run them).
- **Manager flags on screen:** the Needs attention page now lists the server's open flags (e.g. negative stock) in plain words, with "Mark resolved" / "Dismiss" for people allowed to. Found while rehearsing: criterion 4 says the conflict is "listed for the manager", and before this it existed only in the API.
- **Demo script:** `docs/12-DEMO-SCRIPT.md`, rehearsed on freshly reset data (cashier sale → over-stock warning → manager flag → stock count → resolved). No server errors.

## 12. Phase 2 exit criteria — review (1 December 2026)

| # | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | Offline cash sale completes, appears in history, survives a reload; the app loads offline | **Met** | Step 2.6 walkthrough: server stopped, page reloaded, sale made, reloaded again, sale still "Not sent yet" |
| 2 | Sale reaches the server once; replay ×5 → one sale; lost response → `duplicate` | **Met** | `test_sync_push.py` (replay ×5, lost response); engine tests; live check (step 2.4); S4 replay of 10,000 |
| 3 | Failed or rejected sync never deletes a local sale; rejected sales under "Needs attention" with a reason | **Met** | Engine tests (network failure, rejection, whole-batch refusal); Needs attention page |
| 4 | Sale deducts stock via the ledger; two devices selling the last unit → both accepted, one `negative_stock` conflict listed for the manager | **Met** | `test_two_tills_selling_the_last_unit…`; manager flags on screen, rehearsed in the demo |
| 5 | Local database upgrade with unsent sales keeps them | **Met** | `db-upgrade.test.js` (pending outbox survives a version bump) |
| 6 | Client and server compute identical totals for every vector; the server's figure is stored | **Met** | 9 shared vectors pass in pytest and Vitest; `totals_mismatch` test stores the server total |
| 7 | A cashier's device never receives cost prices | **Met** | `test_cashier_devices_get_no_cost_…`; product API and stock movements hide cost |
| 8 | Isolation and permission-coverage suites pass with the new endpoints, without editing those tests except to add fixture objects | **Met** | Only fixture objects were added (product, stock, sale, conflict) |
| 9 | `python demo.py reset --yes` then `serve` gives a demo showing all of the above | **Met** | Demo script rehearsed on reset data |

**Totals at the end of Phase 2:** backend 137 tests (plus 2 slow and 3 PostgreSQL-only), frontend 89 tests; lint, layering, migrations and OpenAPI checks clean; no TypeScript.

**Open items carried forward**
1. ~~Seller attribution across sign-outs~~: **fixed** (ADR-050, below).
2. **PostgreSQL:** introduce it, run the `postgres` tests, implement the safe-watermark rule (ADR-049), RLS (S5), and separate DB roles (ADR-041).
3. **Phone browsers:** finish spike S2 on Android Chrome and iOS Safari; Capacitor SQLite (S3) if iOS needs it.
4. **Push throughput:** batch-level caches (S4) before large shops.
5. **Capacitor/Electron packaging** of the static bundle (S1 remainder).
6. **Product-owner decisions:** real plan limits; customers and debts (D2); tax (D5) before Phase 3.

### After Phase 2 — Seller attribution fix (ADR-050, 1 Dec 2026)

- `sale.completed` **v2** names the seller (the member signed in when the sale was made). The app always sends v2; v1 is still accepted for events already queued.
- The server credits the named seller only if they had signed in on that same device before the sale. Otherwise the sale is kept, credited to the sender, and flagged `seller_unverified` for a manager (plain explanation on the Needs attention page).
- The sign-out message is now truthful: unsent sales "are sent at the next sign-in, still credited to you".
- Tests: 6 backend (`test_sale_attribution.py`) and 2 frontend; backend 143, frontend 91, all passing.
- **Browser check:** the cashier (Yaw) sold with the server down and signed out; the manager (Kofi) signed in on the same till; the sale was sent under Kofi's sign-in and credited to Yaw, with no flag and no server errors.
