import { describe, expect, it } from "vitest";

import { pageOf, sortRows, splitActions } from "./data-table-logic";

describe("data table", () => {
  const rows = [{ n: "Item 10", q: 2 }, { n: "item 2", q: null }, { n: "Apple", q: -1 }];
  const names = (list) => list.map((r) => r.n);

  it("sorts text naturally and numbers as numbers, blanks last either way", () => {
    expect(names(sortRows(rows, (r) => r.n))).toEqual(["Apple", "item 2", "Item 10"]);
    expect(names(sortRows(rows, (r) => r.q))).toEqual(["Apple", "Item 10", "item 2"]);
    expect(names(sortRows(rows, (r) => r.q, "desc"))).toEqual(["Item 10", "Apple", "item 2"]);
  });

  it("pages, and stays on the last page when the list shrinks", () => {
    const list = Array.from({ length: 12 }, (_, i) => i);
    expect(pageOf(list, 0, 5)).toMatchObject({ pages: 3, from: 1, to: 5 });
    expect(pageOf(list, 9, 5)).toMatchObject({ page: 2, from: 11, to: 12, rows: [10, 11] });
    expect(pageOf(list, 3)).toMatchObject({ pages: 1, to: 12 });
  });

  it("keeps three actions on the row, or two and the rest under More", () => {
    expect(splitActions([1, false, 2, 3])).toEqual({ inline: [1, 2, 3], more: [] });
    expect(splitActions([1, 2, 3, 4])).toEqual({ inline: [1, 2], more: [3, 4] });
  });
});
