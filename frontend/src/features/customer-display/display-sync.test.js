import { describe, expect, it } from "vitest";

import { PROFILE_KEY } from "./display-profile";
import { syncDisplayProfile, VERSION_KEY } from "./display-sync";

function memory(start = {}) {
  const data = { ...start };
  return {
    data,
    getItem: (k) => data[k] ?? null,
    setItem: (k, v) => {
      data[k] = String(v);
    },
  };
}
const profile = { version: "v2", name: "Ama's Shop", logo: "", slides: [{ id: "1", kind: "text", headline: "Fresh bread" }] };

describe("syncDisplayProfile", () => {
  it("fetches and saves when the version is new", async () => {
    const storage = memory();
    expect(await syncDisplayProfile("v2", { storage, fetchProfile: async () => profile })).toBe(true);
    expect(JSON.parse(storage.data[PROFILE_KEY]).name).toBe("Ama's Shop");
    expect(storage.data[VERSION_KEY]).toBe("v2");
  });

  it("does nothing when this device already has the version", async () => {
    const storage = memory({ [VERSION_KEY]: "v2" });
    let calls = 0;
    const fetchProfile = async () => {
      calls += 1;
      return profile;
    };
    expect(await syncDisplayProfile("v2", { storage, fetchProfile })).toBe(false);
    expect(calls).toBe(0);
  });

  it("does nothing when the server sent no version (an older server)", async () => {
    const storage = memory();
    expect(await syncDisplayProfile(undefined, { storage, fetchProfile: async () => profile })).toBe(false);
  });

  it("fetches again when forced, even at the same version", async () => {
    const storage = memory({ [VERSION_KEY]: "v2" });
    expect(await syncDisplayProfile("v2", { storage, force: true, fetchProfile: async () => profile })).toBe(true);
  });

  it("keeps the saved copy when the fetch fails", async () => {
    const storage = memory({ [PROFILE_KEY]: '{"name":"Old"}', [VERSION_KEY]: "v1" });
    const failing = async () => {
      throw new Error("offline");
    };
    expect(await syncDisplayProfile("v2", { storage, fetchProfile: failing })).toBe(false);
    expect(storage.data[PROFILE_KEY]).toBe('{"name":"Old"}');
    expect(storage.data[VERSION_KEY]).toBe("v1");
  });

  it("saves only what is safe to draw", async () => {
    const storage = memory();
    const risky = { version: "v3", name: "S", logo: "https://evil.test/x.png", slides: [] };
    await syncDisplayProfile("v3", { storage, fetchProfile: async () => risky });
    expect(JSON.parse(storage.data[PROFILE_KEY]).logo).toBeNull();
  });
});
