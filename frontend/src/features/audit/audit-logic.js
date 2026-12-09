/** Pure helpers for the Audit log (step 5.3), tested without a browser. */

const FILTER_KEYS = ["from", "to", "area", "actor", "branch", "target_type", "target_id", "label"];

/** The filters a link or the address bar carries: /audit/?target_type=sale&target_id=…&label=… */
export function filtersFromSearch(search) {
  const params = new URLSearchParams(search);
  const filters = {};
  for (const key of FILTER_KEYS) {
    const value = params.get(key);
    if (value) filters[key] = value;
  }
  return filters;
}

/** A link to someone's or something's audit trail. `targetId` may list several (a product
 * and its sizes). `label` says on the page what is being followed. */
export function trailHref({ targetType, targetId, actor, label }) {
  const params = new URLSearchParams();
  const list = (v) => (Array.isArray(v) ? [...new Set(v.filter(Boolean))].join(",") : v);
  if (targetType) params.set("target_type", list(targetType));
  if (targetId) params.set("target_id", list(targetId));
  if (actor) params.set("actor", actor);
  if (label) params.set("label", label);
  return `/audit/?${params.toString()}`;
}

/** A local calendar day's start or end as an instant, so "5 December" means this device's
 * 5 December. Returns "" for no date. */
export function dayBound(day, end) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day ?? "")) return "";
  return new Date(`${day}T${end ? "23:59:59.999" : "00:00:00"}`).toISOString();
}

/** The query the server is asked: only filters that are set; dates as instants. */
export function auditQuery(filters, pageSize = 50) {
  const params = new URLSearchParams();
  if (filters.from) params.set("from", dayBound(filters.from, false));
  if (filters.to) params.set("to", dayBound(filters.to, true));
  for (const key of ["area", "actor", "branch", "target_type", "target_id"]) {
    if (filters[key]) params.set(key, filters[key]);
  }
  params.set("page_size", String(pageSize));
  return params.toString();
}

/** Events in days, newest first as the server sends them: [{ day, events }]. */
export function groupByDay(events, locale = undefined) {
  const days = [];
  for (const event of events) {
    const day = new Date(event.occurred_at).toLocaleDateString(locale, {
      weekday: "long",
      day: "numeric",
      month: "long",
      year: "numeric",
    });
    const last = days[days.length - 1];
    if (last?.day === day) last.events.push(event);
    else days.push({ day, events: [event] });
  }
  return days;
}

/** One change in words: "Name: Main branch → Accra", "Price: GHS 8.00" (new), "Name: was X"
 * (removed), "Permission added: Edit customer details". */
export function changeLine(change) {
  if (change.before === null || change.before === undefined) return `${change.label}: ${change.after}`;
  if (change.after === null || change.after === undefined) return `${change.label}: was ${change.before}`;
  return `${change.label}: ${change.before} → ${change.after}`;
}

/** What the page title says is being followed. */
export function followingText(filters, names = {}) {
  if (filters.label) return filters.label;
  if (filters.actor) return `What ${names.people?.[filters.actor] ?? "this person"} did`;
  if (filters.target_type) return "One record";
  return null;
}

/** A local date as YYYY-MM-DD. */
export function isoDay(date) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** What is wrong with a download period, or "" (step 5.4: up to a year at a time). */
export function downloadPeriodProblem(from, to) {
  if (!dayBound(from, false) || !dayBound(to, true)) return "Choose the first and last day.";
  if (to < from) return "The last day is before the first.";
  const days = (new Date(`${to}T00:00:00`) - new Date(`${from}T00:00:00`)) / 86_400_000;
  if (days > 365) return "Download at most a year at a time.";
  return "";
}

/** The export's query: whole local days as instants. */
export function exportQuery(from, to) {
  return new URLSearchParams({ from: dayBound(from, false), to: dayBound(to, true) }).toString();
}
