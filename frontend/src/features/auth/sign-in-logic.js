/** Pure helpers for signing in. */

/** Step 5.6: after 10 wrong passwords in a row the account waits 15 minutes. */
export function pausedMessage(until, now = new Date()) {
  const end = until ? new Date(until) : null;
  if (!end || Number.isNaN(end.getTime()) || end <= now) {
    return "Too many wrong passwords. Wait a few minutes and try again, or ask the owner or a manager.";
  }
  const time = end.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return `Too many wrong passwords, so this account is paused until ${time}. The owner or a manager can let you in sooner from Staff.`;
}

/** Where to go once signed in: a first password is replaced before anything else, then
 * two-step is set up if the business requires it. */
export function afterSignIn(data) {
  if (data?.password_change_required) return "/change-password/";
  return data?.two_step_setup_required ? "/two-step-setup/" : "/checkout/";
}
