/**
 * The till side of asking a manager (step 4.2): no React here, so it is tested on its own.
 *
 * 1. ask(): the server says whether approval is needed at all (a supervisor or a small
 *    amount may not need it).
 * 2. Either a manager types their PIN on this till (approveWithPin), or they decide from
 *    their own device and the till waits (waitForDecision).
 * 3. The approved request's id goes with the action (refund, void…), which uses it once.
 */

export const PIN_PATTERN = /^\d{4,6}$/;
export const FINAL_STATUSES = ["approved", "declined", "cancelled", "expired", "used"];

/** A plain sentence for an approval error from the server. */
export function approvalErrorText(error) {
  switch (error?.code) {
    case "wrong_pin": {
      const left = error.body?.attempts_left;
      return left ? `Wrong PIN. ${left} ${left === 1 ? "try" : "tries"} left.` : "Wrong PIN.";
    }
    case "pin_locked":
      return error.message || "Too many wrong PINs. The PIN is locked for 15 minutes.";
    case "pin_not_set":
      return error.message || "This manager has not set an approval PIN yet (Settings → Approval PIN).";
    case "approval_expired":
      return "The request ran out of time. Ask again.";
    case "approver_not_allowed":
      return "This person may not approve this here.";
    case "network_error":
      return "Approvals need a connection. Try again when online.";
    default:
      return error?.message || "Something went wrong. Please try again.";
  }
}

/**
 * Ask the server again until the request is decided, cancelled or expired.
 * @param {{ get: (id: string) => Promise<object> }} api
 * @returns {Promise<object>} the request in its final state
 */
export async function waitForDecision(api, id, { intervalMs = 3000, signal, sleep } = {}) {
  const pause =
    sleep ??
    ((ms) =>
      new Promise((resolve, reject) => {
        const timer = setTimeout(resolve, ms);
        signal?.addEventListener?.("abort", () => {
          clearTimeout(timer);
          reject(new DOMException("Stopped waiting", "AbortError"));
        });
      }));
  for (;;) {
    if (signal?.aborted) throw new DOMException("Stopped waiting", "AbortError");
    let request = null;
    try {
      request = await api.get(id);
    } catch (error) {
      if (error?.status !== 0) throw error; // a dropped connection: keep waiting
    }
    if (request && FINAL_STATUSES.includes(request.status)) return request;
    await pause(intervalMs);
  }
}

/** Approvers to offer on the till: those with a PIN first, then by name. */
export function sortApprovers(approvers) {
  return [...approvers].sort(
    (a, b) => Number(b.has_pin) - Number(a.has_pin) || a.name.localeCompare(b.name),
  );
}
