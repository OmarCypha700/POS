import { describe, expect, it } from "vitest";

import {
  addChosen,
  copyName,
  fitProblems,
  formToLayout,
  givenText,
  isPlanRefusal,
  labelCount,
  labelsText,
  layoutToForm,
  pageCount,
  perPage,
  priceChangeText,
  printBody,
  removeChosen,
  setCopies,
  sizeText,
  staleText,
  variantRows,
  withoutBarcode,
} from "./labels-logic";

const fields = {
  business_name: { show: true, size: 6 },
  product_name: { show: true, size: 8 },
  variant: { show: true, size: 7 },
  price: { show: true, size: 16 },
  unit: { show: true, size: 6 },
  sku: { show: false, size: 6 },
  text: { show: false, size: 6, value: "" },
  barcode: { show: true, type: "auto", height_mm: 10, digits: true },
};
const sheet = {
  kind: "sheet",
  page: { width_mm: 210, height_mm: 297 },
  label: { width_mm: 63.5, height_mm: 38.1 },
  columns: 3,
  rows: 7,
  margin_top_mm: 15.15,
  margin_left_mm: 7.25,
  gap_x_mm: 2.5,
  gap_y_mm: 0,
  padding_mm: 1.5,
  dpi: null,
  fields,
};
const roll = {
  kind: "roll",
  page: { width_mm: 50, height_mm: 30 },
  label: { width_mm: 50, height_mm: 30 },
  columns: 1,
  rows: 1,
  margin_top_mm: 0,
  margin_left_mm: 0,
  gap_x_mm: 0,
  gap_y_mm: 0,
  padding_mm: 1.5,
  dpi: 203,
  fields,
};

describe("template sizes", () => {
  it("counts labels a page and describes the size", () => {
    expect(perPage(sheet)).toBe(21);
    expect(perPage(roll)).toBe(1);
    expect(sizeText(sheet)).toBe("63.5 × 38.1 mm, 21 a sheet");
    expect(sizeText(roll)).toBe("50 × 30 mm, label printer 203 dpi");
  });

  it("counts sheets with a start position on a part-used sheet", () => {
    expect(pageCount(sheet, 21, 1)).toBe(1);
    expect(pageCount(sheet, 21, 2)).toBe(2);
    expect(pageCount(sheet, 5, 17)).toBe(1);
    expect(pageCount(sheet, 6, 17)).toBe(2);
    expect(pageCount(roll, 7, 5)).toBe(7);
    expect(pageCount(sheet, 0, 1)).toBe(0);
  });
});

describe("choosing products", () => {
  const plain = {
    name: "Milo 400g",
    variant_id: "v1",
    price: "35.0000",
    currency: "GHS",
    barcodes: [],
    is_active: true,
    variants: [{ id: "v1", name: "", is_active: true }],
  };
  const sized = {
    name: "Coke",
    variant_id: "c1",
    is_active: true,
    variants: [
      { id: "c1", name: "500ml", price: "5.00", currency: "GHS", barcodes: ["5449000000996"], is_active: true },
      { id: "c2", name: "1.5L", price: "12.00", currency: "GHS", barcodes: [], is_active: false },
    ],
  };

  it("lists a product without sizes once and each size of a sized product", () => {
    expect(variantRows(plain)).toEqual([
      { id: "v1", name: "Milo 400g", price: "35.0000", currency: "GHS", barcodes: [], active: true },
    ]);
    const rows = variantRows(sized);
    expect(rows.map((r) => [r.id, r.name, r.active])).toEqual([
      ["c1", "Coke 500ml", true],
      ["c2", "Coke 1.5L", false],
    ]);
  });

  it("adds without duplicates, keeps copies, removes", () => {
    let chosen = addChosen([], variantRows(plain));
    chosen = setCopies(chosen, "v1", "3");
    chosen = addChosen(chosen, [...variantRows(plain), ...variantRows(sized)]);
    expect(chosen.map((c) => [c.id, c.copies])).toEqual([
      ["v1", "3"],
      ["c1", 1],
      ["c2", 1],
    ]);
    expect(labelCount(chosen)).toBe(5);
    expect(labelCount(setCopies(chosen, "c1", "x"))).toBe(4);
    expect(removeChosen(chosen, "c1").map((c) => c.id)).toEqual(["v1", "c2"]);
  });

  it("finds the chosen products that have no barcode", () => {
    const chosen = addChosen([], [...variantRows(plain), ...variantRows(sized)]);
    expect(withoutBarcode(chosen).map((c) => c.id)).toEqual(["v1", "c2"]);
    // From the out-of-date list the barcodes are not known: never offered.
    expect(withoutBarcode(addChosen([], [{ id: "z", name: "Z" }]).filter((c) => Array.isArray(c.barcodes)))).toEqual([]);
  });
});

