import Big from "big.js";

/**
 * Which batches a sale takes from, worked out on the till from its own copy (doc 30 §4.5):
 * the earliest expiry first, a batch the cashier chose before the others, never an expired
 * one. The server works from what is named here.
 */

/** Today where the business trades, as "YYYY-MM-DD". */
export function businessDate(timezone, moment = new Date()) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone || undefined,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(moment);
}

const byExpiry = (a, b) => a.expiry_date.localeCompare(b.expiry_date) || a.number.localeCompare(b.number);

/** The batches that can still be sold, soonest to expire first. */
export function sellableBatches(rows, today) {
  return (rows ?? []).filter((r) => r.expiry_date >= today && new Big(r.on_hand).gt(0)).sort(byExpiry);
}

/**
 * @param {{batch_id: string, number: string, expiry_date: string, on_hand: string}[]} rows
 *   this branch's batches of one product
 * @param {{ quantity: string, today: string, onHand?: string|null, chosen?: string|null }} sale
 * @returns {{ parts: {batch_id: string, number: string, expiry_date: string, quantity: string}[],
 *             blocked: boolean }}
 *   Quantity beyond the batches is in no part: stock not counted into a batch, or a delivery
 *   this till has not heard of yet. `blocked` when expired stock is all there is on record.
 */
export function planBatches(rows, { quantity, today, onHand = null, chosen = null }) {
  const good = sellableBatches(rows, today);
  const all = (rows ?? []).reduce((sum, r) => sum.plus(r.on_hand), new Big(0));
  const loose = new Big(onHand ?? "0").minus(all);
  const expired = (rows ?? []).some((r) => r.expiry_date < today && new Big(r.on_hand).gt(0));
  if (expired && !good.length && loose.lte(0)) return { parts: [], blocked: true };

  const ordered = [...good].sort((a, b) => Number(b.batch_id === chosen) - Number(a.batch_id === chosen));
  const parts = [];
  let remaining = new Big(quantity);
  for (const row of ordered) {
    if (remaining.lte(0)) break;
    const take = remaining.lt(row.on_hand) ? remaining : new Big(row.on_hand);
    parts.push({
      batch_id: row.batch_id,
      number: row.number,
      expiry_date: row.expiry_date,
      quantity: take.toFixed(),
    });
    remaining = remaining.minus(take);
  }
  return { parts, blocked: false };
}
