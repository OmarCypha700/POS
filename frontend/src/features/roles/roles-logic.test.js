import { describe, expect, it } from "vitest";

import {
  canTick,
  copyName,
  deleteProblem,
  groupPermissions,
  holders,
  limitText,
  parseLimit,
  peopleText,
  permissionChanges,
  roleSummary,
} from "./roles-logic";

const catalogue = [
  { code: "sales.sale.create", module: "sales", description: "Ring up sales" },
  { code: "inventory.stock.adjust", module: "inventory", description: "Adjust stock" },
  { code: "sales.discount.give", module: "sales", description: "Give discounts" },
  { code: "zzz.new.thing", module: "zzz", description: "Something new" },
];

describe("roles logic", () => {
  it("groups permissions by area in shop order, unknown areas last", () => {
    const groups = groupPermissions(catalogue);
    expect(groups.map((g) => g.label)).toEqual(["Selling, discounts and refunds", "Stock", "zzz"]);
    expect(groups[0].permissions.map((p) => p.code)).toEqual(["sales.discount.give", "sales.sale.create"]);
  });

  it("summarises only what a role has; the owner has everything", () => {
    const summary = roleSummary({ permissions: ["inventory.stock.adjust"] }, catalogue);
    expect(summary.map((g) => g.label)).toEqual(["Stock"]);
    expect(roleSummary({ grants_all: true, permissions: [] }, catalogue)[0].label).toBe("Everything");
  });

  it("describes discount limits and head counts", () => {
    expect(limitText({ gives_discount: false })).toBe("No discounts");
    expect(limitText({ gives_discount: true, discount_limit: null })).toBe("Discounts with no limit");
    expect(limitText({ gives_discount: true, discount_limit: "7.50" })).toBe("Discounts up to 7.5%");
    expect(peopleText(0)).toBe("Nobody has this role");
    expect(peopleText(1)).toBe("1 person");
    expect(peopleText(3)).toBe("3 people");
  });

  it("finds a free name for a copy", () => {
    const roles = [{ name: "Cashier" }, { name: "Copy of Cashier" }];
    expect(copyName(roles, "Cashier")).toBe("Copy of Cashier 2");
    expect(copyName(roles, "Supervisor")).toBe("Copy of Supervisor");
  });

  it("lets you remove anything but add only what you have", () => {
    expect(canTick("a", { roleHas: true, mine: [] })).toBe(true);
    expect(canTick("a", { roleHas: false, mine: ["a"] })).toBe(true);
    expect(canTick("a", { roleHas: false, mine: ["b"] })).toBe(false);
    // Switched off for the business, but theirs when it is on again (doc 27).
    expect(canTick("a", { roleHas: false, mine: [], heldWhileOff: true })).toBe(true);
    expect(permissionChanges(["a", "b"], ["b", "c"])).toEqual({ added: ["c"], removed: ["a"] });
  });

  it("reads a discount limit", () => {
    expect(parseLimit("")).toEqual({ value: null });
    expect(parseLimit(" 7.5 ")).toEqual({ value: "7.5" });
    expect(parseLimit("101").error).toBeTruthy();
    expect(parseLimit("ten").error).toBeTruthy();
  });

  it("deletes only an unused custom role, and lists who has a role", () => {
    const members = [
      { id: "m1", status: "active", user: { display_name: "Yaw" }, assignments: [{ role: "r1", scope_type: "business" }] },
      { id: "m2", status: "suspended", user: { display_name: "Ama" }, assignments: [{ role: "r1", scope_type: "business" }] },
    ];
    expect(deleteProblem({ id: "r1" }, members)).toMatch(/People have this role/);
    expect(deleteProblem({ id: "r2" }, members)).toBe("");
    expect(deleteProblem({ id: "r3", is_template: true }, members)).toMatch(/Built-in/);
    expect(holders({ id: "r1" }, members, () => "whole business").map((h) => h.name)).toEqual(["Yaw", "Ama"]);
  });
});
