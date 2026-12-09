import { addDays } from "@/domain/time";

/**
 * The Payments page (step 6.5, doc 21 §5.5), tested without a browser. The tables come from
 * the server (reports/payments/…); these helpers are for its buttons.
 */
export const ACTION_LABELS = {
  check: "Check now",
  attach: "Attach to a sale",
  refund: "Refund through the provider",
  approve: "Approve refund",
  close: "Close",
  check_refund: "Check now",
};

/** Buttons that need the right to manage refunds (step 6.4). */
const REFUND_ACTIONS = ["refund", "approve", "close"];

/** The row's buttons this person may use. */
export function allowedActions(actions, permissions) {
  return (actions ?? []).filter((a) => {
    if (a === "attach") return permissions.includes("payments.payment.attach");
    if (REFUND_ACTIONS.includes(a)) return permissions.includes("payments.refund.manage");
    return true;
  });
}

/** What is wrong with a refund of a payment that was on no sale, or "" (step 6.4). */
export function refundProblem({ amount, reason }, refundable) {
  const text = String(amount ?? "").trim();
  if (!/^\d+(\.\d{1,2})?$/.test(text) || Number(text) <= 0) return "Type the amount to refund.";
  if (refundable != null && Number(text) > Number(refundable)) return `At most ${refundable} can be refunded.`;
  if (!String(reason ?? "").trim()) return "Say why the money goes back.";
  return "";
}

/** What is missing before a refund is closed without the provider sending it. */
export function closeProblem(note) {
  return String(note ?? "").trim() ? "" : "Say how the customer got the money back, or why it is closed.";
}

/** What is missing before a payment can be attached, or "" when nothing is. */
export function attachProblem({ receipt, reason }) {
  if (!String(receipt ?? "").trim()) return "Type the sale's receipt number.";
  if (!String(reason ?? "").trim()) return "Say why this payment belongs to that sale.";
  return "";
}

export function receiptLookupUrl(receipt) {
  return `/api/v1/sales?receipt_no=${encodeURIComponent(String(receipt).trim())}`;
}

/** The dates to fetch settlements for: the period, and the day after it (a provider pays out
 * the next working day). */
export function settlementRange(from, to) {
  return { date_from: from, date_to: addDays(to, 1) };
}

/** One line about a fetch. */
export function fetchSummary({ new: added = 0, changed = 0, unchanged = 0, errors = [] }) {
  const parts = [];
  if (added) parts.push(`${added} new`);
  if (changed) parts.push(`${changed} changed by the provider`);
  if (unchanged) parts.push(`${unchanged} unchanged`);
  const text = parts.length ? `Settlements: ${parts.join(", ")}.` : "No settlements in those dates.";
  return errors.length ? `${text} ${errors.join(" ")}` : text;
}
