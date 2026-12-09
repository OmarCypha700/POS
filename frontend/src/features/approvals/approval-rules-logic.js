/** Pure helpers for the Approval rules screen (step 5.2), tested without a browser. */

export const UNITS = [
  ["days", 24 * 60],
  ["hours", 60],
  ["minutes", 1],
];

/** A number of minutes in the largest whole unit: { value, unit }. */
export function splitMinutes(minutes) {
  const n = Number(minutes);
  for (const [unit, size] of UNITS) {
    if (n >= size && n % size === 0) return { value: String(n / size), unit };
  }
  return { value: String(n), unit: "minutes" };
}

/** Minutes in words: "10 minutes", "1 hour", "7 days". */
export function minutesText(minutes) {
  const { value, unit } = splitMinutes(minutes);
  return `${value} ${value === "1" ? unit.slice(0, -1) : unit}`;
}

const MAX_MINUTES = 30 * 24 * 60;

/** A waiting time typed as a number and a unit: { minutes } or { error }. */
export function toMinutes(value, unit) {
  const text = String(value ?? "").trim();
  if (!/^\d+$/.test(text)) return { error: "Type a whole number." };
  const size = UNITS.find(([u]) => u === unit)?.[1];
  if (!size) return { error: "Choose minutes, hours or days." };
  const minutes = Number(text) * size;
  if (minutes < 1 || minutes > MAX_MINUTES) return { error: "From 1 minute to 30 days." };
  return { minutes };
}

/** What the rule means, in one sentence, for the people reading the screen. */
export function ruleSentence(rule, currency) {
  if (!rule.is_active) return `${rule.label}: never need approval.`;
  const amount = Number(rule.threshold_amount ?? 0);
  switch (rule.action) {
    case "sales.refund":
      return amount > 0
        ? `Refunds above ${currency} ${amount.toFixed(2)} need approval.`
        : "Every refund needs approval.";
    case "sales.void": {
      const base = amount > 0 ? `Voids above ${currency} ${amount.toFixed(2)} need approval` : "Every void needs approval";
      return rule.grace_minutes
        ? `${base}, except a cashier voiding their own sale within ${rule.grace_minutes} minutes.`
        : `${base}.`;
    }
    case "sales.discount":
      return "A discount above the role's own limit needs approval.";
    case "inventory.stocktake": {
      const parts = [`worth more than ${currency} ${amount.toFixed(2)} at cost`];
      if (rule.threshold_percent != null) parts.push(`more than ${Number(rule.threshold_percent)}% of counted items differ`);
      return `A stocktake needs approval when the differences are ${parts.join(", or ")}.`;
    }
    case "pricing.price_change":
      return "Prices from the pricing assistant always need approval by someone other than who ran it.";
    default:
      return `${rule.label} need approval.`;
  }
}

/** The changes a rule's form sends: only what differs from the rule as saved. */
export function ruleChanges(rule, form) {
  const changes = {};
  if (form.is_active !== undefined && form.is_active !== rule.is_active) changes.is_active = form.is_active;
  if (rule.threshold_amount !== null && form.threshold !== undefined) {
    const value = form.threshold === "" ? "0" : form.threshold;
    if (Number(value) !== Number(rule.threshold_amount)) changes.threshold_amount = value;
  }
  if (rule.has_percent && form.percent !== undefined) {
    const value = form.percent === "" ? null : form.percent;
    const was = rule.threshold_percent == null ? null : Number(rule.threshold_percent);
    if ((value === null ? null : Number(value)) !== was) changes.threshold_percent = value;
  }
  if (rule.has_grace && form.grace !== undefined) {
    const value = form.grace === "" ? 0 : Number(form.grace);
    if (value !== rule.grace_minutes) changes.grace_minutes = value;
  }
  if (rule.offline_possible && form.allow_offline !== undefined && form.allow_offline !== rule.allow_offline) changes.allow_offline = form.allow_offline;
  for (const key of ["pending_minutes", "approved_minutes"]) {
    if (form[key] !== undefined && form[key] !== rule[key]) {
      changes[key] = form[key] === rule[`${key}_default`] ? null : form[key];
    }
  }
  return changes;
}
