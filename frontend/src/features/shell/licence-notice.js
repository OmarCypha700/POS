/**
 * Step 8.4 (ADR-057): what owners and managers are told about the licence. A licence never
 * stops a sale; the notice says so, so nobody stops trading in a panic.
 */

/** Who sees the notice: those who can see the plan (owners and managers). */
export const LICENCE_NOTICE_PERMISSION = "subscriptions.subscription.view";

function day(iso, locale) {
  return new Date(iso).toLocaleDateString(locale, { day: "numeric", month: "long", year: "numeric" });
}

/**
 * The notice for `licence` ({state, valid_until, grace_until} from /me), or null when there
 * is nothing to say or this person doesn't see it.
 */
export function licenceNotice(licence, permissions, locale) {
  if (!licence || !Array.isArray(permissions) || !permissions.includes(LICENCE_NOTICE_PERMISSION)) {
    return null;
  }
  const renew = "Contact Alfa Calix to renew.";
  switch (licence.state) {
    case "grace":
      return {
        tone: "warning",
        text:
          `Your licence ran out on ${day(licence.valid_until, locale)}. Everything works as normal until ` +
          `${day(licence.grace_until, locale)}; after that, adding staff, branches and tills pauses. ` +
          `Selling never stops. ${renew}`,
      };
    case "admin_paused":
      return {
        tone: "alert",
        text:
          "Your licence has run out, so adding staff, branches and tills is paused. Selling, refunds, " +
          `shifts, reports and exports work as normal. ${renew}`,
      };
    case "missing":
      return {
        tone: "alert",
        text:
          "No licence is installed on this server, so adding staff, branches and tills is paused. " +
          `Selling works as normal. ${renew}`,
      };
    default:
      return null;
  }
}
