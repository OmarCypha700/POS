import { afterEach, describe, expect, it } from "vitest";

import { recordSale } from "@/offline/sales/record-sale";
import { closeRepos, CONTEXT, freshRepo, MILO } from "@/offline/test-support";

import { setupProgress } from "./getting-started";

afterEach(closeRepos);

const done = (steps) => Object.fromEntries(steps.map((s) => [s.id, s.done]));

describe("getting started", () => {
  it("guides a new owner from details to a first sale", async () => {
    const repo = freshRepo();
    expect(done(await setupProgress(repo, { business_phone: "", branch_address: " " }))).toEqual({
      details: false, products: false, sale: false,
    });
    const withDetails = { ...CONTEXT, business_phone: "024 000 1111" };
    await repo.put("products", { id: MILO.product_id, name: "Milo", server_version: 1 });
    expect(done(await setupProgress(repo, withDetails))).toEqual({ details: true, products: true, sale: false });
    await recordSale({ repo, context: CONTEXT, cart: [{ item: MILO, quantity: "1" }], tendered: "35" });
    expect(done(await setupProgress(repo, withDetails))).toEqual({ details: true, products: true, sale: true });
  });

  it("an address alone counts as business details", async () => {
    const steps = await setupProgress(freshRepo(), { branch_address: "Makola Market" });
    expect(done(steps).details).toBe(true);
  });
});
