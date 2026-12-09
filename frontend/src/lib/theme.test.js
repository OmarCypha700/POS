import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { getThemeChoice, setThemeChoice, THEME_KEY, THEME_SCRIPT } from "./theme";

function fakeBrowser(deviceDark = false) {
  const store = new Map();
  const attrs = {};
  const listeners = [];
  const win = {
    matchMedia: () => ({ matches: deviceDark, addEventListener: (_, fn) => listeners.push(fn) }),
    dispatchEvent: vi.fn(),
  };
  vi.stubGlobal("localStorage", {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  });
  vi.stubGlobal("document", { documentElement: { setAttribute: (k, v) => (attrs[k] = v) } });
  vi.stubGlobal("window", win);
  return { store, attrs, win };
}

describe("theme choice", () => {
  let browser;
  beforeEach(() => {
    browser = fakeBrowser(true);
    new Function("window", "document", "localStorage", THEME_SCRIPT)(window, document, localStorage);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("is light by default, even on a dark device", () => {
    expect(getThemeChoice()).toBe("light");
    expect(browser.attrs["data-theme"]).toBe("light");
  });

  it("saves dark and applies it at once", () => {
    setThemeChoice("dark");
    expect(browser.store.get(THEME_KEY)).toBe("dark");
    expect(getThemeChoice()).toBe("dark");
    expect(browser.attrs["data-theme"]).toBe("dark");
    expect(browser.win.dispatchEvent).toHaveBeenCalled();
  });

  it("follows the device on Auto, and Light forgets the choice", () => {
    setThemeChoice("system");
    expect(browser.store.get(THEME_KEY)).toBe("system");
    expect(browser.attrs["data-theme"]).toBe("dark");
    setThemeChoice("light");
    expect(browser.store.has(THEME_KEY)).toBe(false);
    expect(browser.attrs["data-theme"]).toBe("light");
  });
});
