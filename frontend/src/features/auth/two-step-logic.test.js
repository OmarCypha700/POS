import { describe, expect, it } from "vitest";

import { cleanCode, codeProblem, isAppCode, keyGroups, recoveryCodesText, requiredForText } from "./two-step-logic";

describe("two-step codes", () => {
  it("cleans spaces and dashes", () => {
    expect(cleanCode(" 123 456 ")).toBe("123456");
    expect(cleanCode("abcde-23456")).toBe("abcde23456");
    expect(isAppCode("123 456")).toBe(true);
    expect(isAppCode("abcde-23456")).toBe(false);
  });

  it("says what is wrong with a code", () => {
    expect(codeProblem("")).toMatch(/6-digit/);
    expect(codeProblem("12345")).toBe("The code from the app has 6 digits.");
    expect(codeProblem("123456")).toBe("");
    expect(codeProblem("abcde-23456")).toBe("");
    expect(codeProblem("abc")).toMatch(/recovery code has 10/);
    expect(codeProblem("abcde-23456", { appOnly: true })).toMatch(/6-digit/);
  });

  it("groups the key for typing", () => {
    expect(keyGroups("ABCDEFGHIJ")).toBe("ABCD EFGH IJ");
    expect(keyGroups("")).toBe("");
  });

  it("writes the recovery codes to keep", () => {
    const text = recoveryCodesText(["aaaaa-bbbbb", "ccccc-ddddd"], {
      business: "Ama's Shop",
      account: "ama@example.test",
      made: new Date("2026-12-06T10:00:00Z"),
    });
    expect(text).toContain("(Ama's Shop)");
    expect(text).toContain("Account: ama@example.test");
    expect(text).toContain("Made: 2026-12-06");
    expect(text).toContain(" 1. aaaaa-bbbbb\n 2. ccccc-ddddd");
  });

  it("names the permissions in words", () => {
    expect(requiredForText(["access_control.member.edit"])).toBe("manage staff");
    expect(requiredForText(["access_control.member.edit", "access_control.role.edit", "x.y"])).toBe(
      "manage staff, edit roles or x.y",
    );
  });
});
