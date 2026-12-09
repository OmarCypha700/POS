import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { startSyncScheduler } from "./scheduler";

function fakeTarget() {
  const handlers = {};
  return {
    addEventListener: (name, fn) => (handlers[name] = fn),
    removeEventListener: (name) => delete handlers[name],
    fire: (name) => handlers[name]?.(),
    handlers,
  };
}

function fakeEngine(waiting = 0) {
  return {
    waiting,
    isSyncing: false,
    syncNow: vi.fn(async () => {}),
    status: vi.fn(async function status() {
      return { waiting: this.waiting };
    }),
  };
}

let scheduler;

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  scheduler?.stop();
  vi.useRealTimers();
});

describe("sync scheduler", () => {
  it("syncs at start, when the network returns and when the tab becomes visible", () => {
    const engine = fakeEngine();
    const win = fakeTarget();
    const doc = { ...fakeTarget(), visibilityState: "hidden" };
    scheduler = startSyncScheduler({ engine, target: win, doc });
    expect(engine.syncNow).toHaveBeenCalledTimes(1);

    win.fire("online");
    expect(engine.syncNow).toHaveBeenCalledTimes(2);
    expect(engine.syncNow).toHaveBeenLastCalledWith({ retryNow: true });

    doc.fire("visibilitychange"); // still hidden
    expect(engine.syncNow).toHaveBeenCalledTimes(2);
    doc.visibilityState = "visible";
    doc.fire("visibilitychange");
    expect(engine.syncNow).toHaveBeenCalledTimes(3);
  });

  it("debounces sales so quick successive sales go in one batch", () => {
    const engine = fakeEngine();
    scheduler = startSyncScheduler({ engine, target: fakeTarget(), doc: fakeTarget() });
    engine.syncNow.mockClear();
    scheduler.nudge();
    scheduler.nudge();
    scheduler.nudge();
    vi.advanceTimersByTime(1_999);
    expect(engine.syncNow).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(engine.syncNow).toHaveBeenCalledTimes(1);
  });

  it("checks every 30 s and syncs only while something is waiting", async () => {
    const engine = fakeEngine(0);
    scheduler = startSyncScheduler({ engine, target: fakeTarget(), doc: fakeTarget() });
    engine.syncNow.mockClear();
    await vi.advanceTimersByTimeAsync(30_000);
    expect(engine.syncNow).not.toHaveBeenCalled();
    engine.waiting = 2;
    await vi.advanceTimersByTimeAsync(30_000);
    expect(engine.syncNow).toHaveBeenCalledTimes(1);
  });

  it("refreshes the catalogue every 5 minutes even when nothing is waiting", async () => {
    const engine = fakeEngine(0);
    scheduler = startSyncScheduler({ engine, target: fakeTarget(), doc: fakeTarget() });
    engine.syncNow.mockClear();
    await vi.advanceTimersByTimeAsync(5 * 60_000);
    expect(engine.syncNow).toHaveBeenCalledTimes(1);
  });

  it("stops cleanly", async () => {
    const engine = fakeEngine(5);
    const win = fakeTarget();
    scheduler = startSyncScheduler({ engine, target: win, doc: fakeTarget() });
    scheduler.stop();
    engine.syncNow.mockClear();
    win.fire("online");
    await vi.advanceTimersByTimeAsync(60_000);
    expect(engine.syncNow).not.toHaveBeenCalled();
    expect(Object.keys(win.handlers)).toEqual([]);
  });
});
