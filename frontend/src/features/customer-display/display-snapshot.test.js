import { describe, expect, it } from "vitest";

import { cartTotals } from "@/features/checkout/cart";
import { newPayment, paymentSummary } from "@/features/checkout/payments";

import { allowList, buildSnapshot, IDLE_SNAPSHOT, thanksSnapshot } from "./display-snapshot";

const CUR = "GHS";
const bread = { variant_id: "v1", name: "Bread (sliced)", price: "12.00", cost_price: "7.00", on_hand: "18", supplier: "Kofi Bakery" };
const milk = { variant_id: "v2", name: "Milk 1L", price: "8.00", cost_price: "5.00", on_hand: "3" };

function snapshot({ cart, rows = [], saleDiscount = null, qrUrl } = {}) {
  const totals = cartTotals(cart, "0", CUR, saleDiscount);
  const payment = paymentSummary(totals.total, rows, CUR);
  return buildSnapshot({ cart, totals, payment, currency: CUR, qrUrl });
}
const row = (method, amount) => ({ ...newPayment(method, amount) });

describe("phases", () => {
  it("is idle with nothing in the cart", () => {
    expect(snapshot({ cart: [] })).toEqual(IDLE_SNAPSHOT);
  });
  it("is selling while items are added and nothing is paid", () => {
    const s = snapshot({ cart: [{ item: bread, quantity: "1" }, { item: milk, quantity: "1" }] });
    expect(s.phase).toBe("selling");
    expect(s.total).toBe("20.00");
    expect(s.items.map((i) => i.name)).toEqual(["Bread (sliced)", "Milk 1L"]);
    expect(s.payments).toEqual([]);
  });
  it("is paying with the amount still to pay while the payment is short", () => {
    const s = snapshot({ cart: [{ item: bread, quantity: "2" }], rows: [row("cash", "10")] });
    expect(s.phase).toBe("paying");
    expect(s.paid).toBe("10.00");
    expect(s.due).toBe("14.00");
    expect(s.change).toBeUndefined();
  });
  it("is paid with the change once the payment covers the total", () => {
    const s = snapshot({ cart: [{ item: bread, quantity: "1" }, { item: milk, quantity: "1" }], rows: [row("cash", "50")] });
    expect(s.phase).toBe("paid");
    expect(s.paid).toBe("50.00");
    expect(s.change).toBe("30.00");
    expect(s.due).toBeUndefined();
    expect(s.payments).toEqual([{ label: "Cash", amount: "50.00" }]);
  });
  it("shows a split payment line by line", () => {
    const s = snapshot({ cart: [{ item: bread, quantity: "1" }], rows: [row("momo", "5"), row("cash", "7")] });
    expect(s.payments.map((p) => p.label)).toEqual(["Mobile money", "Cash"]);
    expect(s.phase).toBe("paid");
  });
  it("makes a thank-you screen with only the total", () => {
    expect(thanksSnapshot({ total: "20", currency: CUR })).toEqual({ v: 1, phase: "thanks", currency: "GHS", total: "20.00" });
  });
});

describe("discounts and quantities", () => {
  it("shows a line discount and the discount total", () => {
    const s = snapshot({ cart: [{ item: bread, quantity: "2", discount: { type: "percent", value: "10" } }] });
    expect(s.items[0]).toMatchObject({ quantity: "2", unit_price: "12.00", line_total: "21.60", discount: "2.40" });
    expect(s.subtotal).toBe("24.00");
    expect(s.discount_total).toBe("2.40");
    expect(s.total).toBe("21.60");
  });
  it("shows an unfinished quantity as 0 rather than failing", () => {
    expect(snapshot({ cart: [{ item: bread, quantity: "" }] }).items[0].quantity).toBe("0");
  });
});

describe("the allow-list", () => {
  it("never carries cost prices, stock, suppliers or other fields of the item", () => {
    const s = snapshot({ cart: [{ item: bread, quantity: "1" }] });
    const text = JSON.stringify(s);
    for (const secret of ["cost_price", "7.00", "on_hand", "Kofi Bakery", "supplier", "variant_id"]) {
      expect(text).not.toContain(secret);
    }
    expect(Object.keys(s.items[0]).sort()).toEqual(["line_total", "name", "quantity", "unit_price"]);
  });
  it("cannot carry the customer, whoever puts them in", () => {
    const smuggled = {
      v: 1,
      phase: "selling",
      currency: "GHS",
      customer: { name: "Esi Owusu", owed: "40.00" },
      customer_name: "Esi Owusu",
      seller: "Ama Mensah",
      receipt_no: "R-1",
      warning: "Only 3 in stock",
      items: [{ name: "Bread", quantity: "1", unit_price: "12.00", line_total: "12.00", customer: "Esi Owusu", cost_price: "7" }],
      payments: [{ label: "Cash", amount: "12.00", reference: "TXN99", approver: "Kwame" }],
      total: "12.00",
    };
    const cleaned = allowList(smuggled);
    const text = JSON.stringify(cleaned);
    for (const secret of ["Esi", "Ama", "R-1", "Only 3", "TXN99", "Kwame", "cost_price", "owed"]) {
      expect(text).not.toContain(secret);
    }
    expect(Object.keys(cleaned).sort()).toEqual(["currency", "items", "payments", "phase", "total", "v"]);
  });
  it("turns anything unusable into the idle screen", () => {
    for (const bad of [null, undefined, "x", 3, {}, { v: 2, phase: "selling" }, { v: 1, phase: "hacked" }]) {
      expect(allowList(bad)).toEqual(IDLE_SNAPSHOT);
    }
  });
  it("limits the length of names and the number of lines", () => {
    const long = "x".repeat(500);
    const cleaned = allowList({ v: 1, phase: "selling", items: Array.from({ length: 300 }, () => ({ name: long })) });
    expect(cleaned.items).toHaveLength(200);
    expect(cleaned.items[0].name).toHaveLength(120);
  });
  it("lets only an ordinary web address become the QR code", () => {
    const base = { v: 1, phase: "paying" };
    expect(allowList({ ...base, qr_url: "https://checkout.paystack.com/abc" }).qr_url).toBe("https://checkout.paystack.com/abc");
    for (const url of ["javascript:alert(1)", "data:text/html,x", "file:///c:/x", "not a url"]) {
      expect(allowList({ ...base, qr_url: url }).qr_url).toBeUndefined();
    }
  });
  it("shows the QR code only until the sale is paid", () => {
    const cart = [{ item: bread, quantity: "1" }];
    expect(snapshot({ cart, rows: [row("momo", "5")], qrUrl: "https://pay.example/x" }).qr_url).toBe("https://pay.example/x");
    expect(snapshot({ cart, rows: [row("momo", "12")], qrUrl: "https://pay.example/x" }).qr_url).toBeUndefined();
  });
});
