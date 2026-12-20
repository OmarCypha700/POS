import Dexie from "dexie";

/**
 * Local IndexedDB databases (doc 06 §2, ADR-034).
 *
 * - "acpos-device": one per browser/installation. Installation id and session.
 * - "acpos-t-<tenant id>": one per business signed in on this device, so data never mixes
 *   if someone signs in to a different business on the same browser.
 *
 * SCHEMA CHANGES: never edit an existing version. Add a new `db.version(n)` with the full
 * store list and, if data must change, an `.upgrade()` function. Tests open every older
 * version with data and upgrade it (doc 11 exit criterion 5).
 */

export const DEVICE_DB_NAME = "acpos-device";

export function openDeviceDb(name = DEVICE_DB_NAME) {
  const db = new Dexie(name);
  db.version(1).stores({ meta: "key" });
  return db;
}

/** Store definitions per version, oldest first. Exported for upgrade tests. */
export const TENANT_DB_VERSIONS = [
  {
    version: 1,
    stores: {
      meta: "key",
      products: "id, name, server_version",
      variants: "id, product_id, sku, server_version",
      barcodes: "id, &code, variant_id, server_version",
      stock_levels: "id, [variant_id+branch_id], variant_id, branch_id, server_version",
    },
  },
  {
    // Step 2.4: sales made on this device and the outbox of events waiting to be sent.
    version: 2,
    stores: {
      meta: "key",
      products: "id, name, server_version",
      variants: "id, product_id, sku, server_version",
      barcodes: "id, &code, variant_id, server_version",
      stock_levels: "id, [variant_id+branch_id], variant_id, branch_id, server_version",
      sales: "id, &device_seq, created_at, sync_status",
      outbox: "event_id, &idempotency_key, state, device_seq, created_at",
    },
  },
  {
    // Step 3.2: product categories. Products already on the device have no category_id
    // and the pull cursor is past the categories, so forget the cursor: the next sync
    // downloads the whole catalogue again. Sales and the outbox are not touched.
    version: 3,
    stores: {
      meta: "key",
      categories: "id, sort_order, server_version",
      products: "id, name, category_id, server_version",
      variants: "id, product_id, sku, server_version",
      barcodes: "id, &code, variant_id, server_version",
      stock_levels: "id, [variant_id+branch_id], variant_id, branch_id, server_version",
      sales: "id, &device_seq, created_at, sync_status",
      outbox: "event_id, &idempotency_key, state, device_seq, created_at",
    },
    upgrade: (tx) => tx.table("meta").delete("pull_cursor"),
  },
  {
    // Step 3.3: customers (pulled, or created here and not yet sent) and the credit sales
    // and payments made on this device. Customers created elsewhere before this version
    // were skipped by older pulls, so the cursor is forgotten again (full download).
    version: 4,
    stores: {
      meta: "key",
      categories: "id, sort_order, server_version",
      products: "id, name, category_id, server_version",
      variants: "id, product_id, sku, server_version",
      barcodes: "id, &code, variant_id, server_version",
      stock_levels: "id, [variant_id+branch_id], variant_id, branch_id, server_version",
      sales: "id, &device_seq, created_at, sync_status",
      outbox: "event_id, &idempotency_key, state, device_seq, created_at",
      customers: "id, name, phone, server_version",
      customer_entries: "id, customer_id, event_id, created_at",
    },
    upgrade: (tx) => tx.table("meta").delete("pull_cursor"),
  },
  {
    // Step 3.4: expense categories (pulled) and the expenses recorded on this device. The
    // cursor is forgotten again so the categories download (full download).
    version: 5,
    stores: {
      meta: "key",
      categories: "id, sort_order, server_version",
      products: "id, name, category_id, server_version",
      variants: "id, product_id, sku, server_version",
      barcodes: "id, &code, variant_id, server_version",
      stock_levels: "id, [variant_id+branch_id], variant_id, branch_id, server_version",
      sales: "id, &device_seq, created_at, sync_status",
      outbox: "event_id, &idempotency_key, state, device_seq, created_at",
      customers: "id, name, phone, server_version",
      customer_entries: "id, customer_id, event_id, created_at",
      expense_categories: "id, sort_order, server_version",
      expenses: "id, created_at, sync_status",
    },
    upgrade: (tx) => tx.table("meta").delete("pull_cursor"),
  },
  {
    // Step 4.1: till shifts and the cash paid in, paid out or dropped during them. Nothing
    // existing changes, so the pull cursor is kept.
    version: 6,
    stores: {
      meta: "key",
      categories: "id, sort_order, server_version",
      products: "id, name, category_id, server_version",
      variants: "id, product_id, sku, server_version",
      barcodes: "id, &code, variant_id, server_version",
      stock_levels: "id, [variant_id+branch_id], variant_id, branch_id, server_version",
      sales: "id, &device_seq, created_at, sync_status",
      outbox: "event_id, &idempotency_key, state, device_seq, created_at",
      customers: "id, name, phone, server_version",
      customer_entries: "id, customer_id, event_id, created_at",
      expense_categories: "id, sort_order, server_version",
      expenses: "id, created_at, sync_status",
      shifts: "id, register_id, status, opened_at",
      cash_movements: "id, shift_id, created_at",
    },
  },
  {
    // Step 4.3: sales parked on this till to finish later (D8). They stay on this device,
    // are never synced, and are not sales until completed. Nothing existing changes.
    version: 7,
    stores: {
      meta: "key",
      categories: "id, sort_order, server_version",
      products: "id, name, category_id, server_version",
      variants: "id, product_id, sku, server_version",
      barcodes: "id, &code, variant_id, server_version",
      stock_levels: "id, [variant_id+branch_id], variant_id, branch_id, server_version",
      sales: "id, &device_seq, created_at, sync_status",
      outbox: "event_id, &idempotency_key, state, device_seq, created_at",
      customers: "id, name, phone, server_version",
      customer_entries: "id, customer_id, event_id, created_at",
      expense_categories: "id, sort_order, server_version",
      expenses: "id, created_at, sync_status",
      shifts: "id, register_id, status, opened_at",
      cash_movements: "id, shift_id, created_at",
      held_sales: "id, register_id, held_at",
    },
  },
  {
    // Step 4.4: voids and returns made on this device, waiting to be sent or sent. Each
    // points to a sale; the sale itself never changes. Nothing existing changes.
    version: 8,
    stores: {
      meta: "key",
      categories: "id, sort_order, server_version",
      products: "id, name, category_id, server_version",
      variants: "id, product_id, sku, server_version",
      barcodes: "id, &code, variant_id, server_version",
      stock_levels: "id, [variant_id+branch_id], variant_id, branch_id, server_version",
      sales: "id, &device_seq, created_at, sync_status",
      outbox: "event_id, &idempotency_key, state, device_seq, created_at",
      customers: "id, name, phone, server_version",
      customer_entries: "id, customer_id, event_id, created_at",
      expense_categories: "id, sort_order, server_version",
      expenses: "id, created_at, sync_status",
      shifts: "id, register_id, status, opened_at",
      cash_movements: "id, shift_id, created_at",
      held_sales: "id, register_id, held_at",
      reversals: "id, sale_id, created_at, sync_status",
    },
  },
  {
    // Step 4.5: managers' offline approval keys on this till (ADR-038, spike S6). Each private
    // key is stored only wrapped with a key made from that manager's PIN. Nothing existing
    // changes.
    version: 9,
    stores: {
      meta: "key",
      categories: "id, sort_order, server_version",
      products: "id, name, category_id, server_version",
      variants: "id, product_id, sku, server_version",
      barcodes: "id, &code, variant_id, server_version",
      stock_levels: "id, [variant_id+branch_id], variant_id, branch_id, server_version",
      sales: "id, &device_seq, created_at, sync_status",
      outbox: "event_id, &idempotency_key, state, device_seq, created_at",
      customers: "id, name, phone, server_version",
      customer_entries: "id, customer_id, event_id, created_at",
      expense_categories: "id, sort_order, server_version",
      expenses: "id, created_at, sync_status",
      shifts: "id, register_id, status, opened_at",
      cash_movements: "id, shift_id, created_at",
      held_sales: "id, register_id, held_at",
      reversals: "id, sale_id, created_at, sync_status",
      approval_keys: "id, membership_id",
    },
  },
  {
    // A till now downloads the same things whoever is signed in: no cost prices, every
    // customer. Devices hold rows chosen for one person, so the cursor is forgotten and the
    // next sync downloads everything again. Sales and the outbox are not touched.
    version: 10,
    stores: {
      meta: "key",
      categories: "id, sort_order, server_version",
      products: "id, name, category_id, server_version",
      variants: "id, product_id, sku, server_version",
      barcodes: "id, &code, variant_id, server_version",
      stock_levels: "id, [variant_id+branch_id], variant_id, branch_id, server_version",
      sales: "id, &device_seq, created_at, sync_status",
      outbox: "event_id, &idempotency_key, state, device_seq, created_at",
      customers: "id, name, phone, server_version",
      customer_entries: "id, customer_id, event_id, created_at",
      expense_categories: "id, sort_order, server_version",
      expenses: "id, created_at, sync_status",
      shifts: "id, register_id, status, opened_at",
      cash_movements: "id, shift_id, created_at",
      held_sales: "id, register_id, held_at",
      reversals: "id, sale_id, created_at, sync_status",
      approval_keys: "id, membership_id",
    },
    upgrade: (tx) => tx.table("meta").delete("pull_cursor"),
  },
  {
    // Doc 30: each branch's batches. Products already on the device have no
    // track_batches and the cursor is past the batches, so everything downloads again.
    version: 11,
    stores: {
      meta: "key",
      categories: "id, sort_order, server_version",
      products: "id, name, category_id, server_version",
      variants: "id, product_id, sku, server_version",
      barcodes: "id, &code, variant_id, server_version",
      stock_levels: "id, [variant_id+branch_id], variant_id, branch_id, server_version",
      sales: "id, &device_seq, created_at, sync_status",
      outbox: "event_id, &idempotency_key, state, device_seq, created_at",
      customers: "id, name, phone, server_version",
      customer_entries: "id, customer_id, event_id, created_at",
      expense_categories: "id, sort_order, server_version",
      expenses: "id, created_at, sync_status",
      shifts: "id, register_id, status, opened_at",
      cash_movements: "id, shift_id, created_at",
      held_sales: "id, register_id, held_at",
      reversals: "id, sale_id, created_at, sync_status",
      approval_keys: "id, membership_id",
      batch_levels: "id, [variant_id+branch_id], variant_id, branch_id, server_version",
    },
    upgrade: (tx) => tx.table("meta").delete("pull_cursor"),
  },
];

/** Server-owned data a resync may wipe and download again. Never anything made here. */
export const CATALOGUE_STORES = [
  "categories",
  "products",
  "variants",
  "barcodes",
  "stock_levels",
  "batch_levels",
  "expense_categories",
];

export function tenantDbName(tenantId) {
  return `acpos-t-${tenantId}`;
}

export function openTenantDb(tenantId, { upTo } = {}) {
  const db = new Dexie(tenantDbName(tenantId));
  for (const { version, stores, upgrade } of TENANT_DB_VERSIONS) {
    if (upTo !== undefined && version > upTo) break;
    const v = db.version(version).stores(stores);
    if (upgrade) v.upgrade(upgrade);
  }
  return db;
}

export const LOCAL_SCHEMA_VERSION = TENANT_DB_VERSIONS.at(-1).version;
