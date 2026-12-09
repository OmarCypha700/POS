import { describe, expect, it } from "vitest";

import { identifierFields, isOwner, newMemberBody, passwordProblem, scopeText, sortMembers, sortRoles } from "./staff-logic";

const branches = [{ id: "b1", name: "Accra" }, { id: "b2", name: "Kumasi" }];
const registers = [{ id: "r1", name: "Till 1" }];

describe("staff logic", () => {
  it("orders roles cashier first, owner last, own roles before the owner", () => {
    const roles = [
      { name: "Business Owner", template_code: "business_owner" },
      { name: "Weekend helper", template_code: null },
      { name: "Cashier", template_code: "cashier" },
      { name: "General Manager", template_code: "general_manager" },
    ];
    expect(sortRoles(roles).map((r) => r.name)).toEqual([
      "Cashier",
      "General Manager",
      "Weekend helper",
      "Business Owner",
    ]);
  });

  it("knows who is an owner", () => {
    const roles = [{ id: "o", template_code: "business_owner" }, { id: "c", template_code: "cashier" }];
    expect(isOwner({ assignments: [{ role: "c" }, { role: "o" }] }, roles)).toBe(true);
    expect(isOwner({ assignments: [{ role: "c" }] }, roles)).toBe(false);
  });

  it("says where a role applies", () => {
    expect(scopeText({ scope_type: "business" })).toBe("whole business");
    expect(scopeText({ scope_type: "branch", scope_ids: ["b1", "b2"] }, branches)).toBe("Accra, Kumasi");
    expect(scopeText({ scope_type: "register", scope_ids: ["r1"] }, branches, registers)).toBe("Till 1");
    expect(scopeText({ scope_type: "branch", scope_ids: ["gone"] }, branches)).toBe("an old branch or till");
  });

  it("lists active people first, then by name", () => {
    const m = (name, status) => ({ status, user: { display_name: name } });
    expect(sortMembers([m("Yaw", "suspended"), m("Kofi", "active"), m("Ama", "active")]).map((x) => x.user.display_name))
      .toEqual(["Ama", "Kofi", "Yaw"]);
  });

  it("checks a new password", () => {
    expect(passwordProblem("short")).toMatch(/10 characters/);
    expect(passwordProblem("1234567890")).toMatch(/letters/);
    expect(passwordProblem("good-password-1", "other")).toMatch(/not the same/);
    expect(passwordProblem("good-password-1", "good-password-1")).toBe("");
  });

  it("reads a phone or an email from one box", () => {
    expect(identifierFields(" 0241234567 ")).toEqual({ email: null, phone: "0241234567" });
    expect(identifierFields("ama@shop.test")).toEqual({ email: "ama@shop.test", phone: null });
    expect(identifierFields("  ")).toBeNull();
  });

  it("builds the request to add a person, or says what is missing", () => {
    const base = {
      name: "Ama",
      identifier: "0241234567",
      password: "good-password-1",
      repeat: "good-password-1",
      role: "role-1",
      scopeType: "branch",
      scopeIds: ["b1"],
    };
    expect(newMemberBody(base).body).toEqual({
      display_name: "Ama",
      email: null,
      phone: "0241234567",
      password: "good-password-1",
      role: "role-1",
      scope_type: "branch",
      scope_ids: ["b1"],
    });
    expect(newMemberBody({ ...base, scopeIds: [] }).error).toMatch(/branch/);
    expect(newMemberBody({ ...base, scopeType: "register", scopeIds: [] }).error).toMatch(/till/);
    expect(newMemberBody({ ...base, scopeType: "business" }).body.scope_ids).toEqual([]);
    expect(newMemberBody({ ...base, identifier: "" }).error).toMatch(/phone number or email/);
    expect(newMemberBody({ ...base, name: " " }).error).toMatch(/name/);
    expect(newMemberBody({ ...base, role: "" }).error).toMatch(/role/);
  });
});
