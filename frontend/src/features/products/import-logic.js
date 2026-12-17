/** One sentence on what an import will do, from a clean check report. */
export function importSummary(report) {
  const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const parts = [];
  if (report.created) parts.push(`add ${plural(report.created, "new product")}`);
  if (report.updated) parts.push(`change ${plural(report.updated, "existing product")}`);
  if (report.unchanged) parts.push(`leave ${plural(report.unchanged, "product")} as they are`);
  let text = parts.length ? parts.join(", ") : "change nothing";
  text = text[0].toUpperCase() + text.slice(1);
  if (report.new_categories.length) text += `; new categories: ${report.new_categories.join(", ")}`;
  if (report.with_opening_stock) text += `; opening stock for ${report.with_opening_stock}`;
  return `${text}.`;
}

/** The label of the confirm button. */
export function importButtonLabel(report) {
  const n = report.created + report.updated;
  if (!n) return "Nothing to import";
  return report.updated && report.created ? `Add ${report.created} and change ${report.updated}`
    : report.updated ? `Change ${report.updated} products` : `Add ${report.created} products`;
}

/** What an import did, in the past tense. */
export function importDone(report) {
  const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const parts = [];
  if (report.created) parts.push(`added ${plural(report.created, "new product")}`);
  if (report.updated) parts.push(`changed ${plural(report.updated, "existing product")}`);
  const text = parts.length ? parts.join(" and ") : "changed nothing";
  return `${text[0].toUpperCase()}${text.slice(1)}.`;
}
