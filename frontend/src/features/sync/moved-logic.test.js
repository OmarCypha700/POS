import { describe, expect, it } from "vitest";

import { movedNotice, safeAddress } from "./moved-logic";

const movedTo = "https://pos.example.com";

describe("a business that has moved", () => {
  it("says nothing when it has not, or when this is the new address", () => {
    expect(movedNotice({ movedTo: null })).toBeNull();
    expect(movedNotice({ movedTo, here: movedTo })).toBeNull();
  });

  it("keeps a browser till until nothing is waiting", () => {
    expect(movedNotice({ movedTo, waiting: 2 })).toMatchObject({ ready: false, waiting: 2 });
    expect(movedNotice({ movedTo, needsAttention: 1 })).toMatchObject({ ready: true, leftBehind: 1 });
  });

  it("lets the desktop app switch at once: its sales go with it", () => {
    expect(movedNotice({ movedTo, desktop: true, waiting: 2, needsAttention: 1 })).toMatchObject({
      ready: true,
      waiting: 0,
      leftBehind: 0,
      host: "pos.example.com",
    });
  });

  it.each(["javascript:alert(1)", "http://pos.example.com", "https://a:b@pos.example.com", "pos"])(
    "never sends anyone to %s",
    (bad) => expect(safeAddress(bad)).toBeNull(),
  );

  it("allows plain http to this computer only", () => {
    expect(safeAddress("http://127.0.0.1:8601/")).toBe("http://127.0.0.1:8601");
  });
});
