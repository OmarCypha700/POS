import { describe, expect, it } from "vitest";

import { initials } from "./profile-logic";

describe("initials", () => {
  it("takes the first and last names", () => {
    expect(initials("Ama Mensah")).toBe("AM");
    expect(initials("  kofi  kwame  owusu ")).toBe("KO");
    expect(initials("Yaw")).toBe("Y");
    expect(initials("Éfua Ánsah")).toBe("ÉÁ");
  });

  it("is empty without a name", () => {
    expect(initials("")).toBe("");
    expect(initials("   ")).toBe("");
    expect(initials(undefined)).toBe("");
  });
});
