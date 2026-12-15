/** Logic for the owner's payment-account page (step 6.3). Pure: tested without a browser. */

export const MODE_LABELS = { test: "Test (no real money)", live: "Live" };
export const STATUS_LABELS = { active: "Taking payments", disabled: "Turned off" };

/**
 * The full webhook address to paste into the provider's dashboard. The API gives only the
 * path; the server's address is the API's own (or this page's, when served together).
 */
export function webhookUrl(path, apiBase, pageOrigin) {
  if (!path) return "";
  const base = (apiBase || pageOrigin || "").replace(/\/$/, "");
  return `${base}${path}`;
}

/** Whether the provider can reach the address: it must be public https, not this PC. */
export function webhookWarning(url) {
  if (!url) return "";
  let host = "";
  try {
    const parsed = new URL(url);
    host = parsed.hostname;
    if (parsed.protocol !== "https:") {
      return "Providers send webhooks only to an https address. Until the server has one, payments are confirmed by the server's own check alone.";
    }
  } catch {
    return "";
  }
  if (host === "localhost" || host === "127.0.0.1" || host.endsWith(".local") || /^(10|192\.168)\./.test(host)) {
    return "This address is only reachable on this network, so the provider cannot send webhooks to it. Payments are confirmed by the server's own check alone.";
  }
  return "";
}

/** The keys to send, trimmed; empty optional keys are left out. */
export function keysBody(fields, values) {
  const credentials = {};
  for (const field of fields) {
    const value = (values[field.name] ?? "").trim();
    if (!value) {
      if (field.required) return { problem: `Enter the ${field.label.toLowerCase()}.` };
      continue;
    }
    credentials[field.name] = value;
  }
  return { credentials };
}

/** Providers and modes not yet connected (one account per provider and mode). */
export function choicesLeft(providers, accounts) {
  const taken = new Set((accounts ?? []).map((a) => `${a.provider}:${a.mode}`));
  return (providers ?? [])
    .map((p) => ({ ...p, modes: p.modes.filter((m) => !taken.has(`${p.code}:${m}`)) }))
    .filter((p) => p.modes.length > 0);
}

/** The owner's notice about a recent change to the payment account, or null. */
export function accountNoticeText(notice) {
  if (!notice) return null;
  const when = new Date(notice.at).toLocaleString();
  const who = notice.by_me ? "You" : notice.by || "Someone";
  const did = {
    connected: "connected a payment account",
    keys_replaced: "replaced the payment account's keys",
  }[notice.what] ?? "changed the payment account";
  const tail = notice.by_me
    ? ""
    : " If this was not expected, open Payment account, turn it off, and change your password.";
  return `${who} ${did} on ${when}.${tail}`;
}

/** One line on the last key check. */
export function checkLine(account) {
  if (account.last_check_ok == null) return "Not checked yet.";
  return account.last_check_ok
    ? `Keys work: ${account.last_check_message}`
    : `Keys did not work: ${account.last_check_message}`;
}
