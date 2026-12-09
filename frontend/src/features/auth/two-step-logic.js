/** Pure helpers for two-step sign-in (step 5.5). */

/**
 * Two-step sign-in is paused (6 Dec 2026, product owner): its Settings cards are hidden. The
 * server has its own switch (ENABLED in backend/apps/accounts/two_step.py); turn both on
 * together.
 */
export const FEATURE_TWO_STEP = false;

/** What the person typed, without spaces or dashes ("123 456" → "123456"). */
export function cleanCode(code) {
  return String(code ?? "").replace(/[\s-]/g, "");
}

/** A 6-digit code from the authenticator app (anything else is taken as a recovery code). */
export function isAppCode(code) {
  return /^\d{6}$/.test(cleanCode(code));
}

/** Why the code cannot be sent yet, or "" when it can. */
export function codeProblem(code, { appOnly = false } = {}) {
  const clean = cleanCode(code);
  if (!clean) return "Type the 6-digit code from the app.";
  if (/^\d+$/.test(clean) && clean.length !== 6) return "The code from the app has 6 digits.";
  if (appOnly && !isAppCode(clean)) return "Type the 6-digit code from the app.";
  if (!/^\d+$/.test(clean) && clean.length !== 10) {
    return "A recovery code has 10 letters and numbers, like abcde-23456.";
  }
  return "";
}

/** The key in groups of four, easier to type into the app by hand. */
export function keyGroups(secret) {
  return (String(secret ?? "").match(/.{1,4}/g) ?? []).join(" ");
}

/** The recovery codes as a text file to save or print. */
export function recoveryCodesText(codes, { business = "", account = "", made = new Date() } = {}) {
  const day = made.toISOString().slice(0, 10);
  return [
    `Alfa Calix POS: recovery codes for two-step sign-in${business ? ` (${business})` : ""}`,
    account ? `Account: ${account}` : null,
    `Made: ${day}`,
    "",
    "Each code works once, instead of the code from the app. Keep them somewhere safe,",
    "away from your phone. Making new codes stops these from working.",
    "",
    ...codes.map((code, i) => `${String(i + 1).padStart(2, " ")}. ${code}`),
    "",
  ]
    .filter((line) => line !== null)
    .join("\n");
}

/** Plain words for the permissions that make someone need two-step sign-in. */
export const REQUIRED_FOR_LABELS = {
  "access_control.member.edit": "manage staff",
  "access_control.role.edit": "edit roles",
  "approvals.policy.manage": "change approval rules",
  "migration.data.export": "download all the business's data",
  "organisations.organisation.edit": "edit business settings",
};

/** "manage staff, edit roles and change approval rules" */
export function requiredForText(codes) {
  const words = (codes ?? []).map((code) => REQUIRED_FOR_LABELS[code] ?? code);
  if (words.length <= 1) return words.join("");
  return `${words.slice(0, -1).join(", ")} or ${words.at(-1)}`;
}
