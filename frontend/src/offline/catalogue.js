import { variantLabel } from "@/features/products/variant-logic";

/**
 * Read-only views of the local catalogue for the till. Work fully offline.
 *
 * @typedef {object} SellableItem
 * @property {string} product_id
 * @property {string} variant_id
 * @property {string} name                the product's name, then the variant's if it has one
 * @property {string} product_name
 * @property {string} variant_name        "" for a product without variants
 * @property {string} unit
 * @property {string|null} category_id
 * @property {string|null} sku
 * @property {string} price               decimal string, e.g. "35.0000"
 * @property {string} price_version_id
 * @property {string} currency
 * @property {boolean} track_stock
 * @property {string|null} on_hand       decimal string at the till's branch; null if unknown
 * @property {boolean} track_batches
 * @property {object[]} batches          the branch's batches of it (doc 30)
 */

function toItem(product, variant, stock, batches = []) {
  return {
    product_id: product.id,
    variant_id: variant.id,
    name: variantLabel(product, variant),
    product_name: product.name,
    variant_name: variant.name ?? "",
    sort_order: variant.sort_order ?? 0,
    unit: product.unit,
    category_id: product.category_id ?? null,
    sku: variant.sku,
    price: variant.price,
    price_version_id: variant.price_version_id,
    currency: variant.currency,
    track_stock: product.track_stock,
    on_hand: stock ? stock.on_hand : null,
    track_batches: Boolean(product.track_batches),
    batches,
  };
}

async function stockFor(repo, variantId, branchId) {
  if (!branchId) return undefined;
  const rows = await repo.query("stock_levels", {
    index: "[variant_id+branch_id]",
    equals: [variantId, branchId],
  });
  return rows[0];
}

/**
 * Active categories in till order (step 3.2).
 * @returns {Promise<{id: string, name: string, sort_order: number}[]>}
 */
export async function activeCategories(repo) {
  const rows = await repo.query("categories");
  return rows
    .filter((c) => c.is_active)
    .sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name));
}

/**
 * Active products with an active variant and a price, optionally filtered by search text
 * and/or category (a search always looks across all categories).
 * @param {import("./repo").LocalRepository} repo
 * @param {{ branchId?: string|null, search?: string, categoryId?: string|null }} [options]
 * @returns {Promise<SellableItem[]>}
 */
export async function sellableItems(repo, { branchId = null, search = "", categoryId = null } = {}) {
  const term = search.trim().toLowerCase();
  const [products, variants] = await Promise.all([
    repo.query("products"),
    repo.query("variants"),
  ]);
  const byId = new Map(products.map((p) => [p.id, p]));
  let barcodeVariant = null;
  if (term) {
    const hits = await repo.query("barcodes", { index: "code", equals: search.trim() });
    barcodeVariant = hits.find((b) => b.is_active)?.variant_id ?? null;
  }
  // Read once for the whole branch, however many products there are.
  const held = new Map();
  if (branchId) {
    for (const row of await repo.query("batch_levels", { index: "branch_id", equals: branchId })) {
      held.set(row.variant_id, [...(held.get(row.variant_id) ?? []), row]);
    }
  }
  const items = [];
  for (const variant of variants) {
    const product = byId.get(variant.product_id);
    if (!product?.is_active || !variant.is_active || variant.price == null) continue;
    if (categoryId && !term && product.category_id !== categoryId) continue;
    if (term) {
      // "Multifruit" and "don simon multi" both find that variant.
      const matches =
        variantLabel(product, variant).toLowerCase().includes(term) ||
        (variant.sku && variant.sku.toLowerCase() === term) ||
        variant.id === barcodeVariant;
      if (!matches) continue;
    }
    items.push(toItem(product, variant, await stockFor(repo, variant.id, branchId), held.get(variant.id)));
  }
  return items.sort((a, b) => a.name.localeCompare(b.name));
}

/**
 * Exact barcode lookup for scanners.
 * @returns {Promise<SellableItem|null>}
 */
export async function findByBarcode(repo, code, { branchId = null } = {}) {
  const hits = await repo.query("barcodes", { index: "code", equals: String(code).trim() });
  const barcode = hits.find((b) => b.is_active);
  if (!barcode) return null;
  const variant = await repo.get("variants", barcode.variant_id);
  const product = variant && (await repo.get("products", variant.product_id));
  if (!product?.is_active || !variant.is_active || variant.price == null) return null;
  const batches = branchId
    ? await repo.query("batch_levels", { index: "[variant_id+branch_id]", equals: [variant.id, branchId] })
    : [];
  return toItem(product, variant, await stockFor(repo, variant.id, branchId), batches);
}

/** When the catalogue was last brought up to date on this device (ISO string or null). */
export async function catalogueSyncedAt(repo) {
  return (await repo.getMeta("catalogue_synced_at")) ?? null;
}
