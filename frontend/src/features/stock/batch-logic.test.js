import { describe, expect, it } from "vitest";

import { expiryStatus, expiryText, unbatchedText } from "./batch-logic";

describe("batches", () => {
  it("says how urgent a batch is", () => {
    expect(expiryStatus(-1)).toEqual({ tone: "expired", text: "Expired" });
    expect(expiryStatus(0).text).toBe("Last day today");
    expect(expiryStatus(1).text).toBe("1 day left");
    expect(expiryStatus(90).tone).toBe("soon");
    expect(expiryStatus(91).tone).toBe("fine");
  });

  it("keeps the expiry day whatever the time zone", () => {
    expect(expiryText("2027-03-31")).toContain("31");
  });

  it("says why stock has no batch", () => {
    expect(unbatchedText("40.000")).toBe("40 with no batch");
    expect(unbatchedText("-3.000")).toBe("3 sold or moved without a batch");
  });
});
