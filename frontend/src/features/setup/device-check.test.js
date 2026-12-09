import { describe, expect, it, vi } from "vitest";

import { deviceChecks } from "./device-check";

const byId = (checks) => Object.fromEntries(checks.map((c) => [c.id, c]));

describe("device checks", () => {
  it("reports a ready phone", async () => {
    const checks = byId(await deviceChecks({
      win: { isSecureContext: true, matchMedia: () => ({ matches: true }) },
      nav: {
        serviceWorker: { controller: {} },
        storage: { persisted: async () => true, estimate: async () => ({ usage: 4 * 2 ** 20, quota: 1200 * 2 ** 20 }) },
        share: () => {},
      },
      subtle: globalThis.crypto.subtle, // Node's WebCrypto has Ed25519, like current Chrome
    }));
    expect(Object.values(checks).every((c) => c.ok === true)).toBe(true);
    expect(checks.space.detail).toBe("4 MB used of about 1200 MB.");
  });

  it("asks for persistent storage once, and explains what is missing", async () => {
    const persist = vi.fn(async () => false);
    const checks = byId(await deviceChecks({
      win: { isSecureContext: false, matchMedia: () => ({ matches: false }) },
      nav: { storage: { persisted: async () => false, persist, estimate: async () => ({}) } },
    }));
    expect(persist).toHaveBeenCalledTimes(1);
    expect(checks.secure).toMatchObject({ ok: false, detail: expect.stringContaining("needs HTTPS") });
    expect(checks.persisted.ok).toBe(false);
    expect(checks.installed.detail).toMatch(/Add to Home screen/);
    expect(checks.share.ok).toBe(false);
    expect(checks.space.ok).toBeNull();
    expect(checks.signing).toMatchObject({ ok: false, detail: expect.stringContaining("need a connection") });
  });

  it("reports no offline approvals when the browser lacks Ed25519", async () => {
    const subtle = { generateKey: async () => { throw new DOMException("Unrecognized name", "NotSupportedError"); } };
    const checks = byId(await deviceChecks({ win: { isSecureContext: true }, nav: {}, subtle }));
    expect(checks.signing.ok).toBe(false);
  });

  it("treats an iPhone home-screen app as installed and survives storage errors", async () => {
    const checks = byId(await deviceChecks({
      win: { isSecureContext: true },
      nav: { standalone: true, storage: { persisted: async () => { throw new Error("private"); } } },
    }));
    expect(checks.installed.ok).toBe(true);
    expect(checks.persisted.ok).toBeNull();
  });
});
