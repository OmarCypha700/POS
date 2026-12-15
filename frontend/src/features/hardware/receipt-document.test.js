import { describe, expect, it } from "vitest";

import { pair, refundDocument, saleDocument, testDocument } from "./receipt-document";

const CONTEXT = {
  business_name: "Ama's Shop",
  business_phone: "0244000111",
  branch_code: "MAIN",
  register_code: "R1",
  timezone: "Africa/Accra",
  receipt_footer: "Thank you",
  receipt_paper: "80mm",
};

const SALE = {
  receipt_no: "MAIN-R1-0001",
  created_at: "2026-12-08T10:15:00Z",
  currency: "GHS",
  lines: [
    { id: "1", name: "Milo 400g", quantity: "2", unit_price: "35.00", line_total: "70.00" },
    { id: "2", name: "Sugar", quantity: "1", unit_price: "12.50", line_total: "12.50" },
  ],
  subtotal: "82.50",
  total: "82.50",
  tenders: [
    { id: "a", method: "cash", amount: "50.00" },
    { id: "b", method: "momo", amount: "32.50", reference: "MM123" },
  ],
  change: "0",
};

const texts = (doc) => doc.lines.map((l) => (l.rule ? "---" : l.text));

describe("two columns", () => {
  it("fills the line, or puts the right side under a long left side", () => {
    expect(pair("Total", "GHS 5.00", 20)).toEqual(["Total       GHS 5.00"]);
    expect(pair("A very long product name here", "GHS 5.00", 20)).toEqual([
      "A very long product name here",
      "            GHS 5.00",
    ]);
  });
});

describe("sale receipt for a network printer", () => {
  it("has the same content as the receipt on screen, in 48 columns", () => {
    const doc = saleDocument(SALE, CONTEXT);
    expect(doc).toMatchObject({ paper: "80mm", cut: true, drawer: false });
    const lines = texts(doc);
    expect(lines.slice(0, 4)).toEqual(["Ama's Shop", "Tel 0244000111", "MAIN - R1", ""]);
    expect(lines).toContain(`Receipt${" ".repeat(48 - 7 - 12)}MAIN-R1-0001`);
    expect(lines).toContain("Milo 400g");
    expect(lines).toContain(`  2 x GHS 35.00${" ".repeat(48 - 15 - 9)}GHS 70.00`);
    expect(lines).toContain(`Total${" ".repeat(48 - 5 - 9)}GHS 82.50`);
    expect(lines).toContain(`Mobile money*${" ".repeat(48 - 13 - 9)}GHS 32.50`);
    expect(lines).toContain("Ref MM123");
    expect(lines).toContain(`Change${" ".repeat(48 - 6 - 8)}GHS 0.00`); // shown even when none, as on screen
    expect(lines).toContain("* Recorded by the cashier, not verified by this app.");
    expect(lines.at(-1)).toBe("Thank you");
    for (const line of doc.lines) if (/ {2}GHS /.test(line.text ?? "")) expect(line.text.length).toBeLessThanOrEqual(48);
    expect(doc.lines.find((l) => l.text === "Ama's Shop")).toMatchObject({ align: "center", bold: true, size: "large" });
  });

  it("fits 58 mm paper, marks a copy and asks for the drawer", () => {
    const doc = saleDocument(SALE, { ...CONTEXT, receipt_paper: "58mm" }, {
      copy: true,
      at: "2026-12-08T11:00:00Z",
      drawer: true,
    });
    expect(doc.paper).toBe("58mm");
    expect(doc.drawer).toBe(true);
    expect(doc.lines[0]).toMatchObject({ text: "COPY · printed again 08/12/2026, 11:00", bold: true });
    // Two-column lines are laid out to fit the paper; long free text (copy line, footnote) is wrapped by the printer module.
    for (const line of doc.lines) if (/ {2}GHS /.test(line.text ?? "")) expect(line.text.length).toBeLessThanOrEqual(32);
    expect(texts(doc)).toContain(`Total${" ".repeat(32 - 5 - 9)}GHS 82.50`);
  });

  it("shows change and the customer's balance", () => {
    const doc = saleDocument(
      { ...SALE, tenders: [{ id: "c", method: "cash", amount: "100.00" }], change: "17.50", customer_name: "Kofi" },
      CONTEXT,
      { customerOwes: "-5.00" },
    );
    const lines = texts(doc);
    expect(lines).toContain(`Change${" ".repeat(48 - 6 - 9)}GHS 17.50`);
    expect(lines).toContain(`In credit${" ".repeat(48 - 9 - 8)}GHS 5.00`);
  });
});

describe("refund receipt and test page", () => {
  it("prints a refund like the screen", () => {
    const doc = refundDocument(
      {
        kind: "return",
        receipt_no: "MAIN-R1-R0001",
        sale_receipt_no: "MAIN-R1-0001",
        created_at: "2026-12-08T12:00:00Z",
        currency: "GHS",
        lines: [{ id: "1", name: "Milo 400g", quantity: "1", amount: "35.00", restock: true }],
        refund_total: "35.00",
        refunds: [{ id: "r", method: "cash", amount: "35.00" }],
        reason: "Damaged",
      },
      CONTEXT,
    );
    const lines = texts(doc);
    expect(lines).toContain("RETURN - REFUND");
    expect(lines).toContain(`Refunded${" ".repeat(48 - 8 - 9)}GHS 35.00`);
    expect(lines).toContain("Reason: Damaged");
  });

  it("has a ruler as wide as the paper", () => {
    const doc = testDocument({ ...CONTEXT, receipt_paper: "58mm" }, { now: new Date("2026-12-08T09:00:00Z") });
    const lines = texts(doc);
    expect(lines).toContain("PRINTER TEST PAGE");
    expect(lines).toContain("12345678901234567890123456789012");
    expect(doc.cut).toBe(true);
  });
});

describe("the shop logo (step 29.6b)", () => {
  const raster = { width: 16, height: 2, data: "/wAP8A==" };

  it("is the first line of a sale, a refund and the test page, centred, when there is one", () => {
    const withLogo = { ...CONTEXT, receipt_logo_raster: raster };
    const reversal = {
      kind: "void", receipt_no: "R-1", sale_receipt_no: "S-1", created_at: "2026-12-08T10:15:00Z", currency: "GHS",
      lines: [{ id: "1", name: "Sugar", quantity: "1", amount: "12.50", restock: true }],
      refund_total: "12.50", refunds: [{ method: "cash", amount: "12.50" }], reason: "Wrong item",
    };
    for (const doc of [saleDocument(SALE, withLogo), refundDocument(reversal, withLogo), testDocument(withLogo)]) {
      expect(doc.lines[0]).toEqual({ image: raster, align: "center" });
    }
  });

  it("leaves a receipt exactly as it was when there is no logo", () => {
    const plain = saleDocument(SALE, CONTEXT);
    expect(plain.lines.some((line) => line.image)).toBe(false);
    expect(saleDocument(SALE, { ...CONTEXT, receipt_logo_raster: null })).toEqual(plain);
    expect(saleDocument(SALE, { ...CONTEXT, receipt_logo: "data:image/png;base64,AAAA" })).toEqual(plain);
  });

  it("puts the logo above the copy line and the business name", () => {
    const doc = saleDocument(SALE, { ...CONTEXT, receipt_logo_raster: raster }, { copy: true, at: "2026-12-09T09:00:00Z" });
    expect(doc.lines[0].image).toBeTruthy();
    expect(doc.lines[1].bold).toBe(true);
  });
});
