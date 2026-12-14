import { describe, expect, it } from "vitest";

import { groupBadgeCount, groupOfPath, NAV_DEFAULTS, openGroup, parseNavPrefs, toggleGroup } from "./nav-logic";

const groups = [
  { label: "Sell", items: [{ href: "/checkout/" }] },
  { label: "Business", items: [{ href: "/staff/" }, { href: "/attention/", badge: "attention" }] },
];

describe("sidebar choice", () => {
  it("starts with every group open and the sidebar full width", () => {
    expect(parseNavPrefs(null)).toEqual({ rail: false, closed: [] });
    expect(parseNavPrefs("not json")).toEqual(NAV_DEFAULTS);
    expect(parseNavPrefs('{"rail":"yes","closed":"Sell"}')).toEqual({ rail: false, closed: [] });
  });

  it("reads back what was saved", () => {
    expect(parseNavPrefs('{"rail":true,"closed":["Stock",3]}')).toEqual({ rail: true, closed: ["Stock"] });
  });

  it("folds and unfolds one group without touching the rest", () => {
    const folded = toggleGroup({ rail: true, closed: ["Money"] }, "Sell");
    expect(folded).toEqual({ rail: true, closed: ["Money", "Sell"] });
    expect(toggleGroup(folded, "Money")).toEqual({ rail: true, closed: ["Sell"] });
  });

  it("opens the group of the current page, and only then changes anything", () => {
    const prefs = { rail: false, closed: ["Business"] };
    expect(openGroup(prefs, groupOfPath(groups, "/staff/"))).toEqual({ rail: false, closed: [] });
    expect(openGroup(prefs, "Sell")).toBe(prefs);
    expect(openGroup(prefs, groupOfPath(groups, "/nowhere/"))).toBe(prefs);
  });

  it("keeps the waiting count on the group that holds it", () => {
    expect(groupBadgeCount(groups[1], 3)).toBe(3);
    expect(groupBadgeCount(groups[0], 3)).toBe(0);
  });
});
