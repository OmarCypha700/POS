/** Words and checks for batches and expiry dates (doc 30). */

export const EXPIRY_FILTERS = [
  { key: "all", label: "All batches", query: "" },
  { key: "expired", label: "Expired", query: "expired=true" },
  { key: "30", label: "Within 30 days", query: "within=30" },
  { key: "60", label: "Within 60 days", query: "within=60" },
  { key: "90", label: "Within 90 days", query: "within=90" },
];

/** "2027-03-31" shown in the reader's own way, without a time zone moving the day. */
export function expiryText(iso) {
  const [year, month, day] = iso.split("-").map(Number);
  return new Date(year, month - 1, day).toLocaleDateString(undefined, { dateStyle: "medium" });
}

/** How urgent a batch is: `days` below zero means it has expired, 0 that today is the last. */
export function expiryStatus(days, soonDays = 90) {
  if (days < 0) return { tone: "expired", text: "Expired" };
  if (days === 0) return { tone: "soon", text: "Last day today" };
  const text = days === 1 ? "1 day left" : `${days} days left`;
  return { tone: days <= soonDays ? "soon" : "fine", text };
}

/** What happened to a batch, in the words of the recall list. */
export const MOVEMENT_TEXT = {
  receipt: "Delivered",
  sale: "Sold",
  return: "Returned",
  write_off: "Written off",
  transfer_out: "Sent to a branch",
  transfer_in: "Arrived from a branch",
  stocktake: "Stocktake",
  batch_assigned: "Counted into the batch",
  adjustment: "Recount",
  damaged: "Damaged",
  expired: "Expired",
  theft: "Theft or loss",
  found: "Found",
  correction: "Correction",
  opening: "Opening stock",
};

/** Why stock with no batch is listed: below zero means it left without a batch being named. */
export function unbatchedText(value) {
  const number = Number(value);
  return number > 0 ? `${number} with no batch` : `${-number} sold or moved without a batch`;
}
