import { describe, expect, it } from "vitest";

import {
  desktopHardware,
  drawerForSale,
  hasDrawer,
  isCashSale,
  printsAutomatically,
  receiptMode,
  safely,
} from "./desktop-hardware";

const NETWORK = {
  receipt: { mode: "network", host: "192.168.1.50", port: 9100, auto_print: true },
  drawer: { enabled: true, on_cash_sale: true, pin: 0 },
};

describe("desktop printer settings", () => {
  it("is the print dialog outside the desktop app", () => {
    expect(desktopHardware({})).toBeNull();
    expect(desktopHardware(undefined)).toBeNull();
    expect(receiptMode(null)).toBe("dialog");
    expect(printsAutomatically(null)).toBe(false);
    expect(hasDrawer(null)).toBe(false);
  });

  it("prints by itself only when asked to, and never through the dialog", () => {
    expect(printsAutomatically(NETWORK)).toBe(true);
    expect(printsAutomatically({ ...NETWORK, receipt: { mode: "dialog", auto_print: true } })).toBe(false);
    expect(printsAutomatically({ ...NETWORK, receipt: { ...NETWORK.receipt, auto_print: false } })).toBe(false);
  });

  it("has a drawer only on a network printer with the drawer turned on", () => {
    expect(hasDrawer(NETWORK)).toBe(true);
    expect(hasDrawer({ ...NETWORK, drawer: { ...NETWORK.drawer, enabled: false } })).toBe(false);
    expect(hasDrawer({ ...NETWORK, receipt: { mode: "driver", printer: "POS-80" } })).toBe(false);
  });
});

describe("drawer on a sale", () => {
  const cash = { tenders: [{ method: "cash", amount: "10" }] };
  const momo = { tenders: [{ method: "momo", amount: "10" }] };
  const split = { tenders: [{ method: "momo", amount: "5" }, { method: "cash", amount: "5" }] };

  it("opens for a fresh sale paid at least partly in cash", () => {
    expect(isCashSale(cash)).toBe(true);
    expect(isCashSale(split)).toBe(true);
    expect(isCashSale(momo)).toBe(false);
    expect(isCashSale({ tendered: "10" })).toBe(true); // saved before split payments: cash
    expect(drawerForSale(NETWORK, cash)).toBe(true);
    expect(drawerForSale(NETWORK, momo)).toBe(false);
  });

  it("stays shut for a copy, or when the shop turned it off for sales", () => {
    expect(drawerForSale(NETWORK, cash, { copy: true })).toBe(false);
    expect(drawerForSale({ ...NETWORK, drawer: { ...NETWORK.drawer, on_cash_sale: false } }, cash)).toBe(false);
    expect(drawerForSale(null, cash)).toBe(false);
  });
});

describe("bridge calls", () => {
  it("never throw: a failure becomes a problem to show", async () => {
    expect(await safely(async () => ({ ok: true }))).toEqual({ ok: true });
    expect(await safely(async () => { throw new Error("Printer offline"); })).toEqual({ ok: false, problem: "Printer offline" });
    expect(await safely(async () => undefined, "No answer")).toEqual({ ok: false, problem: "No answer" });
  });
});
