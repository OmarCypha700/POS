import { describe, expect, it } from "vitest";

import { cleanAmount } from "./clean-amount";

describe("cleanAmount", () => {
  it("keeps plain amounts", () => {
    expect(cleanAmount("120")).toBe("120");
    expect(cleanAmount("120.50")).toBe("120.50");
    expect(cleanAmount("")).toBe("");
  });
  it("drops letters, symbols and a minus sign", () => {
    expect(cleanAmount("GH₵ 12a0")).toBe("120");
    expect(cleanAmount("-5")).toBe("5");
    expect(cleanAmount("1e5")).toBe("15");
  });
  it("keeps one decimal point and two decimals", () => {
    expect(cleanAmount("1.2.3")).toBe("1.23");
    expect(cleanAmount("10.999")).toBe("10.99");
    expect(cleanAmount(".5")).toBe(".5");
    expect(cleanAmount("5.")).toBe("5.");
  });
  it("reads a comma as the decimal point and honours the number of decimals", () => {
    expect(cleanAmount("2,5")).toBe("2.5");
    expect(cleanAmount("2.567", 3)).toBe("2.567");
    expect(cleanAmount("2.5", 0)).toBe("2");
  });
});
