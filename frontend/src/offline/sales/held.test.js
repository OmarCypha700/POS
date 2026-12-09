import { afterEach, describe, expect, it } from "vitest";

import { openTenantDb } from "../db";
import { createDexieRepository } from "../repo/dexie";
import { closeRepos, CONTEXT, freshRepo, MILO } from "../test-support";
import { clearHeld, discardHeld, heldSales, holdSale, refreshHeldCart } from "./held";

afterEach(closeRepos);

const cart = [{ item: MILO, quantity: "2", discount: { type: "percent", value: "5" } }];

describe("held sales (step 4.3)", () => {
  it("parks a cart, keeps it until it is done with, and sends nothing", async () => {
    const repo = freshRepo();
    const held = await holdSale(repo, {
      context: { ...CONTEXT, user_name: "Yaw" }, cart, customer: { id: "c1", name: "Ama", owed: "5" },
      saleDiscount: { type: "amount", value: "1" }, total: "65.50",
    });
    expect(held).toMatchObject({ register_id: CONTEXT.register_id, held_by: "Yaw", total: "65.50", count: 1 });
    expect(held.customer).toEqual({ id: "c1", name: "Ama" });
    expect(await heldSales(repo, CONTEXT.register_id)).toHaveLength(1);
    expect(await repo.count("outbox")).toBe(0); // not a sale: nothing to send

    const kept = await repo.get("held_sales", held.id);
    expect(kept.cart[0]).toMatchObject({ quantity: "2", discount: { type: "percent", value: "5" } });
    await discardHeld(repo, held.id); // the till does this once the sale is completed
    expect(await heldSales(repo, CONTEXT.register_id)).toEqual([]);
  });

  it("survives a reload of the app", async () => {
    const name = `held-reload-${Math.random().toString(36).slice(2)}`;
    const first = createDexieRepository(openTenantDb(name));
    await holdSale(first, { context: CONTEXT, cart, total: "66.50" });
    await first.close();
    const second = createDexieRepository(openTenantDb(name));
    const [held] = await heldSales(second, CONTEXT.register_id);
    expect(held.cart[0].item.name).toBe("Milo 400g");
    await second.close();
  });

  it("lists only this till's, oldest first, and clears them at shift close", async () => {
    const repo = freshRepo();
    let t = 1_000;
    const now = () => (t += 1_000);
    const a = await holdSale(repo, { context: CONTEXT, cart, total: "1", now });
    await holdSale(repo, { context: { ...CONTEXT, register_id: "other" }, cart, total: "2", now });
    const c = await holdSale(repo, { context: CONTEXT, cart, total: "3", now });
    expect((await heldSales(repo, CONTEXT.register_id)).map((h) => h.id)).toEqual([a.id, c.id]);
    await discardHeld(repo, a.id);
    expect(await clearHeld(repo, CONTEXT.register_id)).toBe(1);
    expect(await heldSales(repo, "other")).toHaveLength(1);
  });

  it("refuses an empty cart", async () => {
    await expect(holdSale(freshRepo(), { context: CONTEXT, cart: [], total: "0" })).rejects.toThrow(/nothing/);
  });

  it("brings prices up to date and drops products no longer sold", () => {
    const sugar = { ...MILO, variant_id: "v-sugar", name: "Sugar", price: "12.0000" };
    const current = new Map([[MILO.variant_id, { ...MILO, price: "36.0000" }]]);
    const result = refreshHeldCart([...cart, { item: sugar, quantity: "1", discount: null }], current);
    expect(result.cart).toHaveLength(1);
    expect(result.cart[0].item.price).toBe("36.0000");
    expect(result.cart[0].discount).toEqual({ type: "percent", value: "5" });
    expect(result.repriced).toEqual(["Milo 400g"]);
    expect(result.removed).toEqual(["Sugar"]);
  });
});
