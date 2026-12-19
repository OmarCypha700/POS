import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { PAGE_ACCESS, canOpen, firstAllowed, openToAll } from "./page-access";

const CASHIER = ["sales.sale.create", "catalogue.product.view", "customers.customer.view"];

describe("page access", () => {
  it("allows nothing restricted while permissions are unknown", () => {
    for (const [path, any] of Object.entries(PAGE_ACCESS)) {
      expect(canOpen(path, undefined)).toBe(any.length === 0);
    }
  });

  it("keeps a cashier out of pages that are not theirs, typed or followed", () => {
    for (const path of ["/staff/", "/roles/", "/reports/", "/audit/", "/dashboard", "/approval-rules/"]) {
      expect(canOpen(path, CASHIER)).toBe(false);
    }
    expect(canOpen("/checkout/", CASHIER)).toBe(true);
    expect(canOpen("/settings", CASHIER)).toBe(true);
    expect(openToAll("/profile/")).toBe(true);
  });

  it("refuses a page with no rule", () => {
    expect(canOpen("/something-new/", CASHIER)).toBe(false);
    expect(firstAllowed(CASHIER)).toBe("/checkout/");
    expect(firstAllowed(["inventory.stock.adjust"])).toBe("/products/");
  });

  it("has a rule for every page inside the signed-in shell", () => {
    const app = join(import.meta.dirname, "../../app");
    const pages = readdirSync(app, { withFileTypes: true })
      .filter((d) => d.isDirectory())
      .filter((d) => readFileSync(join(app, d.name, "page.js"), "utf8").includes("SignedInShell"))
      .map((d) => `/${d.name}/`);
    expect(pages.length).toBeGreaterThan(20);
    expect(pages.filter((path) => !PAGE_ACCESS[path])).toEqual([]);
  });
});
