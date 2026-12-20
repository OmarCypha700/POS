import Big from "big.js";

/**
 * Pure helpers for the stock screen (step 4.6). The server checks everything again; these
 * only let the screen say what will happen before it is sent.
 */

const toBig = (value) => {
  try {
    const text = String(value ?? "").trim();
    return text === "" ? null : new Big(text);
  } catch {
    return null;
  }
};

/**
 * What to send when receiving a transfer. `entered` maps line id to the typed quantity;
 * a line left blank arrived in full. Returns { lines, short, over, invalid }: `lines` for
 * the request (only lines that differ from what was sent), and the ids of lines that are
 * short, over what was sent (refused by the server) or not a number.
 */
export function receivePlan(transferLines, entered) {
  const lines = [];
  const short = [];
  const over = [];
  const invalid = [];
  for (const line of transferLines) {
    const typed = entered[line.id];
    if (typed === undefined || String(typed).trim() === "") continue;
    const quantity = toBig(typed);
    if (quantity === null || quantity.lt(0)) {
      invalid.push(line.id);
      continue;
    }
    const sent = new Big(line.quantity_sent);
    if (quantity.gt(sent)) over.push(line.id);
    else if (quantity.lt(sent)) short.push(line.id);
    if (!quantity.eq(sent)) lines.push({ line: line.id, quantity_received: quantity.toString() });
  }
  return { lines, short, over, invalid };
}

/** Lines for a new transfer: merges repeated products, drops empty quantities. */
export function transferLines(rows) {
  const merged = new Map();
  for (const row of rows) {
    const quantity = toBig(row.quantity);
    if (!row.variant || quantity === null || quantity.lte(0)) continue;
    // A batched product is one line per batch; `batch` is null for the stock in none.
    const batch = row.tracked ? (row.batch === "none" ? null : row.batch) : undefined;
    const key = `${row.variant}/${batch ?? ""}`;
    const before = merged.get(key);
    merged.set(key, {
      variant: row.variant,
      ...(batch === undefined ? {} : { batch }),
      quantity: before ? before.quantity.plus(quantity) : quantity,
    });
  }
  return [...merged.values()].map((line) => ({ ...line, quantity: line.quantity.toString() }));
}

/** A count sheet line's difference as a signed text ("+2", "-1.5", "0"), or "" if not counted. */
export function differenceText(line) {
  if (line.counted == null || line.expected == null) return "";
  const diff = new Big(line.counted).minus(new Big(line.expected));
  const text = diff.toFixed(3).replace(/\.?0+$/, "");
  return diff.gt(0) ? `+${text}` : text;
}

/** Count sheet lines matching a search, with uncounted ones first if asked. */
export function filterSheet(lines, search, { uncountedFirst = false } = {}) {
  const term = search.trim().toLowerCase();
  const found = term
    ? lines.filter((l) =>
        [l.product_name, l.variant_name, l.sku].some((v) => v && v.toLowerCase().includes(term)),
      )
    : lines;
  if (!uncountedFirst) return found;
  // A product's batch rows stay together, above the finished ones while any is uncounted.
  const waiting = new Set(found.filter((l) => l.counted == null).map((l) => l.variant ?? l));
  const isWaiting = (l) => waiting.has(l.variant ?? l);
  return [...found.filter(isWaiting), ...found.filter((l) => !isWaiting(l))];
}

export const TRANSFER_STATUS = { sent: "In transit", received: "Received", cancelled: "Cancelled" };
export const STOCKTAKE_STATUS = {
  counting: "Counting",
  waiting_approval: "Waiting for approval",
  applied: "Applied",
  cancelled: "Cancelled",
};
