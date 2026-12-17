import { describe, expect, it } from "vitest";

import { importButtonLabel, importSummary } from "./import-logic";

const base = { created: 0, updated: 0, unchanged: 0, new_categories: [], with_opening_stock: 0 };

describe("import summary", () => {
  it("describes adds, changes and untouched products", () => {
    const report = { ...base, created: 2, updated: 1, unchanged: 3, new_categories: ["Drinks"] };
    expect(importSummary(report)).toBe(
      "Add 2 new products, change 1 existing product, leave 3 products as they are; new categories: Drinks.",
    );
  });
  it("says so when nothing would change", () => {
    expect(importSummary({ ...base, unchanged: 1 })).toBe("Leave 1 product as they are.");
    expect(importButtonLabel({ ...base, unchanged: 1 })).toBe("Nothing to import");
  });
  it("labels the button by what it does", () => {
    expect(importButtonLabel({ ...base, created: 4 })).toBe("Add 4 products");
    expect(importButtonLabel({ ...base, updated: 2 })).toBe("Change 2 products");
    expect(importButtonLabel({ ...base, created: 1, updated: 2 })).toBe("Add 1 and change 2");
  });
});

describe("import done", () => {
  it("reports what happened", async () => {
    const { importDone } = await import("./import-logic");
    expect(importDone({ ...base, created: 2, updated: 1 })).toBe("Added 2 new products and changed 1 existing product.");
  });
});
