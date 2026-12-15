import Big from "big.js";

import { formatMoney } from "@/domain/money";
import { isRecordedMethod, isRecordedTender, PAYMENT_LABELS } from "@/domain/sale";
import { discountLabel, formatQuantity } from "@/features/checkout/cart";
import { logoLine } from "@/features/checkout/receipt-raster";
import { copyLine, PAPERS, paperOf } from "@/features/checkout/receipt-paper";
import {
  confirmedLine,
  hasAmount,
  receiptDate,
  receiptHeader,
  saleTenders,
} from "@/features/checkout/receipt-text";

/**
 * A receipt as lines of text for a network receipt printer (step 7.5, doc 22 §5.7). The
 * desktop app turns these into ESC/POS commands; the page never sends printer bytes. Same
 * content as the receipt on screen and on paper (receipt.jsx), in two columns sized to the
 * paper. Works offline: everything comes from the device.
 *
 *   { paper, lines: [{ text, align, bold, size } | { rule: true }], cut: true, drawer }
 */

const REFUND_LABELS = { ...PAYMENT_LABELS, credit: "Off what they owe" };

/** "Left ..... right" in `width` characters; when both don't fit, the left on its own line. */
export function pair(left, right, width) {
  const l = String(left);
  const r = String(right);
  const gap = width - l.length - r.length;
  if (gap >= 1) return [l + " ".repeat(gap) + r];
  return [l, " ".repeat(Math.max(0, width - r.length)) + r];
}

function builder(paper) {
  const width = PAPERS[paperOf(paper)].columns;
  const lines = [];
  const add = (text, style = {}) => lines.push({ text, ...style });
  return {
    width,
    lines,
    add,
    center: (text, style = {}) => add(text, { align: "center", ...style }),
    pair: (left, right, style = {}) => pair(left, right, width).forEach((t) => add(t, style)),
    rule: () => lines.push({ rule: true }),
    blank: () => add(""),
  };
}

function header(b, context, { copy, at }) {
  const [name, ...details] = receiptHeader(context);
  // The shop logo (step 29.6b), as bits sized to the paper; none means the header is as before.
  logoLine(context.receipt_logo_raster).forEach((line) => b.lines.push(line));
  if (copy) b.center(copyLine(at, (when) => receiptDate(when, context.timezone || undefined)), { bold: true });
  if (name) b.center(name, { bold: true, size: "large" });
  details.forEach((line) => b.center(line));
  if (context.branch_code || context.register_code) {
    b.center([context.branch_code, context.register_code].filter(Boolean).join(" - "));
  }
  b.blank();
}

/**
 * @param {object} sale  local sale record
 * @param {object} context  till context (business details, timezone, receipt_paper)
 * @param {{ copy?: boolean, at?: string, customerOwes?: string|null, drawer?: boolean }} [options]
 */
export function saleDocument(sale, context = {}, { copy = false, at = null, customerOwes = null, drawer = false } = {}) {
  const b = builder(context.receipt_paper);
  const money = (value) => formatMoney(value, sale.currency);
  const tenders = saleTenders(sale);
  header(b, context, { copy, at });
  b.pair("Receipt", sale.receipt_no);
  b.pair("Date", receiptDate(sale.created_at, context.timezone || undefined));
  b.rule();
  for (const line of sale.lines) {
    b.add(line.name);
    b.pair(`  ${formatQuantity(line.quantity)} x ${money(line.unit_price)}`, money(line.line_total));
    if (hasAmount(line.line_discount)) {
      b.pair(`  Discount ${discountLabel(line.discount, sale.currency)}`, `-${money(line.line_discount)}`);
    }
  }
  b.rule();
  if (hasAmount(sale.discount_total)) {
    b.pair("Subtotal", money(sale.subtotal));
    if (sale.sale_discount) {
      b.pair(`Sale discount ${discountLabel(sale.sale_discount, sale.currency)}`, `-${money(sale.sale_discount.amount)}`);
    }
    b.pair("You saved", money(sale.discount_total));
  }
  b.pair("Total", money(sale.total), { bold: true });
  for (const t of tenders) {
    const star = isRecordedTender(t) ? "*" : "";
    b.pair(`${PAYMENT_LABELS[t.method] ?? t.method}${star}`, money(t.amount));
    if (t.payment_attempt_id) b.add(confirmedLine(sale, t));
    else if (t.reference) b.add(`Ref ${t.reference}`);
  }
  b.pair("Change", money(sale.change ?? "0"), { bold: true }); // always, as on screen
  if (sale.customer_name) {
    b.blank();
    b.pair("Customer", sale.customer_name);
    if (customerOwes != null) {
      const owes = new Big(customerOwes);
      b.pair(owes.lt(0) ? "In credit" : "Now owes", money(owes.abs().toFixed()));
    }
  }
  if (tenders.some(isRecordedTender)) {
    b.blank();
    b.add("* Recorded by the cashier, not verified by this app.");
  }
  if (context.receipt_footer) {
    b.blank();
    b.center(context.receipt_footer);
  }
  return { paper: paperOf(context.receipt_paper), lines: b.lines, cut: true, drawer };
}

