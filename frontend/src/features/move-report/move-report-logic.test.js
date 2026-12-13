import { describe, expect, it } from "vitest";

import { approval, handoverText, verdict } from "./move-report-logic";

const WHY = { reason: "Labels stay off.", staff: "Kwame", owner: "Ama", owner_approved_on: "2026-12-13" };

describe("move report", () => {
  it("says whether everything matched", () => {
    expect(verdict({ passed: true, differences: [] })).toBe("Everything matches.");
    expect(verdict({ passed: true, differences: [{}] })).toMatch(/^Money and stock match/);
    expect(verdict({ passed: false, differences: [{}] })).toBe("This move did not pass.");
  });

  it("names who approved an explanation", () => {
    expect(approval(WHY)).toBe("Labels stay off. Approved by Kwame (Alfa Calix) and Ama on 2026-12-13.");
    expect(approval(null)).toBe("Not explained.");
  });

  it("says what was added after the check", () => {
    const sales = { count: 5, total: "10.0000" };
    expect(handoverText({ held_added: 0, held_refused: 0, sales_after: sales })).toBe(
      "Tills sent nothing during the move. Sales when it opened: 5, 10.00.",
    );
    expect(handoverText({ held_added: 2, held_refused: 1, sales_after: sales })).toBe(
      "2 records sent by tills during the move were added after the check; 1 was refused and waits under Needs attention. Sales when it opened: 5, 10.00.",
    );
  });
});
