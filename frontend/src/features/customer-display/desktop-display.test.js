import { describe, expect, it } from "vitest";

import { cleanStatus, desktopDisplay, shouldAutoOpen } from "./desktop-display";

describe("desktop display", () => {
  it("is absent in a browser and in an older app", () => {
    expect(desktopDisplay({})).toBeNull();
    expect(desktopDisplay({ acposDesktop: { platform: "electron" } })).toBeNull();
    const display = { status() {} };
    expect(desktopDisplay({ acposDesktop: { display } })).toBe(display);
  });

  it("reads only booleans from the app's answer", () => {
    expect(cleanStatus({ available: true, open: false })).toEqual({ available: true, open: false });
    expect(cleanStatus({ available: "yes", open: 1 })).toEqual({ available: false, open: false });
    expect(cleanStatus(null)).toEqual({ available: false, open: false });
  });

  it("opens by itself once, when a second monitor is there and the window is closed", () => {
    expect(shouldAutoOpen({ status: { available: true, open: false }, tried: false })).toBe(true);
    expect(shouldAutoOpen({ status: { available: true, open: false }, tried: true })).toBe(false);
    expect(shouldAutoOpen({ status: { available: false, open: false }, tried: false })).toBe(false);
    expect(shouldAutoOpen({ status: { available: true, open: true }, tried: false })).toBe(false);
  });
});
