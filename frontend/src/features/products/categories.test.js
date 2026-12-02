import { describe, expect, it } from "vitest";

import { reorder } from "./categories";

const cats = [
  { id: "a", name: "Drinks", sort_order: 0 },
  { id: "b", name: "Food", sort_order: 5 },
  { id: "c", name: "Soap", sort_order: 5 },
];

describe("category order", () => {
  it("moves a category and renumbers all of them", () => {
    expect(reorder(cats, 2, -1).map((c) => [c.id, c.sort_order])).toEqual([
      ["a", 0],
      ["c", 1],
      ["b", 2],
    ]);
  });

  it("refuses to move past either end", () => {
    expect(reorder(cats, 0, -1)).toBeNull();
    expect(reorder(cats, 2, 1)).toBeNull();
  });
});
