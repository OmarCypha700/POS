/**
 * The pricing assistant (step 6.7, doc 21 §5.7), tested without a browser. The server does
 * all the arithmetic and keeps every run; these helpers build what is sent and decide which
 * buttons to show. Planning, not a surcharge: one price for every way of paying.
 */
export const STRATEGIES = [
  {
    value: "keep_profit",
    label: "Keep the profit amount",
    help: "What you make on each item now stays the same after the expected payment fees.",
  },
  {
    value: "keep_margin",
    label: "Keep the margin %",
    help: "Each item keeps its margin % (or the target you type) after the expected payment fees.",
  },
  { value: "change_percent", label: "Change by a %", help: "Your own change, the same % on every item." },
];
export const ROUNDINGS = ["0.01", "0.05", "0.10", "0.50", "1.00"];
export const RUN_STATUS = {
  ready: "Ready to look at",
  waiting_approval: "Waiting for approval",
  applied: "Applied",
  declined: "Declined",
};
export const LINE_STATUS = { change: "New price", same: "No change", left_out: "Left out" };

const PERCENT = /^-?\d{1,3}(\.\d{1,2})?$/;

/** Hundredths of a percent ("12.5" → 1250), or null. */
function hundredths(text) {
  const value = String(text ?? "").trim();
  if (!PERCENT.test(value)) return null;
  return Math.round(Number(value) * 100);
}

/** The payment mix the screen starts from: real sales over the last days, or all cash. */
export function mixRows(found) {
  if (!found?.lines?.length) return [{ key: "cash", label: "Cash", schedule: null, share: "100" }];
  return found.lines.map((l) => ({
    key: `${l.provider}:${l.method}`,
    label: l.label,
    schedule: l.schedule,
    share: String(Number(l.share_percent)),
  }));
}

/** The body for a new run, or the first problem with the form. */
export function runBody(form, rows) {
  const body = { strategy: form.strategy, rounding: form.rounding, mix_source: form.mixSource ?? "" };
  if (form.scope === "all") body.all_products = true;
  else if (!form.categories?.length) return { problem: "Choose at least one category, or all products." };
  else body.category_ids = form.categories;
  if (form.strategy === "change_percent") {
    const n = hundredths(form.change);
    if (n === null || n < -9000 || n === 0) return { problem: "Type the % change, e.g. 5 or -3." };
    body.change_percent = String(form.change).trim();
  }
  for (const [key, field, label, max] of [
    ["target", "target_margin_percent", "target margin", 9500],
    ["minMargin", "min_margin_percent", "minimum margin", 9500],
    ["maxIncrease", "max_increase_percent", "largest increase", 100000],
  ]) {
    const text = String(form[key] ?? "").trim();
    if (!text) continue;
    if (key === "target" && form.strategy !== "keep_margin") continue;
    const n = hundredths(text);
    if (n === null || n < 0 || n > max) return { problem: `The ${label} is not a % we can use.` };
    body[field] = text;
  }
  let total = 0;
  const mix = [];
  for (const row of rows) {
    const n = hundredths(row.share);
    if (n === null || n < 0) return { problem: `The share for ${row.label} is not a %.` };
    total += n;
    if (n > 0) mix.push({ schedule: row.schedule || null, share_percent: String(row.share).trim(), label: row.label });
  }
  if (total !== 10000) return { problem: "The shares of the payment mix must add up to 100 %." };
  body.mix = mix;
  return { body };
}

/** The suggested changes, all chosen to start with. */
export function changeIds(run) {
  return (run?.lines ?? []).filter((l) => l.status === "change").map((l) => l.id);
}

/** Which buttons this person gets for a run. */
export function runActions(run, { permissions = [], membershipId } = {}) {
  const runs = permissions.includes("pricing.recommendation.run");
  const approves = permissions.includes("pricing.price_change.approve");
  const own = run.ran_by === membershipId;
  const actions = [];
  if (run.status === "ready" && runs && run.counts?.change > 0) actions.push("ask");
  if (run.status === "waiting_approval") {
    if (approves && !own) actions.push("approve", "decline");
    if (runs) actions.push("apply", "withdraw");
  }
  return actions;
}

/** "29.00 % → 30.37 %", or "" when there is no cost to work from. */
export function marginText(line) {
  if (line.margin_before == null) return "";
  const before = `${Number(line.margin_before).toFixed(2)} %`;
  return line.margin_after == null ? before : `${before} → ${Number(line.margin_after).toFixed(2)} %`;
}
