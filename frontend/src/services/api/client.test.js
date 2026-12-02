import { describe, expect, it, vi } from "vitest";

import { ApiError, createApiClient } from "./client";
import { createSessionStore, memoryBackend } from "./session-store";


function json(status, body) {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": status >= 400 ? "application/problem+json" : "application/json" },
  });
}

async function setup(responses) {
  const store = createSessionStore(memoryBackend());
  await store.load();
  await store.setSession({ access_token: "old-access", refresh_token: "old-refresh" });
  const fetchImpl = vi.fn(async () => responses.shift());
  const onSessionEnded = vi.fn();
  const api = createApiClient({ baseUrl: "http://api", store, fetchImpl, onSessionEnded });
  return { api, store, fetchImpl, onSessionEnded };
}

describe("api client", () => {
  it("sends the bearer token and parses JSON", async () => {
    const { api, fetchImpl } = await setup([json(200, { ok: true })]);
    await expect(api.get("/api/v1/branches")).resolves.toEqual({ ok: true });
    const [url, init] = fetchImpl.mock.calls[0];
    expect(url).toBe("http://api/api/v1/branches");
    expect(init.headers.Authorization).toBe("Bearer old-access");
  });

  it("refreshes once on 401 and retries with the new token", async () => {
    const { api, store, fetchImpl } = await setup([
      json(401, { code: "authentication_failed" }),
      json(200, { access_token: "new-access", refresh_token: "new-refresh" }),
      json(200, { results: [] }),
    ]);
    await expect(api.get("/api/v1/branches")).resolves.toEqual({ results: [] });
    expect(fetchImpl).toHaveBeenCalledTimes(3);
    expect(JSON.parse(fetchImpl.mock.calls[1][1].body)).toEqual({ refresh_token: "old-refresh" });
    expect(fetchImpl.mock.calls[2][1].headers.Authorization).toBe("Bearer new-access");
    expect(store.getSession().refresh_token).toBe("new-refresh");
  });

  it("shares one refresh between concurrent requests", async () => {
    const { api, fetchImpl } = await setup([
      json(401, {}),
      json(401, {}),
      json(200, { access_token: "new-access", refresh_token: "new-refresh" }),
      json(200, { a: 1 }),
      json(200, { b: 2 }),
    ]);
    await Promise.all([api.get("/a"), api.get("/b")]);
    const refreshCalls = fetchImpl.mock.calls.filter(([url]) => url.endsWith("/auth/refresh"));
    expect(refreshCalls).toHaveLength(1);
  });

  it("ends the session when refresh fails", async () => {
    const { api, store, onSessionEnded } = await setup([
      json(401, { code: "authentication_failed" }),
      json(401, { code: "token_reused" }),
    ]);
    await expect(api.get("/api/v1/branches")).rejects.toMatchObject({ status: 401 });
    expect(store.getSession()).toBeNull();
    expect(onSessionEnded).toHaveBeenCalled();
  });

  it("returns the raw response for files, and still throws on errors", async () => {
    const zip = new Response(new Uint8Array([80, 75, 3, 4]), {
      status: 200, headers: { "Content-Type": "application/zip" },
    });
    const { api } = await setup([zip, json(403, { code: "permission_denied" })]);
    const response = await api.getRaw("/api/v1/data-export");
    expect(new Uint8Array(await response.arrayBuffer())).toEqual(new Uint8Array([80, 75, 3, 4]));
    await expect(api.getRaw("/api/v1/data-export")).rejects.toMatchObject({ code: "permission_denied" });
  });

  it("turns problem+json into ApiError with the stable code", async () => {
    const { api } = await setup([
      json(403, { code: "entitlement_exceeded", detail: "Plan limit", entitlement: "limits.branches" }),
    ]);
    const error = await api.post("/api/v1/branches", { code: "B2" }).catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.code).toBe("entitlement_exceeded");
    expect(error.body.entitlement).toBe("limits.branches");
  });

  it("reports network failures as network_error", async () => {
    const store = createSessionStore(memoryBackend());
    await store.load();
    const api = createApiClient({
      baseUrl: "http://api",
      store,
      fetchImpl: async () => {
        throw new TypeError("Failed to fetch");
      },
    });
    await expect(api.get("/healthz")).rejects.toMatchObject({ code: "network_error", status: 0 });
  });
});

describe("session store", () => {
  it("creates a stable UUIDv7 installation id", async () => {
    const store = createSessionStore(memoryBackend());
    await store.load();
    const id = store.installationId();
    expect(id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    expect(store.installationId()).toBe(id);
  });
});
