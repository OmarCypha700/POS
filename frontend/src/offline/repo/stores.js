/** Server pull keys → local store names (offline/db.js). */
export const PULL_STORE_MAP = {
  // Not in CATALOGUE_STORES: a resync must not wipe customers made here and not yet sent.
  customers: "customers",
  categories: "categories",
  expense_categories: "expense_categories",
  products: "products",
  variants: "variants",
  barcodes: "barcodes",
  stock_levels: "stock_levels",
  batch_levels: "batch_levels",
};
