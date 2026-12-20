# 06 — Offline, Synchronisation and Migration Design
## Alfa Calix Universal POS Platform

**Version:** 0.1 (Phase 0 draft)
**Date:** 30 November 2026
**Status:** Proposed — awaiting approval
**Depends on:** PRD §8–9, Architecture Spec §8–9, doc 05

---

## 1. Goals and non-goals

Goals: an offline cash sale is never lost; it syncs exactly once; stock and money are never silently overwritten; conflicts are visible and actionable; local schemas can be upgraded; every deployment model can be migrated to another with reconciliation evidence.

Non-goals (initial release): peer-to-peer sync between tills; multi-master replication between cloud and local PostgreSQL; offline electronic payment confirmation.

## 2. Local storage by delivery channel

| Channel | Store | Adapter | Status |
|---|---|---|---|
| Browser / installed PWA | IndexedDB | `offline/repo/dexie/` | Phase 2 |
| Electron desktop | IndexedDB inside Electron's Chromium (same Dexie adapter) | `offline/repo/dexie/` | Phase 2/7 (ADR-034) |
| Capacitor Android/iOS | Native SQLite via plugin chosen in spike S3; Dexie used until then | `offline/repo/sqlite/` | After S3 |
| Local multi-till server | PostgreSQL (server-side Django, same codebase) | n/a (server) | Phase 4 |
| Cloud | PostgreSQL | n/a | Phase 1 |

**Repository contract** (`frontend/src/offline/repo/index.js`, JSDoc-typed):

```js
/** @typedef {{ id: string, server_version?: number }} Record */
export class LocalRepository {
  async transaction(storeNames, fn) {}          // atomic unit; fn receives a tx-scoped repo
  async get(store, id) {}
  async put(store, record) {}
  async query(store, { index, range, limit }) {}
  async appendOutbox(event) {}                   // only callable inside transaction()
  async nextOutboxBatch(limit) {}
  async markOutbox(ids, state, detail) {}
  async applyServerChanges(changes, cursor) {}   // pull; atomic with cursor update
  async getMeta(key) {} async setMeta(key, value) {}
}
```

Domain code (checkout, catalogue cache) depends only on this contract. Each adapter has the same contract test suite (Vitest + `fake-indexeddb`; SQLite adapter tested on device).

**Local stores (Phase 2–3):** `meta` (device id, tenant, schema version, cursor, cached entitlements and permissions), `catalogue_*` (read cache from pull), `sales`, `sale_lines`, `tenders`, `stock_movements_local`, `outbox`, `conflicts`, `receipt_counter`.

## 3. Event model

Every offline write is a **domain command recorded as an immutable event**, not a row diff.

```json
{
  "event_id": "0193…(uuidv7)",
  "idempotency_key": "0193…(same as event_id unless retried as a new intent)",
  "type": "sale.completed",
  "schema": 1,
  "tenant_id": "…", "device_id": "…", "membership_id": "…",
  "device_seq": 4182,
  "device_created_at": "2026-11-30T10:14:03.120Z",
  "base_versions": { "price_versions": ["…"] },
  "payload": { "sale": { "id": "…", "receipt_no": "ACC1-R2-004182", "lines": [ … ], "tenders": [ … ] } },
  "approvals": [ { "type": "offline_override", "signature": "…" } ]
}
```

- `device_seq` is a gap-free per-device counter written in the same local transaction; the server detects gaps (missing events) and reports them. It lists at most 1,000 missing numbers per device; past that, a late number that isn't listed is refused as reused only if an event with that number was really received (changed 13 Dec 2026, step 9.7).
- Initial event types (Phase 2–3): `sale.completed`, `sale.returned`, `sale.voided`, `stock.adjusted`, `expense.recorded`, `customer.created`, `customer.updated`, `customer.payment_recorded`, `shift.opened`, `shift.closed`, `cash.moved`.
- Catalogue and price edits are **online-only** in the MVP (admin screens call REST directly); devices receive them through pull.

## 4. Client outbox and sync worker

