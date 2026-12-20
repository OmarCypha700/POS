import { accountNoticeText } from "@/features/payment-account/payment-account-logic";
import { licenceNotice } from "@/features/shell/licence-notice";

/**
 * In-app notifications, without a browser to test them in. Two kinds:
 *  - notices: facts the server tells this till about (the licence, a change to the payment
 *    account). They come from /me, so they come back every time unless cleared here.
 *  - events: things that happened in this session (a shift opened, a payment confirmed),
 *    kept in a short list for the bell.
 * Clearing is a choice made on this device and is remembered on it.
 */

export const MAX_EVENTS = 40;
export const DAY_MS = 24 * 60 * 60 * 1000;

/** The notices to show now, from the till's cached /me: [{id, tone, title, text, ttl}].
 * `ttl` is how long clearing one lasts (ms); without it, until the notice itself changes. */
export function noticeItems(context) {
  const items = [];
  const licence = licenceNotice(context?.licence, context?.permissions);
  if (licence) {
    items.push({
      id: `licence:${context.licence.state}:${context.licence.valid_until ?? ""}`,
      tone: licence.tone,
      title: "Licence",
      text: licence.text,
      ttl: DAY_MS, // asked again tomorrow: a lapsed licence should not be forgotten
    });
  }
  const account = context?.payment_account_notice;
  const text = accountNoticeText(account);
  if (text) {
    items.push({
      id: `payment_account:${account.at}`,
      tone: account.by_me ? "info" : "alert",
      title: "Payment account",
      text,
      ttl: null,
    });
  }
  const expiry = context?.expiry_notice;
  if (expiry) {
    const counted = (n) => (n === 1 ? "1 batch" : `${n} batches`);
    const parts = [];
    if (expiry.expired) parts.push(`${counted(expiry.expired)} expired`);
    if (expiry.soon) parts.push(`${counted(expiry.soon)} expiring within ${expiry.days} days`);
    items.push({
      id: `expiry:${expiry.expired}:${expiry.soon}`,
      tone: expiry.expired ? "alert" : "info",
      title: "Expiry dates",
      text: `${parts.join(", ")}. See Stock, Batches.`,
      ttl: DAY_MS, // asked again tomorrow while the stock is still there
    });
  }
  return items;
}

/** Whether a notice was cleared and the clearing still holds. `cleared` is {id: clearedAtMs}. */
export function isCleared(cleared, item, now = Date.now()) {
  const at = cleared?.[item.id];
  if (at === undefined) return false;
  return item.ttl ? now - at < item.ttl : true;
}

/** Forget clearings that no longer matter, so the stored list stays small. */
export function pruneCleared(cleared, liveIds, now = Date.now()) {
  const keep = {};
  for (const [id, at] of Object.entries(cleared ?? {})) {
    if (liveIds.includes(id) || now - at < 30 * DAY_MS) keep[id] = at;
  }
  return keep;
}

/** Add an event to the front of the list (newest first), keeping the most recent MAX_EVENTS. */
export function addEvent(events, event) {
  return [event, ...events].slice(0, MAX_EVENTS);
}

export function unreadCount(events, notices) {
  return events.filter((e) => !e.read).length + notices.length;
}

/** "just now", "5 min ago", "2 h ago", or the date. */
export function ago(at, now = Date.now()) {
  const minutes = Math.max(0, Math.floor((now - at) / 60000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  return new Date(at).toLocaleDateString();
}
