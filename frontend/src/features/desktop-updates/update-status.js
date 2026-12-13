/**
 * What the till says about a desktop update (step 8.8, ADR-059). The desktop app reports
 * { state: off|idle|checking|downloading|ready, version, problem }; only a ready update is
 * shown, because the till must never interrupt a sale.
 */
export const POLL_MS = 60 * 1000;

export function updateNotice(status) {
  if (status?.state !== "ready") return null;
  const version = typeof status.version === "string" && /^\d+\.\d+\.\d+$/.test(status.version) ? status.version : null;
  return {
    text: `Update ready${version ? ` (version ${version})` : ""}: restart when convenient. Finish the open sale first.`,
    action: "Restart to update",
  };
}