/** A refund receipt (void or return) for a network printer. */
export function refundDocument(reversal, context = {}, { copy = false, at = null, customerOwes = null } = {}) {
  const b = builder(context.receipt_paper);
  const money = (value) => formatMoney(value, reversal.currency);
  header(b, context, { copy, at });
  b.center(`${reversal.kind === "void" ? "VOID" : "RETURN"} - REFUND`, { bold: true });
  b.pair("Refund no.", reversal.receipt_no);
  b.pair("For receipt", reversal.sale_receipt_no);
  b.pair("Date", receiptDate(reversal.created_at, context.timezone || undefined));
  b.rule();
  for (const line of reversal.lines) {
    b.pair(`${line.name} x ${formatQuantity(line.quantity)}${line.restock ? "" : " (written off)"}`, money(line.amount));
  }
  b.rule();
  b.pair("Refunded", money(reversal.refund_total), { bold: true });
  for (const r of reversal.refunds) {
    const star = isRecordedMethod(r.method) && !r.payment_attempt_id ? "*" : "";
    b.pair(`${REFUND_LABELS[r.method] ?? r.method}${star}`, money(r.amount));
    if (r.payment_attempt_id) b.add(`Sent back through ${reversal.provider_name || "the payment provider"}`);
    if (r.reference) b.add(`Ref ${r.reference}`);
  }
  if (reversal.customer_name && customerOwes != null) {
    const owes = new Big(customerOwes);
    b.pair(`${reversal.customer_name} ${owes.lt(0) ? "in credit" : "now owes"}`, money(owes.abs().toFixed()));
  }
  b.blank();
  b.add(`Reason: ${reversal.reason}`);
  if (reversal.refunds.some((r) => isRecordedMethod(r.method) && !r.payment_attempt_id)) {
    b.add("* Recorded by the cashier, not verified by this app.");
  }
  return { paper: paperOf(context.receipt_paper), lines: b.lines, cut: true, drawer: false };
}

/**
 * The receipt printer's test page (doc 22 §5.7): business name, date, the paper's width as a
 * ruler, the characters the printer can print, and the cut.
 */
export function testDocument(context = {}, { now = new Date() } = {}) {
  const b = builder(context.receipt_paper);
  header(b, context, { copy: false });
  b.center("PRINTER TEST PAGE", { bold: true });
  b.center(receiptDate(now.toISOString(), context.timezone || undefined));
  b.blank();
  b.add(`Paper ${PAPERS[paperOf(context.receipt_paper)].label}`);
  b.add(`${b.width} characters per line:`);
  b.add("1234567890".repeat(Math.ceil(b.width / 10)).slice(0, b.width));
  b.rule();
  b.add("Normal text");
  b.add("Bold text", { bold: true });
  b.add("Large", { size: "large" });
  b.add("Left");
  b.center("Centre");
  b.add("Right", { align: "right" });
  b.add("ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz 0123456789 .,:;-+*/=%#@");
  b.rule();
  b.add("If the paper is cut below this line, the cutter works.");
  return { paper: paperOf(context.receipt_paper), lines: b.lines, cut: true, drawer: false };
}
