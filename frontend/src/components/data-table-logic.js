/** Sorting, paging and action layout for the shared data table. */

/** Rows ordered by `value(row)`; blanks always last; numbers as numbers, text by locale. */
export function sortRows(rows, value, direction = "asc") {
  const blank = (v) => v === null || v === undefined || v === "";
  const sign = direction === "desc" ? -1 : 1;
  return [...rows].sort((a, b) => {
    const x = value(a);
    const y = value(b);
    if (blank(x) || blank(y)) return Number(blank(x)) - Number(blank(y));
    if (typeof x === "number" && typeof y === "number") return sign * (x - y);
    return sign * String(x).localeCompare(String(y), undefined, { numeric: true, sensitivity: "base" });
  });
}

/** The rows of one page. A page past the end (the list got shorter) shows the last one. */
export function pageOf(rows, page, pageSize) {
  if (!pageSize || rows.length <= pageSize) return { rows, page: 0, pages: 1, from: 1, to: rows.length };
  const pages = Math.ceil(rows.length / pageSize);
  const current = Math.min(Math.max(page, 0), pages - 1);
  const start = current * pageSize;
  const shown = rows.slice(start, start + pageSize);
  return { rows: shown, page: current, pages, from: start + 1, to: start + shown.length };
}

/** Up to three actions sit on the row; with more, two do and the rest go under "More". */
export function splitActions(actions) {
  const usable = actions.filter(Boolean);
  if (usable.length <= 3) return { inline: usable, more: [] };
  return { inline: usable.slice(0, 2), more: usable.slice(2) };
}
