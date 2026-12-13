/** Sentences for the move report (step 9.6). The figures come ready from the server. */

export function verdict(report) {
  if (!report.passed) return "This move did not pass.";
  if (report.differences.length > 0)
    return "Money and stock match. The other differences are explained below.";
  return "Everything matches.";
}

export function approval(explanation) {
  if (!explanation) return "Not explained.";
  const { reason, staff, owner, owner_approved_on: on } = explanation;
  return `${reason} Approved by ${staff} (Alfa Calix) and ${owner} on ${on}.`;
}

/** What happened after the check, when the business was opened on the new server. */
export function handoverText(handover) {
  const { held_added: added, held_refused: refused, sales_after: sales } = handover;
  const parts = [];
  if (added) parts.push(`${added} ${added === 1 ? "record" : "records"} sent by tills during the move ${added === 1 ? "was" : "were"} added after the check`);
  if (refused) parts.push(`${refused} ${refused === 1 ? "was" : "were"} refused and ${refused === 1 ? "waits" : "wait"} under Needs attention`);
  const after = `Sales when it opened: ${sales.count}, ${Number(sales.total).toFixed(2)}.`;
  if (parts.length === 0) return `Tills sent nothing during the move. ${after}`;
  return `${parts.join("; ")}. ${after}`;
}

export function when(iso) {
  return new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}
