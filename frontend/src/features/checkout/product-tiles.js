/**
 * The till shows one tile per product: its variants (sizes, flavours) are chosen after the
 * tap. These only shape what `sellableItems` returns; the cart still holds single variants.
 */
import { formatMoney } from "@/domain/money";
import { compareVariants } from "@/features/products/variant-logic";

import { isOutOfStock } from "./cart";

/**
 * @param {import("@/offline/catalogue").SellableItem[]} items
 * @returns {{product_id: string, name: string, options: object[]}[]} by name. A tile with one
 *   option (no variants, or only one matches the search) is named for that option.
 */
export function productTiles(items) {
  const byProduct = new Map();
  for (const item of items) {
    if (!byProduct.has(item.product_id)) byProduct.set(item.product_id, []);
    byProduct.get(item.product_id).push(item);
  }
  return [...byProduct]
    .map(([product_id, options]) => ({
      product_id,
      name: options.length > 1 ? options[0].product_name : options[0].name,
      options: [...options].sort(compareVariants),
    }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** "GHS 8.00", or "GHS 6.00 to GHS 8.00" when the options differ. */
export function priceRange(options, currency) {
  const prices = options.map((o) => o.price).sort((a, b) => Number(a) - Number(b));
  const low = formatMoney(prices[0], currency);
  const high = formatMoney(prices.at(-1), currency);
  return low === high ? low : `${low} to ${high}`;
}

/** True when every option is counted and none is left on record. */
export function allOutOfStock(options) {
  return options.every((o) => o.track_stock && isOutOfStock(o.on_hand));
}
