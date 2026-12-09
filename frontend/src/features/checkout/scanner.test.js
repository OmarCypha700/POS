import { describe, expect, it } from "vitest";

import { createScanDetector } from "./scanner";

function typeKeys(detector, keys, { start = 1000, gap = 10, enterGap = gap } = {}) {
  let time = start;
  for (const key of keys) {
    detector.press(key, time);
    time += gap;
  }
  return detector.press("Enter", time - gap + enterGap);
}

describe("createScanDetector", () => {
  it("takes a fast run of characters ending in Enter as a scan", () => {
    const d = createScanDetector();
    expect(typeKeys(d, [..."5449000000996"])).toEqual({ code: "5449000000996" });
  });

  it("ignores people typing at a normal speed", () => {
    const d = createScanDetector();
    expect(typeKeys(d, [..."12345"], { gap: 120 })).toBeNull();
  });

  it("needs a few characters, and Enter soon after the last one", () => {
    expect(typeKeys(createScanDetector(), [..."123"])).toBeNull();
    expect(typeKeys(createScanDetector(), [..."123456"], { enterGap: 400 })).toBeNull();
  });

  it("starts again after a pause, so slow typing before a scan is not part of it", () => {
    const d = createScanDetector();
    d.press("a", 0);
    d.press("b", 300);
    expect(d.press("1", 900)).toBe("start");
    expect(d.press("2", 910)).toBe("continue");
    d.press("3", 920);
    d.press("4", 930);
    expect(d.press("Enter", 940)).toEqual({ code: "1234" });
  });

  it("keeps capital letters (Shift) and resets on other keys", () => {
    const d = createScanDetector();
    d.press("Shift", 0);
    d.press("A", 5);
    d.press("Shift", 10);
    d.press("B", 15);
    d.press("1", 20);
    d.press("2", 25);
    expect(d.press("Enter", 30)).toEqual({ code: "AB12" });
    d.press("1", 100);
    d.press("2", 105);
    d.press("Backspace", 110);
    d.press("3", 115);
    d.press("4", 120);
    expect(d.press("Enter", 125)).toBeNull();
  });
});
