/**
 * Sizes and options of a product (step 4.8). The API returns each product with its
 * `variants`, the first size (`is_default`) first. A product with one variant has no sizes:
 * its variant usually has no name and is shown as the product itself.
 */

const UNITS = ["each", "kg", "litre", "pack"];

/** The units to choose from, keeping one a product already has ("bag") so that saving the
 * form does not rewrite it. */
export function unitOptions(current) {
  return current && !UNITS.includes(current) ? [...UNITS, current] : UNITS;
}

/** The order variants are listed in: as arranged, else by name with "330ml" before "1000ml".
 * Takes products' variants ({name}) and till items ({variant_name}). */
export function compareVariants(a, b) {
  const name = (v) => v.variant_name ?? v.name ?? "";
  return (a.sort_order ?? 0) - (b.sort_order ?? 0) || name(a).localeCompare(name(b), undefined, { numeric: true });
}

/** "Coke 500ml", or just "Coke" for a product without sizes. */
export function variantLabel(product, variant) {
  return variant?.name ? `${product.name} ${variant.name}` : product.name;
}

/** True once a product has more than one size or option. */
export function hasSizes(product) {
  return (product.variants ?? []).length > 1;
}

/** Adding a second size needs a name for the first one too. */
export function needsDefaultName(product) {
  const first = (product.variants ?? []).find((v) => v.is_default);
  return Boolean(first) && !first.name;
}

/**
 * One row per size, for pickers that choose what to count, send or order:
 * `{ variant_id, product_id, name, sku }`. Sizes taken off sale are left out.
 */
export function pickableVariants(products, { trackedOnly = false } = {}) {
  const rows = [];
  for (const product of products) {
    if (trackedOnly && !product.track_stock) continue;
    const variants = product.variants?.length
      ? product.variants
      : [{ id: product.variant_id, name: "", sku: product.sku, is_active: true }];
    for (const variant of variants) {
      if (!variant.is_active) continue;
      rows.push({
        variant_id: variant.id,
        product_id: product.id,
        name: variantLabel(product, variant),
        sku: variant.sku ?? null,
        ...(product.track_batches ? { track_batches: true } : {}),
      });
    }
  }
  return rows;
}

/** Barcodes typed as "a, b , c" into a list. */
export function parseCodes(text) {
  return String(text ?? "")
    .split(",")
    .map((c) => c.trim())
    .filter(Boolean);
}
