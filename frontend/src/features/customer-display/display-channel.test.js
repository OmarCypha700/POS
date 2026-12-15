import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createDisplayReceiver, createTillSender, PING_MS, QUIET_MS, THANKS_MS } from "./display-channel";
import { IDLE_SNAPSHOT, SNAPSHOT_VERSION } from "./display-snapshot";

/** Two ends of a channel that deliver messages to the other end, like BroadcastChannel. */
function pair() {
  const ends = [];
  const make = () => {
    const end = {
      onmessage: null,
      closed: false,
      postMessage(data) {
        for (const other of ends) if (other !== end && !other.closed) other.onmessage?.({ data: structuredClone(data) });
      },
      close() {
        end.closed = true;
      },
    };
    ends.push(end);
    return end;
  };
  return make;
}

const selling = { v: SNAPSHOT_VERSION, phase: "selling", currency: "GHS", items: [{ name: "Bread", quantity: "1", unit_price: "12.00", line_total: "12.00" }], total: "12.00" };

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("till and display", () => {
  it("shows what the till publishes", () => {
    const make = pair();
    const seen = [];
    const display = createDisplayReceiver({ onSnapshot: (s) => seen.push(s), createChannel: make });
    const till = createTillSender({ createChannel: make });
    till.publish(selling);
    expect(seen.at(-1)).toEqual(selling);
    display.close();
    till.close();
  });

  it("catches up a display opened in the middle of a sale", () => {
    const make = pair();
    const till = createTillSender({ createChannel: make });
    till.publish(selling);
    const seen = [];
    const display = createDisplayReceiver({ onSnapshot: (s) => seen.push(s), createChannel: make });
    expect(seen.at(-1)).toEqual(selling);
    display.close();
    till.close();
  });

  it("drops fields that are not allowed, even from a sender that includes them", () => {
    const make = pair();
    const seen = [];
    const display = createDisplayReceiver({ onSnapshot: (s) => seen.push(s), createChannel: make });
    const rogue = make();
    rogue.postMessage({ type: "snapshot", snapshot: { ...selling, customer_name: "Esi Owusu" } });
    expect(JSON.stringify(seen.at(-1))).not.toContain("Esi");
    display.close();
  });

  it("obeys nothing but snapshots and pings", () => {
    const make = pair();
    const seen = [];
    const display = createDisplayReceiver({ onSnapshot: (s) => seen.push(s), createChannel: make });
    const rogue = make();
    const before = seen.length;
    rogue.postMessage({ type: "eval", code: "boom" });
    rogue.postMessage({ type: "snapshot", snapshot: { v: 99, phase: "selling" } });
    expect(seen.slice(before)).toEqual([IDLE_SNAPSHOT]);
    display.close();
  });

  it("answers hello with the latest snapshot only", () => {
    const make = pair();
    const till = createTillSender({ createChannel: make });
    till.publish(selling);
    till.publish({ ...selling, total: "20.00" });
    const seen = [];
    const display = createDisplayReceiver({ onSnapshot: (s) => seen.push(s), createChannel: make });
    expect(seen.at(-1).total).toBe("20.00");
    display.close();
    till.close();
  });
});

describe("timing", () => {
  it("falls back to idle when the till goes quiet, and stays live while it pings", () => {
    const make = pair();
    const seen = [];
    const display = createDisplayReceiver({ onSnapshot: (s) => seen.push(s), createChannel: make });
    const till = createTillSender({ createChannel: make });
    till.publish(selling);
    vi.advanceTimersByTime(QUIET_MS * 3);
    expect(seen.at(-1)).toEqual(selling); // pings kept it alive
    till.close();
    vi.advanceTimersByTime(QUIET_MS + 1);
    expect(seen.at(-1)).toEqual(IDLE_SNAPSHOT);
    display.close();
  });

  it("sends a ping well inside the quiet time", () => {
    expect(PING_MS * 2).toBeLessThan(QUIET_MS);
  });

  it("goes from thank-you to idle by itself", () => {
    const make = pair();
    const seen = [];
    const display = createDisplayReceiver({ onSnapshot: (s) => seen.push(s), createChannel: make });
    const till = createTillSender({ createChannel: make });
    till.publish({ v: 1, phase: "thanks", currency: "GHS", total: "20.00" });
    expect(seen.at(-1).phase).toBe("thanks");
    vi.advanceTimersByTime(THANKS_MS + 1);
    expect(seen.at(-1)).toEqual(IDLE_SNAPSHOT);
    display.close();
    till.close();
  });

  it("does not return to idle after a new sale has started during the thank-you", () => {
    const make = pair();
    const seen = [];
    const display = createDisplayReceiver({ onSnapshot: (s) => seen.push(s), createChannel: make });
    const till = createTillSender({ createChannel: make });
    till.publish({ v: 1, phase: "thanks", currency: "GHS", total: "20.00" });
    vi.advanceTimersByTime(3000);
    till.publish(selling);
    vi.advanceTimersByTime(THANKS_MS);
    expect(seen.at(-1)).toEqual(selling);
    display.close();
    till.close();
  });

  it("stops everything when closed", () => {
    const make = pair();
    const seen = [];
    const display = createDisplayReceiver({ onSnapshot: (s) => seen.push(s), createChannel: make });
    display.close();
    const count = seen.length;
    vi.advanceTimersByTime(QUIET_MS * 2);
    expect(seen).toHaveLength(count);
  });
});
