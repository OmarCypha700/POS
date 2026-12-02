import "fake-indexeddb/auto";

import { afterEach, describe, expect, it, vi } from "vitest";

import { openDeviceDb } from "@/offline/db";

import { createSessionStore, indexedDbBackend, memoryBackend } from "./session-store";

const SESSION = {
  access_token: "a",
  access_expires_at: "2026-12-01T10:15:00Z",
  refresh_token: "r",
  refresh_expires_at: "2026-12-31T10:00:00Z",
  device_id: "d",
  membership_id: "m",
  tenant_id: "t",
};

let dbCounter = 0;
function freshIndexedDbBackend() {
  dbCounter += 1;
  const name = `device-test-${dbCounter}`;
  return { backend: indexedDbBackend(() => openDeviceDb(name)), name };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("session store", () => {
  it("refuses use before load", () => {
    const store = createSessionStore(memoryBackend());
    expect(() => store.getSession()).toThrow(/load\(\)/);
  });

  it("creates a stable UUIDv7 installation id", async () => {
    const backend = memoryBackend();
    const first = createSessionStore(backend);
    await first.load();
    const id = first.installationId();
    expect(id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    const second = createSessionStore(backend);
    await second.load();
    expect(second.installationId()).toBe(id);
  });

  it("persists the session in IndexedDB across app restarts", async () => {
    const { backend, name } = freshIndexedDbBackend();
    const first = createSessionStore(backend);
    await first.load();
    await first.setSession(SESSION);

    const restarted = createSessionStore(indexedDbBackend(() => openDeviceDb(name)));
    await restarted.load();
    expect(restarted.getSession()).toEqual(SESSION);
    expect(restarted.installationId()).toBe(first.installationId());

    await restarted.clearSession();
    const again = createSessionStore(indexedDbBackend(() => openDeviceDb(name)));
    await again.load();
    expect(again.getSession()).toBeNull();
  });

  it("moves a Phase 1 localStorage session into IndexedDB and removes the old copy", async () => {
    const legacy = new Map([
      ["acpos.installation_id", "01930000-0000-7000-8000-000000000001"],
      ["acpos.session", JSON.stringify(SESSION)],
    ]);
    vi.stubGlobal("localStorage", {
      getItem: (k) => legacy.get(k) ?? null,
      removeItem: (k) => legacy.delete(k),
    });
    const store = createSessionStore(memoryBackend());
    await store.load();
    expect(store.getSession()).toEqual(SESSION);
    expect(store.installationId()).toBe("01930000-0000-7000-8000-000000000001");
    expect(legacy.size).toBe(0);
  });
});
