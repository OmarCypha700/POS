import { describe, expect, it } from "vitest";

import { copyLine, DEFAULT_PAPER, pageRule, paperOf, PAPERS, receiptLengthMm } from "./receipt-paper";

describe("receipt paper", () => {
  it("knows 80 and 58 mm, and falls back to 80 mm", () => {
    expect(Object.keys(PAPERS)).toEqual(["80mm", "58mm"]);
    expect(paperOf("58mm")).toBe("58mm");
    expect(paperOf(undefined)).toBe(DEFAULT_PAPER);
    expect(paperOf("110mm")).toBe("80mm");
  });

  it("prints one page as long as the receipt, plus room to tear it off", () => {
    // 96 CSS pixels to the inch: 378 px is 100 mm.
    expect(receiptLengthMm(378)).toBe(109);
    expect(pageRule("58mm", 378)).toBe("@page { size: 58mm 109mm; margin: 0; }");
    expect(pageRule("bad", 0)).toBe("@page { size: 80mm 8mm; margin: 0; }");
  });

  it("leaves each paper's printable width for the receipt", () => {
    for (const p of Object.values(PAPERS)) expect(p.width - 2 * p.side).toBeGreaterThanOrEqual(48);
  });

  it("marks a reprint as a copy", () => {
    expect(copyLine(null)).toBe("COPY");
    expect(copyLine("2026-12-06T10:00:00Z", () => "06/12/2026, 10:00")).toBe("COPY · printed again 06/12/2026, 10:00");
  });
});