describe("the print request", () => {
  const chosen = [
    { id: "a", name: "A", copies: "2" },
    { id: "b", name: "B", copies: 1 },
  ];

  it("builds the body", () => {
    expect(printBody({ template: "t", branch: "b1", chosen, startPosition: "4", layout: sheet })).toEqual({
      body: {
        template: "t",
        branch: "b1",
        start_position: 4,
        lines: [
          { variant: "a", copies: 2 },
          { variant: "b", copies: 1 },
        ],
      },
    });
    // A label printer has no start position.
    expect(printBody({ template: "t", branch: "b1", chosen, startPosition: "9", layout: roll }).body.start_position).toBe(1);
  });

  it("says what is wrong instead", () => {
    const base = { template: "t", branch: "b1", chosen, startPosition: "1", layout: sheet };
    expect(printBody({ ...base, template: "" }).problem).toBe("Choose a template.");
    expect(printBody({ ...base, chosen: [] }).problem).toBe("Choose at least one product.");
    expect(printBody({ ...base, chosen: [{ id: "a", name: "A", copies: "0" }] }).problem).toMatch(/Copies of A/);
    expect(printBody({ ...base, chosen: [{ id: "a", name: "A", copies: "101" }] }).problem).toMatch(/1 to 100/);
    expect(printBody({ ...base, chosen: [{ id: "a", name: "A", copies: "1.5" }] }).problem).toMatch(/whole number/);
    expect(printBody({ ...base, startPosition: "22" }).problem).toBe("Start position must be a whole number from 1 to 21.");
    const many = Array.from({ length: 21 }, (_, i) => ({ id: `v${i}`, name: `V${i}`, copies: "100" }));
    expect(printBody({ ...base, chosen: many }).problem).toBe("Print at most 2000 labels at a time.");
  });
});

describe("messages", () => {
  it("lists the products that do not fit", () => {
    const error = {
      code: "label_does_not_fit",
      body: { problems: [{ variant: "a", name: "Rice", problem: "The barcode is too wide for the label." }] },
    };
    expect(fitProblems(error)).toEqual(["Rice: The barcode is too wide for the label."]);
    expect(fitProblems({ code: "other" })).toEqual([]);
  });

  it("counts labels and barcodes given in words", () => {
    expect(labelsText(1)).toBe("1 label");
    expect(labelsText(9)).toBe("9 labels");
    expect(givenText({ given: [{}], skipped: [] })).toBe("1 product now has an in-store barcode.");
    expect(givenText({ given: [{}, {}], skipped: [{}] })).toBe("2 products now have in-store barcodes. 1 already had one.");
  });

  it("recognises the plan refusal", () => {
    expect(isPlanRefusal({ code: "entitlement_exceeded", body: { entitlement: "features.labels" } })).toBe(true);
    expect(isPlanRefusal({ code: "entitlement_exceeded", body: { entitlement: "limits.branches" } })).toBe(false);
  });

  it("words the out-of-date prompt and price change", () => {
    expect(staleText(0)).toBe("");
    expect(staleText(1)).toBe("1 label now shows an old price.");
    expect(staleText(4)).toBe("4 labels now show an old price.");
    const format = (v, c) => `${c} ${Number(v).toFixed(2)}`;
    expect(priceChangeText({ printed_price: "10", current_price: "12.5", currency: "GHS" }, format)).toBe(
      "GHS 10.00 → GHS 12.50",
    );
  });
});

describe("the template form", () => {
  it("round-trips a layout", () => {
    expect(formToLayout(layoutToForm(sheet))).toEqual({ layout: sheet });
    expect(formToLayout(layoutToForm(roll)).layout).toEqual({
      kind: "roll",
      label: roll.label,
      padding_mm: 1.5,
      fields,
      dpi: 203,
    });
  });

  it("refuses what is not a number, and a blank line of text", () => {
    expect(formToLayout({ ...layoutToForm(sheet), width: "6x" }).problem).toBe("Label width must be a number.");
    expect(formToLayout({ ...layoutToForm(sheet), rows: "7.5" }).problem).toBe("Rows must be a whole number.");
    expect(formToLayout({ ...layoutToForm(sheet), textShow: true, textValue: " " }).problem).toMatch(/line of text/);
  });

  it("names a copy that is free", () => {
    const list = [{ name: "Shelf" }, { name: "copy of shelf" }];
    expect(copyName("Shelf", list)).toBe("Copy of Shelf (2)");
    expect(copyName("Tag", list)).toBe("Copy of Tag");
  });
});
