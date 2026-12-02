/**
 * Calendar days in the business's timezone (doc 13 D10), without a date library.
 * Must agree with backend/apps/reporting/services.py `day_bounds`.
 */

export const DEFAULT_TIME_ZONE = "Africa/Accra";

const formatters = new Map();
function formatter(timeZone) {
  if (!formatters.has(timeZone)) {
    formatters.set(
      timeZone,
      new Intl.DateTimeFormat("en-US", {
        timeZone,
        hourCycle: "h23",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      }),
    );
  }
  return formatters.get(timeZone);
}

function wallClock(ms, timeZone) {
  const parts = Object.fromEntries(
    formatter(timeZone)
      .formatToParts(new Date(ms))
      .map((p) => [p.type, p.value]),
  );
  return {
    year: Number(parts.year),
    month: Number(parts.month),
    day: Number(parts.day),
    hour: Number(parts.hour),
    minute: Number(parts.minute),
    second: Number(parts.second),
  };
}

/** Milliseconds the zone is ahead of UTC at instant `ms`. */
function offsetAt(ms, timeZone) {
  const w = wallClock(ms, timeZone);
  const asUtc = Date.UTC(w.year, w.month - 1, w.day, w.hour, w.minute, w.second);
  return asUtc - Math.floor(ms / 1000) * 1000;
}

/** The instant of local midnight starting `date` ("YYYY-MM-DD") in the zone. */
function localMidnight(date, timeZone) {
  const [y, m, d] = date.split("-").map(Number);
  const guess = Date.UTC(y, m - 1, d);
  let ms = guess - offsetAt(guess, timeZone);
  ms = guess - offsetAt(ms, timeZone); // second pass settles a DST change near midnight
  return ms;
}

/** "YYYY-MM-DD" of the instant in the zone. */
export function businessDate(at = new Date(), timeZone = DEFAULT_TIME_ZONE) {
  const w = wallClock(at instanceof Date ? at.getTime() : at, timeZone);
  return `${w.year}-${String(w.month).padStart(2, "0")}-${String(w.day).padStart(2, "0")}`;
}

/** The day after "YYYY-MM-DD" (or `delta` days away). */
export function addDays(date, delta = 1) {
  const [y, m, d] = date.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + delta)).toISOString().slice(0, 10);
}

/** [from, to) of the business day as ISO instants (UTC). */
export function dayBounds(date, timeZone = DEFAULT_TIME_ZONE) {
  return {
    from: new Date(localMidnight(date, timeZone)).toISOString(),
    to: new Date(localMidnight(addDays(date), timeZone)).toISOString(),
  };
}
