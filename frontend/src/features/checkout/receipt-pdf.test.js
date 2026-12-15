import { describe, expect, it, vi } from "vitest";

import { buildReceiptPdf, escapePdf, toPdfText, wrapLine } from "./receipt-pdf";
import { shareFile, shareReceiptPdf } from "./receipt-share";

const asText = (bytes) => Buffer.from(bytes).toString("latin1");
const sale = {
  receipt_no: "T1-0007", currency: "GHS", created_at: "2026-12-15T10:00:00Z", total: "20.00", subtotal: "20.00",
  lines: [{ name: "Bread (sliced)", quantity: "1", unit_price: "20.00", line_total: "20.00" }],
  tenders: [{ method: "cash", amount: "20.00" }],
};

describe("toPdfText", () => {
  it("keeps plain and Latin-1 text, maps look-alikes, and replaces the rest", () => {
    expect(toPdfText("Café · GHS 5")).toBe("Café · GHS 5");
    expect(toPdfText("a–b ’ ₵")).toBe("a-b ' GHS ");
    expect(toPdfText("日本")).toBe("??");
  });
});

describe("escapePdf and wrapLine", () => {
  it("escapes the three characters a PDF string treats as special", () => {
    expect(escapePdf("a(b)c\\d")).toBe("a\\(b\\)c\\\\d");
  });
  it("breaks long lines at spaces, and words that are too long anywhere", () => {
    expect(wrapLine("one two three four", 9)).toEqual(["one two", "three", "four"]);
    expect(wrapLine("abcdefghijkl", 5)).toEqual(["abcde", "fghij", "kl"]);
    expect(wrapLine("short", 20)).toEqual(["short"]);
  });
});

describe("buildReceiptPdf", () => {
  const pdf = buildReceiptPdf("Demo Shop\nTel 024\n\nReceipt T1-0007\nTotal GHS 20.00 (cash)", { title: "Receipt T1-0007" });
  const text = asText(pdf);

  it("is a PDF with its text, the right page width and a cross-reference table that points at every object", () => {
    expect(text.startsWith("%PDF-1.4")).toBe(true);
    expect(text.trimEnd().endsWith("%%EOF")).toBe(true);
    expect(text).toContain("(Total GHS 20.00 \\(cash\\)) Tj");
    expect(text).toContain("/MediaBox [0 0 226.77 ");
    const start = Number(/startxref\n(\d+)/.exec(text)[1]);
    expect(text.slice(start, start + 4)).toBe("xref");
    const entries = text.slice(start).split("\n").filter((l) => /^\d{10} 00000 n $/.test(l));
    expect(entries).toHaveLength(6);
    entries.forEach((entry, i) => expect(text.slice(Number(entry.slice(0, 10))).startsWith(`${i + 1} 0 obj`)).toBe(true));
  });

  it("uses the 58 mm width for narrow paper", () => {
    expect(asText(buildReceiptPdf("x", { paper: "58mm" }))).toContain("/MediaBox [0 0 164.41 ");
  });

  it("puts a logo in as a JPEG image, centred above the text, and not otherwise", () => {
    expect(text).not.toContain("/Subtype /Image");
    const jpeg = Uint8Array.from([0xff, 0xd8, 0xff, 0xd9]);
    const withLogo = asText(buildReceiptPdf("Shop", { logo: { jpeg, width: 100, height: 50 } }));
    expect(withLogo).toContain("/Filter /DCTDecode");
    expect(withLogo).toContain("/Im1 Do");
    expect(withLogo).toContain("/XObject << /Im1 7 0 R >>");
    const start = Number(/startxref\n(\d+)/.exec(withLogo)[1]);
    const entries = withLogo.slice(start).split("\n").filter((l) => /^\d{10} 00000 n $/.test(l));
    expect(entries).toHaveLength(7);
  });
});

describe("shareFile", () => {
  const file = new File([Uint8Array.of(1)], "r.pdf", { type: "application/pdf" });
  it("hands the file to the share sheet where the browser can", async () => {
    const nav = { share: vi.fn().mockResolvedValue(), canShare: () => true };
    const save = vi.fn();
    expect(await shareFile(file, { title: "R", nav, save })).toBe("shared");
    expect(nav.share).toHaveBeenCalledWith({ files: [file], title: "R" });
    expect(save).not.toHaveBeenCalled();
  });
  it("saves it where files cannot be shared", async () => {
    const save = vi.fn();
    expect(await shareFile(file, { nav: { share: () => {}, canShare: () => false }, save })).toBe("saved");
    expect(await shareFile(file, { nav: {}, save })).toBe("saved");
    expect(save).toHaveBeenCalledTimes(2);
  });
  it("reports a cancelled share and saves when the share is refused", async () => {
    const save = vi.fn();
    const cancel = { share: () => Promise.reject(Object.assign(new Error(), { name: "AbortError" })), canShare: () => true };
    expect(await shareFile(file, { nav: cancel, save })).toBe("cancelled");
    expect(save).not.toHaveBeenCalled();
    const refuse = { share: () => Promise.reject(new Error("no")), canShare: () => true };
    expect(await shareFile(file, { nav: refuse, save })).toBe("saved");
  });
});

describe("shareReceiptPdf", () => {
  it("shares a PDF named after the receipt, and works without a logo", async () => {
    const nav = { share: vi.fn().mockResolvedValue(), canShare: () => true };
    const outcome = await shareReceiptPdf(sale, { business_name: "Demo Shop", receipt_paper: "80mm" }, { nav, makeLogo: async () => null });
    expect(outcome).toBe("shared");
    const shared = nav.share.mock.calls[0][0];
    expect(shared.files[0].name).toBe("receipt-T1-0007.pdf");
    expect(shared.files[0].type).toBe("application/pdf");
    expect(asText(new Uint8Array(await shared.files[0].arrayBuffer()))).toContain("Receipt T1-0007");
  });
  it("falls back to the text when the PDF cannot be made", async () => {
    const nav = { share: vi.fn().mockResolvedValue(), canShare: undefined };
    const outcome = await shareReceiptPdf(sale, {}, { nav, makeLogo: async () => { throw new Error("x"); } });
    expect(outcome).toBe("shared");
    expect(nav.share.mock.calls[0][0].text).toContain("Receipt T1-0007");
  });
});
