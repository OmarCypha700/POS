/** Pure helpers for the Staff screen (kept apart so they are tested without a browser). */

export const ROLE_ORDER = [
  "cashier",
  "supervisor",
  "stock_clerk",
  "inventory_manager",
  "branch_manager",
  "general_manager",
  "accountant",
  "auditor",
  "business_owner",
];

export const STATUS_TEXT = { active: "Active", suspended: "Access turned off", removed: "Removed" };

/** Roles in the order a shop thinks of them: cashier first, owner last; own roles after. */
export function sortRoles(roles) {
  const rank = (r) => {
    const i = ROLE_ORDER.indexOf(r.template_code);
    return i === -1 ? ROLE_ORDER.length - 1.5 : i; // custom roles just before the owner
  };
  return [...roles].sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
}

/** True when the member has the owner role. Only an owner may change an owner (the server
 * says so too); others see the owner's card without the Change button. */
export function isOwner(member, roles) {
  const ownerRoles = new Set(roles.filter((r) => r.template_code === "business_owner").map((r) => r.id));
  return member.assignments.some((a) => ownerRoles.has(a.role));
}

/** Where a role applies, in words. */
export function scopeText(assignment, branches = [], registers = []) {
  const names = (list, ids) =>
    (ids ?? []).map((id) => list.find((x) => x.id === id)?.name ?? "an old branch or till").join(", ");
  if (assignment.scope_type === "business") return "whole business";
  if (assignment.scope_type === "branch") return names(branches, assignment.scope_ids);
  if (assignment.scope_type === "register") return names(registers, assignment.scope_ids);
  return assignment.scope_type;
}

/** Active people first, then by name. */
export function sortMembers(members) {
  const rank = (m) => (m.status === "active" ? 0 : 1);
  return [...members].sort(
    (a, b) => rank(a) - rank(b) || (a.user.display_name || "").localeCompare(b.user.display_name || ""),
  );
}

/** A message when the new password cannot be used, else "". The server checks it too
 * (common and all-number passwords are refused there). */
export function passwordProblem(password, repeat) {
  if ((password ?? "").length < 10) return "Use at least 10 characters.";
  if (/^\d+$/.test(password)) return "Use letters too, not only numbers.";
  if (repeat !== undefined && password !== repeat) return "The two passwords are not the same.";
  return "";
}

/** Phone or email, from one box: anything with "@" is an email. */
export function identifierFields(value) {
  const text = (value ?? "").trim();
  if (!text) return null;
  return text.includes("@") ? { email: text, phone: null } : { email: null, phone: text };
}

/** The body for POST /members, or { error } when something is missing. */
export function newMemberBody({ name, identifier, password, repeat, role, scopeType, scopeIds }) {
  if (!(name ?? "").trim()) return { error: "Enter the person's name." };
  const who = identifierFields(identifier);
  if (!who) return { error: "Enter their phone number or email: they sign in with it." };
  const problem = passwordProblem(password, repeat);
  if (problem) return { error: problem };
  if (!role) return { error: "Choose a role." };
  const ids = scopeType === "business" ? [] : scopeIds ?? [];
  if (scopeType !== "business" && ids.length === 0) {
    return { error: scopeType === "branch" ? "Choose at least one branch." : "Choose at least one till." };
  }
  return {
    body: { display_name: name.trim(), ...who, password, role, scope_type: scopeType, scope_ids: ids },
  };
}

/**
 * What may be done for one person from the Staff screen. Never to yourself (your password is
 * changed in Settings), and only an owner may change an owner. The server enforces all of it.
 */
export function memberAbilities(member, { me, roles, permissions }) {
  const meOwner = me ? isOwner(me, roles) : false;
  const may = member.id !== me?.id && (meOwner || !isOwner(member, roles));
  const has = (code) => may && permissions.includes(`access_control.member.${code}`);
  const edit = has("edit");
  const resetTwoStep = has("two_step_reset") && Boolean(member.two_step);
  const unpause = has("unpause") && Boolean(member.paused_until);
  return { edit, resetTwoStep, unpause, any: edit || resetTwoStep || unpause };
}
