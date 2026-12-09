import { describe, expect, it, vi } from "vitest";

import { receiptHeader, receiptText, shareReceipt } from "./receipt-text";

const CONTEXT = {
  business_name: "Demo Provisions",
  branch_address: "Market Road, Accra",
  business_phone: "024 000 1111",
  business_tin: "C0001234567",
  receipt_footer: "Thank you for buying!",
  timezone: "Africa/Accra",
};

const SALE = {
  receipt_no: "MAIN-R1-332A-000007",
  created_at: "2026-12-02T16:13:22.000Z",
  currency: "GHS",
  total: "70.00",
  change: "0.00",
  customer_name: "Ama Serwaa",
  lines: [{ id: "l1", name: "Milo 400g", quantity: "2", unit_price: "35.00", line_total: "70.00" }],
  tenders: [
    { id: "t1", method: "cash", amount: "20.00", change: "0.00" },
    { id: "t2", method: "credit", amount: "30.00" },
    { id: "t3", method: "momo", amount: "20.00", reference: "MP123" },
  ],
};

describe("receipt as text", () => {
  it("has the business details, lines, payments and footer", () => {
    expect(receiptText(SALE, CONTEXT, { customerOwes: "30.00" })).toBe(
      [
        "Demo Provisions",
        "Market Road, Accra",
        "Tel 024 000 1111",
        "TIN C0001234567",
        "",
        "Receipt MAIN-R1-332A-000007",
        "02/12/2026, 16:13",
        "",
        "Milo 400g",
        "  2 x GHS 35.00 = GHS 70.00",
        "--------",
        "Total GHS 70.00",
        "Cash GHS 20.00",
        "On credit GHS 30.00",
        "Mobile money* GHS 20.00 (Ref MP123)",
        "Customer Ama Serwaa",
        "Now owes GHS 30.00",
        "* Recorded by the cashier, not verified by this app.",
        "",
        "Thank you for buying!",
      ].join("\n"),
    );
  });

  it("leaves out what is not set, and shows change for cash", () => {
    const sale = {
      ...SALE, customer_name: null, tenders: undefined, tendered: "100.00", change: "30.00",
    };
    const text = receiptText(sale, { business_name: "Kiosk" });
    expect(text.split("\n").slice(0, 2)).toEqual(["Kiosk", ""]);
    expect(text).toContain("Cash GHS 100.00\nChange GHS 30.00");
    expect(text).not.toMatch(/TIN|Tel|Customer|not verified/);
  });

  it("uses the business's timezone for the date", () => {
    expect(receiptText(SALE, { ...CONTEXT, timezone: "Asia/Tokyo" })).toContain("03/12/2026, 01:13");
  });

  it("shows discounts and what the customer saved (step 4.3)", () => {
    const sale = {
      ...SALE,
      customer_name: null,
      subtotal: "70.00",
      discount_total: "10.00",
      total: "60.00",
      sale_discount: { type: "amount", value: "3", amount: "3.00" },
      lines: [{ ...SALE.lines[0], discount: { type: "percent", value: "10" }, line_discount: "7.00" }],
      tenders: [{ id: "t1", method: "cash", amount: "60.00", change: "0.00" }],
    };
    const text = receiptText(sale, {});
    expect(text).toContain("  2 x GHS 35.00 = GHS 70.00\n  Discount 10% -GHS 7.00");
    expect(text).toContain("Subtotal GHS 70.00\nSale discount GHS 3.00 -GHS 3.00\nYou saved GHS 10.00\nTotal GHS 60.00");
    expect(receiptText(SALE, {})).not.toContain("saved"); // sales without discounts unchanged
  });

  it("header skips blank details", () => {
    expect(receiptHeader({ business_name: "Kiosk", branch_address: "  ", business_tin: "" })).toEqual(["Kiosk"]);
  });
});

describe("sharing a receipt", () => {
  it("uses the share sheet when there is one", async () => {
    const nav = { share: vi.fn(async () => {}), canShare: () => true };
    await expect(shareReceipt("hello", { nav })).resolves.toBe("shared");
    expect(nav.share).toHaveBeenCalledWith({ title: "Receipt", text: "hello" });
  });

  it("does nothing more when the person closes the share sheet", async () => {
    const abort = Object.assign(new Error("closed"), { name: "AbortError" });
    const nav = { share: vi.fn(async () => { throw abort; }), clipboard: { writeText: vi.fn() } };
    await expect(shareReceipt("hello", { nav })).resolves.toBe("cancelled");
    expect(nav.clipboard.writeText).not.toHaveBeenCalled();
  });

  it("copies the text where sharing is missing or fails", async () => {
    const copy = { clipboard: { writeText: vi.fn(async () => {}) } };
    await expect(shareReceipt("hello", { nav: copy })).resolves.toBe("copied");
    const failing = { share: vi.fn(async () => { throw new Error("no"); }), ...copy };
    await expect(shareReceipt("hello", { nav: failing })).resolves.toBe("copied");
    expect(copy.clipboard.writeText).toHaveBeenCalledTimes(2);
  });

  it("says so when it can do neither", async () => {
    await expect(shareReceipt("hello", { nav: {} })).rejects.toThrow(/Print/);
  });
});

describe("a payment the provider confirmed (step 6.3)", () => {
  it("prints who confirmed it and the reference, without the recorded-by-cashier star", () => {
    const sale = {
      ...SALE,
      confirmed_by: "Paystack",
      tenders: [{ id: "t1", method: "momo", amount: "70.00", reference: "acp_9", payment_attempt_id: "a9" }],
    };
    const text = receiptText(sale, CONTEXT);
    expect(text).toContain("Confirmed by Paystack, reference acp_9");
    expect(text).not.toContain("*");
  });
});