**Atomic write.** `repo.transaction(['sales','sale_lines','tenders','stock_movements_local','outbox','receipt_counter'], …)` writes the sale, its local stock effect, the next receipt number and the outbox event together. If any part fails, nothing is written. Dexie transactions are atomic within one IndexedDB database; all stores live in one database (validated in spike S2).

**States:** `pending → sending → acked` | `→ failed (retryable)` | `→ requires_review (rejected or conflict)`. Only an explicit server acknowledgement moves an event to `acked`. Acked events are retained locally for a configurable window (default 30 days) for receipts and reprints, then compacted.

**Worker triggers:** app start, foreground/`visibilitychange`, `online` event, after each local commit (debounced 2 s), and a timer (30 s when pending > 0). Background Sync API used only as a bonus where present. A single-flight lock (Web Locks API, fallback to a meta-store lease) prevents two tabs syncing at once.

**Retry:** exponential backoff with full jitter, base 2 s, cap 5 min; reset on success. HTTP 4xx other than 408/429 are not retried — the event goes to `requires_review` with the server's error code.

**Batch size:** up to 200 events or 512 KB; events are sent in `device_seq` order.

**UI:** a persistent sync indicator (online/offline, pending count, oldest pending age, last successful sync) and a "Needs attention" list for `requires_review` items. Warnings when pending age exceeds a threshold (e.g. 24 h) because device loss would lose those sales.

## 5. Server push and pull

### 5.1 Push — `POST /api/v1/sync/push`

```text
1. Authenticate device token → device, membership, tenant. Device must be active; tenant not write_frozen
   (frozen → 423 Locked, client keeps events and retries later).
2. Check client schema_version ≥ server minimum (else 426, client prompts upgrade; events kept).
3. Record SyncBatch (id from client, idempotent).
4. For each event in device_seq order, in its own DB transaction (savepoint):
   a. JSON-Schema validate payload (contracts/sync).
   b. INSERT InboxEvent ON CONFLICT (tenant_id, idempotency_key) DO NOTHING
      → if existing: return the stored result (status "duplicate", same ack). Never re-apply.
   c. Authorise: was the membership permitted this action at device_created_at, within
      register/branch scope? (Permissions are versioned; revocation after the event time
      does not invalidate an already-performed cash sale — it is flagged instead.)
   d. Call the owning domain service (e.g. sales.services.record_offline_sale) which
      recomputes totals/tax from the snapshot, writes ledgers, stock movements, audit.
   e. Policy outcomes: accepted | accepted_with_conflict (ConflictRecord created) | rejected(code).
   f. Store result on InboxEvent.
5. Return per-event results: { event_id, status, server_version?, conflict_id?, error_code? }.
```

A failure in one event does not roll back others; ordering dependencies (e.g. a return referencing an unsynced sale) are handled by returning `deferred` for the dependant, which the client retries after the next batch.

### 5.2 Change sequence and pull — `GET /api/v1/sync/pull?cursor=<n>&limit=`

- Every insert/update to a pull-visible table sets `server_version = nextval('change_seq')`.
- **Visibility gap problem:** concurrent transactions may commit out of sequence order, so a reader could see 105 before 104 commits and skip 104. Mitigation: pull only returns rows with `server_version` below a **safe watermark** — the smallest `change_seq` value held by any in-flight writer, tracked by recording `(xid, seq)` in a small `sync_pending_change` table and clearing it on commit, or by using `pg_snapshot_xmin(pg_current_snapshot())` against a stored xid. The exact mechanism is decided in spike S4 with a concurrency test.
- Pull returns changes for entities the device is scoped to. A **till** (a device with a register) is shared, so what it receives depends on the till and never on who is signed in: its own branch's stock, every customer, and **no cost prices**. Any other device receives what the signed-in person may see.
- One cursor covers everything, so rows left out of a pull are skipped for good. Each pull therefore names its **scope**; a device sends back the scope it holds, and if it differs (the device became a till, moved branch, or someone with other permissions signed in) the server answers `resync_required`. The device downloads again and replaces its catalogue only once the new one has arrived. Unsent records are never touched.
- Deletions/archives are returned as tombstones.
- `bootstrap` returns a full snapshot plus the cursor at snapshot time for new devices or recovery.

## 6. Time handling

