import { formatMoney, parseAmount } from "@/domain/money";

/**
 * Payment fee schedules (step 6.6, doc 21 §5.6), tested without a browser. The business enters
 * what it pays, with where and when it checked; we supply no rates. The server checks
 * everything again and does all the fee arithmetic.
 */
export const METHOD_LABELS = { cash: "Cash", momo: "Mobile money", card: "Card", bank_transfer: "Bank transfer" };

const PERCENT = /^\d{1,2}(\.\d{1,4})?$/;

/** "1.5" → 15000 (ten-thousandths of a percent), or null if it is not a rate under 100 %. */
export function parsePercent(input) {
  const text = String(input ?? "").trim();
  if (!PERCENT.test(text)) return null;
  const [whole, part = ""] = text.split(".");
  return Number(whole) * 10000 + Number(part.padEnd(4, "0"));
}

/** The body to send for a new schedule, or the first problem with the form. */
export function scheduleBody(form, currency, today) {
  if (!form.method) return { problem: "Choose the way of paying." };
  if (parsePercent(form.rate) === null) return { problem: "Enter the rate as a percentage under 100, e.g. 1.5." };
  const money = {};
  for (const [key, label] of [
    ["fixed", "fixed amount"],
    ["cap", "most charged"],
    ["minimum", "least charged"],
  ]) {
    const text = String(form[key] ?? "").trim();
    if (!text) {
      money[key] = null;
      continue;
    }
    const value = parseAmount(text, currency);
    if (value === null) return { problem: `The ${label} is not an amount.` };
    money[key] = value;
  }
  if (!form.from) return { problem: "Choose the first day these fees apply." };
  if (form.to && form.to < form.from) return { problem: "The last day cannot be before the first day." };
  if (!String(form.source ?? "").trim()) return { problem: "Say where you checked these fees." };
  if (!form.checkedOn) return { problem: "Choose the day you checked them." };
  if (form.checkedOn > today) return { problem: "The day you checked cannot be in the future." };
  return {
    body: {
      provider: form.provider ?? "",
      method: form.method,
      rate_percent: String(form.rate).trim(),
      fixed: money.fixed,
      cap: money.cap,
      minimum: money.minimum,
      effective_from: form.from,
      effective_to: form.to || null,
      source: form.source.trim(),
      checked_on: form.checkedOn,
      note: String(form.note ?? "").trim(),
    },
  };
}

function trimRate(rate) {
  return String(rate).replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "");
}

/** "2 % + GHS 0.50, at least GHS 0.10, at most GHS 5.00". */
export function describeSchedule(s, currency) {
  const parts = [`${trimRate(s.rate_percent)} %`];
  if (Number(s.fixed)) parts[0] += ` + ${formatMoney(s.fixed, currency)}`;
  if (s.minimum !== null && s.minimum !== undefined) parts.push(`at least ${formatMoney(s.minimum, currency)}`);
  if (s.cap !== null && s.cap !== undefined) parts.push(`at most ${formatMoney(s.cap, currency)}`);
  return parts.join(", ");
}

export function wayLabel(s, ways = []) {
  const method = METHOD_LABELS[s.method] ?? s.method;
  if (!s.provider) return s.method === "cash" ? method : `${method} (recorded at the till)`;
  const way = ways.find((w) => w.provider === s.provider);
  return `${method} through ${way?.name ?? s.provider}`;
}

/** "current", "ended" or "later", on the business's today. */
export function scheduleState(s, today) {
  if (s.effective_from > today) return "later";
  if (s.effective_to && s.effective_to < today) return "ended";
  return "current";
}

/** The body for a typed-mix estimate, or the first problem. Shares must add up to 100. */
/** A share of a payment mix in ten-thousandths of a percent, 0 to 100 % ("100" is allowed). */
export function parseShare(input) {
  const text = String(input ?? "").trim();
  if (text === "100" || /^100\.0{1,4}$/.test(text)) return 1000000;
  return parsePercent(text);
}

export function estimateBody(amountText, parts, currency) {
  const amount = parseAmount(amountText, currency);
  if (amount === null) return { problem: "Enter the amount of a sale." };
  if (!parts.length) return { problem: "Add at least one way of paying." };
  let total = 0;
  for (const part of parts) {
    const share = parseShare(part.share);
    if (share === null) return { problem: "Each share is a percentage, e.g. 40." };
    total += share;
  }
  if (total !== 1000000) return { problem: "The shares must add up to 100 %." };
  return {
    body: {
      amount,
      mix: parts.map((p) => ({ schedule: p.schedule || null, share_percent: String(p.share).trim() })),
    },
  };
}
