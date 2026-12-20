import Big from "big.js";
import { v7 as uuidv7 } from "uuid";

/**
 * Held sales (step 4.3, doc 16 D8): a cart parked on this till to finish later, for example
 * while a customer fetches money. Kept on this device only, never synced: a held sale is not
 * a sale yet, so it moves no stock and no money. Cleared when the till's shift closes.
 *
 * Record: { id, register_id, held_at, held_by, cart: [{ item, quantity, discount }],
 *           customer: {id, name}|null, sale_discount, total, count }
 */

/** Park the current cart. `total` is what the till showed, for the list. */
export async function holdSale(repo, { context, cart, customer = null, saleDiscount = null, total, now = Date.now }) {
  if (!cart?.length) throw new Error("There is nothing to hold.");
  const held = {
    id: uuidv7(),
    register_id: context.register_id,
    held_at: new Date(now()).toISOString(),
    held_by: context.user_name ?? null,
    cart: cart.map(({ item, quantity, discount, batch_id }) => ({
      item,
      quantity,
      discount: discount ?? null,
      ...(batch_id ? { batch_id } : {}),
    })),
    customer: customer ? { id: customer.id, name: customer.name } : null,
    sale_discount: saleDiscount ?? null,
    total,
    count: cart.length,
  };
  await repo.put("held_sales", held);
  return held;
}

/** This till's held sales, oldest first. */
export async function heldSales(repo, registerId) {
  const rows = await repo.query("held_sales", { index: "register_id", equals: registerId });
  return rows.sort((a, b) => a.held_at.localeCompare(b.held_at));
}

/** Remove a held sale: thrown away, or finished (completed or held again). A held sale being
 * finished stays saved until then, so a reload of the till cannot lose it. */
export async function discardHeld(repo, id) {
  await repo.delete("held_sales", id);
}

/** Remove this till's held sales (at shift close, D8). Returns how many there were. */
export async function clearHeld(repo, registerId) {
  return repo.transaction(["held_sales"], async () => {
    const rows = await repo.query("held_sales", { index: "register_id", equals: registerId });
    for (const row of rows) await repo.delete("held_sales", row.id);
    return rows.length;
  });
}

/**
 * Bring a held cart up to date with the products on this device now: prices may have
 * changed while it waited, and a product may no longer be sold. The cashier is told both.
 * @param {{item: object, quantity: string, discount: object|null}[]} cart
 * @param {Map<string, object>} current  sellable items by variant id
 * @returns {{ cart: object[], repriced: string[], removed: string[] }}
 */
export function refreshHeldCart(cart, current) {
  const repriced = [];
  const removed = [];
  const fresh = [];
  for (const line of cart) {
    const now = current.get(line.item.variant_id);
    if (!now) {
      removed.push(line.item.name);
      continue;
    }
    if (!new Big(now.price).eq(new Big(line.item.price))) repriced.push(now.name);
    fresh.push({ ...line, item: now });
  }
  return { cart: fresh, repriced, removed };
}