- Ordering uses `device_seq` (per device) and `server_version` (global). Device time is never used to decide conflicts.
- Stored: `device_created_at`, `server_received_at`. Reports use device time for "when the sale happened" but flag events where device time differs from receipt time by more than policy allows (e.g. future-dated, or older than the device's last ack). The device also records the server time offset observed at last sync, used to show clock warnings.

## 7. Conflict policies by domain

| Domain | Policy | ConflictRecord raised when |
|---|---|---|
| Sales, returns, tenders | Immutable facts. A structurally valid completed cash sale is **always accepted.** Corrections are reversal events. | Price used ≠ current price version by more than tolerance; discount over cashier limit without approval; sale from a revoked device/membership; register scope mismatch |
| Stock | Ledger movements are always appended; never overwritten. Server recomputes StockLevel projection. | Resulting stock on hand < 0 (`negative_stock`) — manager resolves via stocktake/adjustment. With batches (doc 30): `expired_batch_sold`, `batch_short`, `batch_unknown`; the sale is always kept |
| Electronic payments | Offline: only `pending` attempts can exist; never marked paid offline (PRD §9.3) | n/a — sale stays with an unpaid/pending tender until verified online |
| Catalogue text (name, category) | Online-only edits with `If-Match` server version → 412 on stale | Offline-edited fields (later phases) with stale base version → manager chooses |
| Prices | Online-only, via approvals; devices receive PriceVersions | Sale referencing expired price version (see Sales) |
| Customer records | Field-level merge for non-financial fields where base version matches; otherwise conflict | Concurrent edits of the same field |
| Customer/supplier balances | Derived from ledger entries; never edited directly | n/a |
| Cash / shifts | Ledger; shift closes are facts | Shift closed twice or overlapping shifts on a register |
| Last-item concurrency across disconnected devices | Both sales accepted; negative stock conflict raised. Multi-till sites avoid this by using a local server (ADR-018/037). | `negative_stock` |

ConflictRecord: `id, tenant_id, branch_id, type, severity, source_event_ids[], details JSONB, status (open/resolved/dismissed), resolution_action, resolved_by, resolved_at`. Resolutions are performed by normal services (e.g. a stock adjustment), which audit themselves; the conflict links to the resulting record.

**Offline approvals (ADR-038).** When a manager logs in on a device while online, the server issues a short-lived (e.g. 7-day) approval delegation: an Ed25519 key pair generated on the device, the public key registered to the manager's membership with the permitted action list and limits. Offline, a manager override (PIN + signature over the event hash and action) is attached to the event. The server verifies the signature, the delegation validity and the policy's `allow_offline_override`, then records an `ApprovalDecision(channel=offline_signed)`. Invalid or expired signatures turn the sale into `accepted_with_conflict`, never a rejection. Details finalised in spike S6.

## 8. Local schema upgrades, storage health and recovery

- Dexie `version(n).upgrade()` migrations; each migration is tested from every previous released version with fixture databases.
- Before upgrading the local schema, the app tries to flush the outbox; if offline it upgrades anyway — the outbox store format is versioned separately and only changed with backward-readable migrations.
- Server publishes `min_client_schema` and `min_app_version`; below them, sync returns 426 and the app prompts for update while keeping local data.
- `navigator.storage.persist()` requested after sign-up; `navigator.storage.estimate()` checked on start; warnings at 80% quota.
- **Unsynced-data export:** owner can export pending events to an encrypted file (password-derived key, WebCrypto AES-GCM) and import it on another device registered to the same tenant; imported events keep their original ids and device ids, so idempotency still holds.
- Device wipe (logout/revocation) refuses to clear local data while events are pending unless the owner confirms after an export.

## 9. Deployment authority matrix (local, hybrid)

| Data domain | Shared/dedicated cloud | Local multi-till server (offline-only) | Hybrid (local server + cloud) |
|---|---|---|---|
| Sales, returns, tenders | Cloud | Local server | Local server authoritative for its branch; replicated up to cloud |
| Stock ledger | Cloud | Local server | Local server for its branch; transfers between branches go through cloud |
| Cash, shifts | Cloud | Local server | Local server |
| Catalogue, prices, roles, users | Cloud | Local server | **Cloud** authoritative; pushed down to local server |
| Electronic payment verification | Cloud | Local server (needs internet) | Whichever runs the provider integration; recommended cloud |
| Reports | Cloud | Local | Cloud consolidated; local for branch |

Hybrid uses the **same push/pull protocol**: the local server acts as one "device" upstream (a server-class device registration) and as the sync server for its tills downstream. No PostgreSQL-level replication between cloud and local (avoids dual-primary). Validated in Phase 4/10.

**Multi-till local fallback (ADR-037).** Tills are PWA/Electron clients with the Dexie store; their upstream is the LAN server. If the LAN server is down, tills continue cash sales into their outbox and sync to the LAN server when it returns. Stock contention is then handled by `negative_stock` conflicts, exactly as for mobile devices.

## 10. Migration package format (ADR-019 detail)

```text
acpos-migration-<migration_id>.zip
  manifest.json
  data/
    0010_organisations.jsonl
    0020_branches.jsonl
    …            (dependency order, prefix = import order)
    0500_sales.jsonl
    0510_sale_lines.jsonl
    0600_stock_movements.jsonl
  attachments/<sha256>
  validation.json
```

`manifest.json`:

```json
{
  "format": "acpos-migration", "format_version": "1.0",
  "migration_id": "…", "kind": "full|delta",
  "source": { "installation_id": "…", "deployment_mode": "shared", "app_version": "…", "schema_version": "…" },
  "tenant_id": "…", "organisation_ids": ["…"],
  "exported_at": "…", "change_seq_from": 0, "change_seq_to": 918273,
  "entities": [ { "file": "data/0500_sales.jsonl", "entity": "sales.sale", "count": 15230, "sha256": "…" } ],
  "totals": { "sales_gross": "…", "sales_tax": "…", "tenders_by_method": { … }, "stock_on_hand": { "<variant>@<branch>": "…" }, "customer_balances_total": "…", "supplier_balances_total": "…" }
}
```

- Records are serialised by explicit per-entity exporters (not Django `dumpdata`) to a documented, versioned schema, so internal model refactors do not break the format.
- Every record keeps its UUID. Foreign keys reference UUIDs.
- The package can be encrypted (age/AES-GCM) for transport; checksums are over the plaintext.
- **As built in v1.0 (Phase 3, step 3.7):** the field list per entity is in `apps/migration/entities.py`. Each file is `data/<order>_<entity>.jsonl`. Money and quantities are decimal strings, times are ISO 8601, and ids are UUID strings. The plan is exported by its `plan_code`. The manifest also has `not_included`: password hashes, PINs and device tokens are never exported. `validation.json` is the exporter's own validation report, written after `manifest.json`. Totals also include `sale_lines_total`, `expenses` and `customer_ledger_total`. `supplier_balances_total` and `sales_tax` come with those features.
- **Format 1.1 (Phase 4, step 4.10):** the same files and fields per entity (Phase 4 records were already exported as they were added); the manifest's totals add the Phase 4 records: `discounts_total`; `reversals` (count, by kind, refund total); `refunds_by_method`; `shifts` (count by status, opening float, counted, expected, difference); `cash_movements_by_kind`; `stock_movements` (count, quantity by reason); `transfers_by_status`, `stocktakes_by_status`, `purchase_orders_by_status`; `goods_received` (count, total); and `approvals` (requests by status, decision count). (`supplier_balances_total` and `supplier_ledger_total` came with suppliers in step 4.7.) **Compatibility:** the reader refuses another major version only. A package is checked against the totals its manifest has, so a 1.0 package (fewer totals) still validates and imports; a 1.1 package must have every total. `tests/test_data_export.py` re-imports a business with every kind of Phase 4 record into an empty database and compares all totals.
- **Format 1.2 (Phase 5, step 5.2):** approval rules (`approvals.policy`) add `pending_minutes` and `approved_minutes` (empty = the usual time). A 1.0 or 1.1 package has neither; on import a field missing from a record is left to its default, so its rules get the usual times. Totals unchanged.
- **Format 1.3 (Phase 5, step 5.5):** the business (`organisations.organisation`) adds `two_step_for`, the permissions that make someone "must use two-step sign-in" (empty = nobody). An older package has none, so on import nobody is required to. Two-step sign-in itself (authenticator keys, recovery codes) never moves: the keys are encrypted with the old server's key, so people set it up again on the new system. Totals unchanged.

## 11. Import, reconciliation and cutover

**Import job** (`migration` app, Celery task, resumable):
1. Verify checksums and `format_version` compatibility; reject unknown major versions.
2. Validate each record against the entity schema; collect `MigrationException`s rather than failing silently.
3. Import entity files in order inside batches of e.g. 1,000 rows; upsert keyed by UUID (re-runs are idempotent). Checkpoint after each batch (`MigrationCheckpoint`: file, line, rows).
4. Rebuild projections (StockLevel, customer/supplier balances) from ledgers.
5. Reconcile (§11.1). Produce `ReconciliationReport` (JSON + PDF).
6. Unsupported fields/features in the destination are listed as exceptions requiring an explicit resolution; nothing is dropped silently (PRD §8).

### 11.1 Reconciliation checks

Counts per entity; and totals per organisation/branch/day: sales gross, discounts, tax, net; returns/refunds; tenders by method; payment attempts by status; cash movements and shift variances; expenses; customer and supplier balances (sum and per-party); stock on hand per variant per branch and movement totals by reason; membership/role/scope assignments; attachment checksums. A migration passes only if counts **and** totals **and** relationship checks (no orphan FKs) match, or every difference has a recorded, approved exception.

### 11.2 Cutover

```text
T-n days  Full export from source → import → reconcile (rehearsal; source still live)
T0        Announce window. Tell devices to flush outboxes; wait until pending = 0 or timeout.
T0+       Set source tenant status = write_frozen (push returns 423; devices keep queuing locally)
          Delta export: change_seq_from = last full export's change_seq_to
          Import delta → final reconciliation
          Switch: DNS for dedicated domain / device sync endpoint (devices receive a signed
          "relocate" instruction on next pull, or re-login to the new URL)
          Destination becomes primary; source status = archived (read-only)
          Devices flush queued events to destination (same idempotency keys → no duplicates)
T+30 days Retain source backup + migration report; then decommission per retention policy
```

Dual-primary writes are prevented by `write_frozen` on the source; devices never write to two upstreams because the relocate instruction is pulled only after the freeze.

## 12. Migration paths

| Path | Mechanism |
|---|---|
| Shared tenant → dedicated instance | Package export of the one tenant from shared DB → import into new dedicated instance → cutover (§11.2). Devices relocate. |
| Offline mobile device → shared cloud | Not a migration: devices always belong to a cloud tenant (ADR-046); pending events sync normally. |
| Offline mobile → dedicated instance | Device first syncs to its current cloud tenant; then tenant migrates shared → dedicated. Devices relocate. |
| Local single-device → cloud | Same as above (single-device is a client with a cloud tenant). |
| Local multi-till server → cloud/hybrid | Local server exports a package (it runs the same Django code) → import into cloud tenant → either (a) cloud becomes primary and tills relocate, or (b) hybrid: local server registered as server-class device and continues as branch authority. |
| Dedicated VPS → another VPS | Fast path: maintenance mode → `pg_dump -Fc` of the customer DB + volume rsync + secrets transfer → restore → health checks → DNS switch. Package path used if versions differ or as verification. |
| Dedicated → customer-controlled infrastructure | Package path (portable, version-checked), plus deployment bundle from doc 07. |

## 13. Test plan for this design (summary; full list in doc 08)

- Offline sale committed locally with network disabled; restart app; still present.
- Sync once after reconnection; replay the same batch 5× → one sale on server.
- Kill the request after server commit but before response → client retries → `duplicate` ack, no double sale.
- Server returns 500 mid-batch → earlier events acked, later retried, none lost.
- Two devices sell the last unit offline → both accepted, one `negative_stock` conflict.
- Dexie schema upgrade from every released version with pending events present.
- Pull watermark concurrency test: interleaved transactions never cause a skipped change.
- Migration round-trip: export → import into empty instance → reconciliation passes; interrupt mid-import and resume → same result; re-run import → no duplicates.
