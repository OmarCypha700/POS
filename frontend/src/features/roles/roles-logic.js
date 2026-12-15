/** Pure helpers for the Roles screen (step 5.1), tested without a browser. */

/** Areas the permissions are shown in, in the order a shop thinks of them. */
export const GROUPS = [
  ["sales", "Selling, discounts and refunds"],
  ["cash_management", "Till shifts and cash"],
  ["payments", "Payments through a provider"],
  ["pricing", "Payment fees and pricing"],
  ["customers", "Customers and credit"],
  ["approvals", "Approvals"],
  ["catalogue", "Products and prices"],
  ["inventory", "Stock"],
  ["purchasing", "Suppliers and purchasing"],
  ["expenses", "Expenses"],
  ["reporting", "Reports"],
  ["sync", "Problems from the tills"],
  ["organisations", "Business, branches and tills"],
  ["accounts", "Phones and computers"],
  ["access_control", "Staff and roles"],
  ["audit", "Audit log"],
  ["subscriptions", "Plan"],
  ["migration", "Your data"],
];

/** Permissions that let someone change who may do what, or take or change the business's
 * data: shown with a warning. */
export const POWERFUL = {
  "access_control.member.create": "Can add people and give them roles.",
  "access_control.member.edit": "Can change people's roles and passwords and turn their access off.",
  "access_control.role.create": "Can make new roles.",
  "access_control.role.edit": "Can change what roles allow.",
  "payments.account.manage": "Decides which provider account the shop's payments go to.",
  "approvals.policy.manage": "Can change when approval is needed and how much discount each role may give.",
  "migration.data.export": "Can download all of the business's data.",
  "organisations.organisation.edit": "Can change the business's details and settings.",
  "accounts.device.revoke": "Can block phones and computers from the business.",
};

const DISCOUNT = "sales.discount.give";
export { DISCOUNT };

/** The catalogue in groups: [{ module, label, permissions: [{ code, description, ... }] }].
 * Unknown modules come last, so a permission added later is never hidden. */
export function groupPermissions(catalogue) {
  const known = new Map(GROUPS);
  const byModule = new Map();
  for (const p of catalogue) {
    const area = p.module || p.code.split(".")[0];
    if (!byModule.has(area)) byModule.set(area, []);
    byModule.get(area).push(p);
  }
  const order = [...GROUPS.map(([m]) => m), ...[...byModule.keys()].filter((m) => !known.has(m)).sort()];
  return order
    .filter((m) => byModule.has(m))
    .map((module) => ({
      module,
      label: known.get(module) ?? module,
      permissions: byModule.get(module).sort((a, b) => a.code.localeCompare(b.code)),
    }));
}

/** What a role allows, in groups, for reading: only the groups it has something in. */
export function roleSummary(role, catalogue) {
  if (role.grants_all) return [{ module: "*", label: "Everything", permissions: [] }];
  const held = new Set(role.permissions);
  return groupPermissions(catalogue.filter((p) => held.has(p.code)));
}

/** The discount a role may give, in words. */
export function limitText(role) {
  if (!role.gives_discount) return "No discounts";
  if (role.discount_limit === null || role.discount_limit === undefined) return "Discounts with no limit";
  return `Discounts up to ${Number(role.discount_limit)}%`;
}

export function peopleText(n) {
  if (!n) return "Nobody has this role";
  return n === 1 ? "1 person" : `${n} people`;
}

/** A free name for a copy: "Copy of Cashier", "Copy of Cashier 2", ... */
export function copyName(roles, base) {
  const taken = new Set(roles.map((r) => r.name.toLowerCase()));
  const first = `Copy of ${base}`;
  if (!taken.has(first.toLowerCase())) return first;
  for (let n = 2; ; n += 1) {
    const name = `${first} ${n}`;
    if (!taken.has(name.toLowerCase())) return name;
  }
}

/** Whether this person may tick the box: removing is always allowed; adding only what they
 * have themselves (the server refuses the rest). `heldWhileOff`: theirs when its module is
 * on again, so not in `mine` today (doc 27). */
export function canTick(code, { roleHas, mine, heldWhileOff = false }) {
  return roleHas || heldWhileOff || mine.includes(code);
}

/** What changed, for the confirmation line: { added, removed } permission codes. */
export function permissionChanges(before, after) {
  const was = new Set(before);
  const now = new Set(after);
  return {
    added: [...now].filter((c) => !was.has(c)).sort(),
    removed: [...was].filter((c) => !now.has(c)).sort(),
  };
}

/** A discount limit typed in the form: { value } (string, or null for no limit) or { error }. */
export function parseLimit(text) {
  const t = (text ?? "").trim();
  if (t === "") return { value: null };
  if (!/^\d{1,3}(\.\d{1,2})?$/.test(t) || Number(t) > 100) {
    return { error: "Type a percentage from 0 to 100, or leave it empty for no limit." };
  }
  return { value: t };
}

/** Why a custom role cannot be deleted, or "" when it can. */
export function deleteProblem(role, members = []) {
  if (role.is_template || role.is_system) return "Built-in roles cannot be deleted.";
  const holders = members.filter((m) => m.assignments.some((a) => a.role === role.id));
  if (holders.length > 0) return "People have this role. Give them another role first.";
  return "";
}

/** People who have the role, with where: [{ name, where, active }]. */
export function holders(role, members, scopeText) {
  return members
    .filter((m) => m.assignments.some((a) => a.role === role.id))
    .map((m) => ({
      id: m.id,
      name: m.user.display_name || "Unnamed",
      where: m.assignments
        .filter((a) => a.role === role.id)
        .map((a) => scopeText(a))
        .join("; "),
      active: m.status === "active",
    }))
    .sort((a, b) => Number(b.active) - Number(a.active) || a.name.localeCompare(b.name));
}
