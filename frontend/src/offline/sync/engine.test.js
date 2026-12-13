import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/services/api/client";

import { recordSale } from "../sales/record-sale";
import { closeRepos, CONTEXT, fakeServer, freshRepo, MILO, networkDown } from "../test-support";
import { backoffDelay, createSyncEngine } from "./engine";

afterEach(closeRepos);

async function setup({ decide, sales = 1 } = {}) {
  const repo = freshRepo();
  const server = fakeServer({ decide });
  let clock = 1_000_000;
  const engine = createSyncEngine({
    api: server.api,
    repo,
    now: () => clock,
    random: () => 1,
    locks: null,
    downloadCatalogue: vi.fn(async () => ({})),
  });
  for (let i = 0; i < sales; i += 1) {
    await recordSale({ repo, context: CONTEXT, cart: [{ item: MILO, quantity: "1" }], tendered: "35" });
  }
  return { repo, server, engine, advance: (ms) => (clock += ms) };
}

const outbox = async (repo) => (await repo.query("outbox")).sort((a, b) => a.device_seq - b.device_seq);
const sales = async (repo) => (await repo.query("sales")).sort((a, b) => a.device_seq - b.device_seq);

describe("sync engine", () => {
  it("sends pending sales oldest first and marks them synced", async () => {
    const { repo, server, engine } = await setup({ sales: 3 });
    await engine.syncNow();
    expect(server.requests).toHaveLength(1);
    expect(server.requests[0].events.map((e) => e.device_seq)).toEqual([1, 2, 3]);
    expect(server.requests[0].client_schema_version).toBe(1);
    expect((await outbox(repo)).map((e) => e.state)).toEqual(["acked", "acked", "acked"]);
    expect((await sales(repo)).map((s) => s.sync_status)).toEqual(["synced", "synced", "synced"]);
    expect((await engine.status()).waiting).toBe(0);
  });

  it("does not send an acked sale again", async () => {
    const { server, engine } = await setup();
    await engine.syncNow();
    await engine.syncNow();
    expect(server.requests).toHaveLength(1);
  });

  it("keeps sales and retries after back-off when the network is down", async () => {
    const { repo, server, engine, advance } = await setup();
    server.failNext = networkDown();
    await engine.syncNow();
    let [entry] = await outbox(repo);
    expect(entry).toMatchObject({ state: "failed", attempts: 1, last_error: "network_error" });
    expect((await engine.status()).lastError).toBe("network_error");

    await engine.syncNow(); // too early: back-off not over
    expect(server.requests).toHaveLength(1);

    advance(backoffDelay(1, () => 1) + 1);
    await engine.syncNow();
    [entry] = await outbox(repo);
    expect(entry.state).toBe("acked");
    expect((await sales(repo))[0].sync_status).toBe("synced");
  });

  it("never lets a newer event overtake one waiting out its back-off", async () => {
    // Found on the demo (step 4.1): a shift opened while offline went into back-off, and
    // its cash moves and close, made later, were sent first and refused as "unknown shift".
    const { repo, server, engine, advance } = await setup();
    server.failNext = networkDown();
    await engine.syncNow(); // sale 1 now in back-off
    await recordSale({ repo, context: CONTEXT, cart: [{ item: MILO, quantity: "1" }], tendered: "35" });

    await engine.syncNow(); // sale 2 is ready, but sale 1 is not due yet
    expect(server.requests).toHaveLength(1);
    expect((await outbox(repo)).map((e) => e.state)).toEqual(["failed", "pending"]);

    advance(backoffDelay(1, () => 1) + 1);
    await engine.syncNow();
    expect(server.requests.at(-1).events.map((e) => e.device_seq)).toEqual([1, 2]);
    expect((await outbox(repo)).map((e) => e.state)).toEqual(["acked", "acked"]);
  });

  it("sends straight away, still in order, when asked to retry now", async () => {
    const { repo, server, engine } = await setup();
    server.failNext = networkDown();
    await engine.syncNow();
    await recordSale({ repo, context: CONTEXT, cart: [{ item: MILO, quantity: "1" }], tendered: "35" });

    await engine.syncNow({ retryNow: true }); // Sync now, or the network came back
    expect(server.requests.at(-1).events.map((e) => e.device_seq)).toEqual([1, 2]);
    expect((await outbox(repo)).map((e) => e.state)).toEqual(["acked", "acked"]);
  });

  it("backs off exponentially up to five minutes", () => {
    expect(backoffDelay(1, () => 1)).toBe(2_000);
    expect(backoffDelay(3, () => 1)).toBe(8_000);
    expect(backoffDelay(20, () => 1)).toBe(300_000);
    expect(backoffDelay(5, () => 0)).toBe(1_000);
  });

  it("puts a rejected sale under Needs attention and never deletes it", async () => {
    const { repo, engine } = await setup({ decide: () => ({ reject: "unknown_variant" }) });
    await engine.syncNow();
    const [entry] = await outbox(repo);
    expect(entry).toMatchObject({ state: "requires_review", last_error: "unknown_variant" });
    const [sale] = await sales(repo);
    expect(sale).toMatchObject({ sync_status: "needs_attention", error_code: "unknown_variant" });
    expect((await engine.status()).needsAttention).toBe(1);
    expect(await engine.needsAttention()).toHaveLength(1);
  });

  it("stores conflicts the server raised against the synced sale", async () => {
    const { repo, engine } = await setup({ decide: () => "conflict" });
    await engine.syncNow();
    const [sale] = await sales(repo);
    expect(sale.sync_status).toBe("synced");
    expect(sale.conflicts.map((c) => c.type)).toEqual(["negative_stock"]);
  });

  it("treats a duplicate of an accepted sale as delivered (lost response)", async () => {
    const { repo, server, engine } = await setup();
    const [entry] = await outbox(repo);
    server.seen.set(entry.idempotency_key, {
      event_id: entry.event_id, status: "accepted", sale_id: entry.event.payload.sale.id, conflicts: [],
    });
    await engine.syncNow();
    expect((await outbox(repo))[0].state).toBe("acked");
  });

  it("resends sales interrupted mid-send after a restart, safely", async () => {
    const { repo, server } = await setup();
    const [entry] = await outbox(repo);
    await repo.put("outbox", { ...entry, state: "sending" }); // app closed mid-request
    const restarted = createSyncEngine({
      api: server.api, repo, now: () => 2_000_000, locks: null, downloadCatalogue: async () => ({}),
    });
    await restarted.syncNow();
    expect((await outbox(repo))[0].state).toBe("acked");
  });

  it("shares one run between concurrent sync calls", async () => {
    const { server, engine } = await setup({ sales: 2 });
    await Promise.all([engine.syncNow(), engine.syncNow(), engine.syncNow()]);
    expect(server.requests).toHaveLength(1);
  });

  it("splits large backlogs into batches", async () => {
    const repo = freshRepo();
    const server = fakeServer();
    const engine = createSyncEngine({
      api: server.api, repo, maxBatch: 2, locks: null, downloadCatalogue: async () => ({}),
    });
    for (let i = 0; i < 5; i += 1) {
      await recordSale({ repo, context: CONTEXT, cart: [{ item: MILO, quantity: "1" }], tendered: "35" });
    }
    await engine.syncNow();
    expect(server.requests.map((r) => r.events.length)).toEqual([2, 2, 1]);
  });

  it.each([
    ["tenant_write_frozen", 423],
    ["client_upgrade_required", 426],
  ])("waits without losing sales when the server says %s", async (code, status) => {
    const { repo, server, engine } = await setup();
    server.failNext = new ApiError({ status, code });
    await engine.syncNow();
    const [entry] = await outbox(repo);
    expect(entry.state).toBe("pending");
    expect(entry.next_attempt_at).toBeGreaterThan(1_000_000);
    expect((await engine.status()).blocked).toBe(code);
  });

  it("does not count a held sale as waiting, and settles it when asked again", async () => {
    let answer = "held";
    const { repo, server, engine } = await setup({ decide: () => answer });
    await engine.syncNow();
    expect((await outbox(repo))[0].state).toBe("held");
    expect((await sales(repo))[0].sync_status).toBe("pending");
    expect(await engine.status()).toMatchObject({ waiting: 0, held: 1 });
    expect(server.requests[0].accepts_held).toBe(true);

    // Not asked again at once, and it stays held if the server cannot be reached.
    await engine.syncNow();
    expect(server.requests).toHaveLength(1);
    server.failNext = networkDown();
    await engine.syncNow({ retryNow: true });
    expect((await outbox(repo))[0].state).toBe("held");

    // The move is over (or called off): the server says what happened.
    answer = "accept";
    await engine.syncNow({ retryNow: true });
    expect((await outbox(repo))[0].state).toBe("acked");
    expect((await sales(repo))[0].sync_status).toBe("synced");
    expect(await engine.status()).toMatchObject({ waiting: 0, held: 0 });
  });

  it("waits without losing sales if told the business has moved", async () => {
    const { repo, server, engine } = await setup();
    server.failNext = new ApiError({ status: 410, code: "business_moved" });
    await engine.syncNow();
    expect((await outbox(repo))[0].state).toBe("pending");
    expect((await engine.status()).blocked).toBe("business_moved");
  });

  it("remembers the new address and goes on handing over", async () => {
    const { repo, server } = await setup();
    const send = server.api.post;
    const api = {
      ...server.api,
      post: async (...args) => ({ ...(await send(...args)), moved_to: "https://pos.example.com" }),
    };
    const engine = createSyncEngine({ api, repo, locks: null, downloadCatalogue: async () => ({}) });
    await engine.syncNow();
    expect((await engine.status()).movedTo).toBe("https://pos.example.com");
  });

  it("after a switch of server, sends what was waiting and downloads the catalogue again", async () => {
    let answer = "held";
    const { repo, server } = await setup({ decide: () => answer });
    const on = (address) =>
      createSyncEngine({ api: server.api, repo, locks: null, server: address, downloadCatalogue: async () => ({}) });
    await on("https://old.example.com").syncNow();
    await repo.setMeta("pull_cursor", 4200);
    await repo.setMeta("moved_to", "https://pos.example.com");

    // The same server again changes nothing.
    await on("https://old.example.com").syncNow();
    expect(await repo.getMeta("pull_cursor")).toBe(4200);

    answer = "accept";
    const engine = on("https://pos.example.com");
    await engine.syncNow(); // no "Sync now": the wait belonged to the old server
    expect((await outbox(repo))[0].state).toBe("acked");
    expect(await repo.getMeta("pull_cursor")).toBeUndefined();
    expect((await engine.status()).movedTo).toBeNull();
  });

  it("keeps a whole batch for review if the server refuses the request itself", async () => {
    const { repo, server, engine } = await setup();
    server.failNext = new ApiError({ status: 400, code: "validation_error" });
    await engine.syncNow();
    expect((await outbox(repo))[0].state).toBe("requires_review");
    expect(await repo.count("sales")).toBe(1);
  });

  it("downloads the catalogue after sending, but not if sending failed", async () => {
    const repo = freshRepo();
    const server = fakeServer();
    const download = vi.fn(async () => ({}));
    const engine = createSyncEngine({ api: server.api, repo, locks: null, downloadCatalogue: download });
    await engine.syncNow();
    expect(download).toHaveBeenCalledTimes(1);

    await recordSale({ repo, context: CONTEXT, cart: [{ item: MILO, quantity: "1" }], tendered: "35" });
    server.failNext = networkDown();
    await engine.syncNow();
    expect(download).toHaveBeenCalledTimes(1);
  });

  it("reports the oldest waiting sale", async () => {
    const { engine } = await setup({ sales: 2 });
    const status = await engine.status();
    expect(status.waiting).toBe(2);
    expect(status.oldestWaitingAt).toBeTruthy();
  });

  it("notifies subscribers when something changes", async () => {
    const { engine } = await setup();
    const listener = vi.fn();
    engine.subscribe(listener);
    await engine.syncNow();
    expect(listener).toHaveBeenCalled();
  });
});
