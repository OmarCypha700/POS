import { describe, expect, it } from "vitest";

import { addEvent, ago, DAY_MS, isCleared, MAX_EVENTS, noticeItems, pruneCleared, unreadCount } from "./notifications-logic";

const owner = ["subscriptions.subscription.view"];

describe("noticeItems", () => {
  it("is empty when there is nothing to say", () => {
    expect(noticeItems(null)).toEqual([]);
    expect(noticeItems({ licence: { state: "valid" }, permissions: owner })).toEqual([]);
  });
  it("lists the licence and the payment account notices with stable ids", () => {
    const context = {
      permissions: owner,
      licence: { state: "missing" },
      payment_account_notice: { what: "connected", at: "2026-12-14T10:00:00Z", by_me: false, by: "Ama" },
    };
    const items = noticeItems(context);
    expect(items.map((i) => i.title)).toEqual(["Licence", "Payment account"]);
    expect(items[1].id).toBe("payment_account:2026-12-14T10:00:00Z");
    expect(items[1].tone).toBe("alert");
    expect(noticeItems(context)[0].id).toBe(items[0].id);
  });
});

describe("isCleared", () => {
  const forever = { id: "a", ttl: null };
  const daily = { id: "b", ttl: DAY_MS };
  it("remembers a clearing until the notice changes", () => {
    expect(isCleared({ a: 0 }, forever, 99 * DAY_MS)).toBe(true);
    expect(isCleared({}, forever)).toBe(false);
  });
  it("lets a daily notice come back after a day", () => {
    expect(isCleared({ b: 1000 }, daily, 1000 + DAY_MS - 1)).toBe(true);
    expect(isCleared({ b: 1000 }, daily, 1000 + DAY_MS)).toBe(false);
  });
});

describe("pruneCleared", () => {
  it("drops old clearings of notices that are gone", () => {
    const now = 100 * DAY_MS;
    expect(pruneCleared({ old: 0, live: 0, recent: now - 1 }, ["live"], now)).toEqual({ live: 0, recent: now - 1 });
  });
});

describe("events", () => {
  it("puts the newest first and keeps the last few", () => {
    let events = [];
    for (let i = 0; i < MAX_EVENTS + 5; i += 1) events = addEvent(events, { id: i });
    expect(events).toHaveLength(MAX_EVENTS);
    expect(events[0].id).toBe(MAX_EVENTS + 4);
  });
  it("counts unread events and notices", () => {
    expect(unreadCount([{ read: false }, { read: true }], [{}, {}])).toBe(3);
  });
  it("says how long ago", () => {
    expect(ago(1000, 1000)).toBe("just now");
    expect(ago(0, 5 * 60000)).toBe("5 min ago");
    expect(ago(0, 3 * 3600000)).toBe("3 h ago");
  });
});
