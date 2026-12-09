import Big from "big.js";

import { formatMoney } from "@/domain/money";
import { isRecordedTender, PAYMENT_LABELS } from "@/domain/sale";

import { discountLabel } from "./cart";

/** True when a figure on a sale is above zero (sales from before step 4.3 have none). */
export const hasAmount = (value) => value != null && new Big(value).gt(0);
import { DEFAULT_TIME_ZONE } from "@/domain/time";

/**
 * A receipt as plain text, for sharing through WhatsApp or any app (step 3.6, D6). Same
 * content as the on-screen receipt. Works offline: everything comes from the device.
 */

/** "Confirmed by Paystack, reference acp_…" (step 6.3, doc 21 §5.3). */
export function confirmedLine(sale, tender) {
  return `Confirmed by ${sale.confirmed_by || "the payment provider"}, reference ${tender.reference || ""}`.trim();
}

/** Payments of a local sale. Sales saved before step 3.1 have only a cash amount. */
export function saleTenders(sale) {
  if (sale.tenders?.length) return sale.tenders;
  return [{ id: "cash", method: "cash", amount: sale.tendered, change: sale.change }];
}

/** The business lines at the top of a receipt, skipping what is not set. */
export function receiptHeader(context = {}) {
  return [
    context.business_name,
    context.branch_address?.trim(),
    context.business_phone ? `Tel ${context.business_phone}` : "",
    context.business_tin ? `TIN ${context.business_tin}` : "",
  ].filter(Boolean);
}

export function receiptDate(iso, timeZone = DEFAULT_TIME_ZONE) {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone, day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit",
  }).format(new Date(iso));
}

/**
 * @param {object} sale  local sale record
 * @param {object} context  till context (business details, timezone)
 * @param {{ customerOwes?: string|null }} [extra]
 */
export function receiptText(sale, context = {}, { customerOwes = null } = {}) {
  const currency = sale.currency;
  const money = (value) => formatMoney(value, currency);
  const tenders = saleTenders(sale);
  const out = [...receiptHeader(context), ""];
  out.push(`Receipt ${sale.receipt_no}`);
  out.push(receiptDate(sale.created_at, context.timezone || DEFAULT_TIME_ZONE));
  out.push("");
  for (const line of sale.lines) {
    out.push(line.name);
    out.push(`  ${line.quantity} x ${money(line.unit_price)} = ${money(line.line_total)}`);
    if (hasAmount(line.line_discount)) {
      out.push(`  Discount ${discountLabel(line.discount, currency)} -${money(line.line_discount)}`);
    }
  }
  out.push("--------");
  if (hasAmount(sale.discount_total)) {
    out.push(`Subtotal ${money(sale.subtotal)}`);
    if (sale.sale_discount) {
      out.push(`Sale discount ${discountLabel(sale.sale_discount, currency)} -${money(sale.sale_discount.amount)}`);
    }
    out.push(`You saved ${money(sale.discount_total)}`);
  }
  out.push(`Total ${money(sale.total)}`);
  for (const t of tenders) {
    const star = isRecordedTender(t) ? "*" : "";
    out.push(`${PAYMENT_LABELS[t.method] ?? t.method}${star} ${money(t.amount)}${t.reference && !t.payment_attempt_id ? ` (Ref ${t.reference})` : ""}`);
    if (t.payment_attempt_id) out.push(confirmedLine(sale, t));
  }
  if (new Big(sale.change ?? 0).gt(0)) out.push(`Change ${money(sale.change)}`);
  if (sale.customer_name) {
    out.push(`Customer ${sale.customer_name}`);
    if (customerOwes != null) {
      const owes = new Big(customerOwes);
      out.push(`${owes.lt(0) ? "In credit" : "Now owes"} ${money(owes.abs().toFixed())}`);
    }
  }
  if (tenders.some(isRecordedTender)) {
    out.push("* Recorded by the cashier, not verified by this app.");
  }
  if (context.receipt_footer) out.push("", context.receipt_footer);
  return out.join("\n");
}

/**
 * Share through the phone's share sheet; where there is none (most desktops), copy to the
 * clipboard instead. Returns "shared", "copied" or "cancelled"; throws if neither works.
 */
export async function shareReceipt(text, { title = "Receipt", nav = globalThis.navigator } = {}) {
  if (nav?.share && (!nav.canShare || nav.canShare({ text }))) {
    try {
      await nav.share({ title, text });
      return "shared";
    } catch (error) {
      if (error?.name === "AbortError") return "cancelled";
      // Some browsers refuse share outside a click or for other reasons: fall back to copying.
    }
  }
  if (nav?.clipboard?.writeText) {
    await nav.clipboard.writeText(text);
    return "copied";
  }
  throw new Error("This browser can neither share nor copy. Use Print instead.");
}
