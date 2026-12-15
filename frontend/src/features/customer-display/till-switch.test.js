import { describe, expect, it } from "vitest";

import { displayEnabled, moduleOn, readSwitch, SWITCH_KEY, writeSwitch } from "./till-switch";

const memory = (data = {}) => ({ getItem: (k) => data[k] ?? null, setItem: (k, v) => (data[k] = String(v)) });

describe("customer screen switch", () => {
  it("is off until both the business module and this till are on", () => {
    const off = { modules_off: ["customer_display"] };
    const on = { modules_off: [] };
    expect(displayEnabled(on, memory())).toBe(false); // module on, till not switched on
    expect(displayEnabled(off, memory({ [SWITCH_KEY]: "1" }))).toBe(false); // till on, module off
    expect(displayEnabled(on, memory({ [SWITCH_KEY]: "1" }))).toBe(true);
  });

  it("treats an older server (no modules_off) as module on and no context as off", () => {
    expect(moduleOn({})).toBe(true);
    expect(moduleOn(null)).toBe(false);
  });

  it("remembers the choice on the device", () => {
    const storage = memory();
    writeSwitch(true, storage, null);
    expect(readSwitch(storage)).toBe(true);
    writeSwitch(false, storage, null);
    expect(readSwitch(storage)).toBe(false);
  });

  it("survives blocked storage", () => {
    const blocked = {
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => {
        throw new Error("blocked");
      },
    };
    expect(readSwitch(blocked)).toBe(false);
    expect(() => writeSwitch(true, blocked, null)).not.toThrow();
  });
});
