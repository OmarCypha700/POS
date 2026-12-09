/**
 * Labels screens (step 7.2, doc 22 §5.2–5.4): the pure parts, kept apart so they can be
 * tested. The server checks everything again; these only keep the screens helpful.
 */

/** How many labels fit on one page of a template (1 for a label printer). */
export function perPage(layout) {
  if (!layout || layout.kind !== "sheet") return 1;
  return layout.columns * layout.rows;
}

/** "38.1 × 21.2 mm, 65 a sheet" and similar. */
export function sizeText(layout) {
  if (!layout) return "";
  const size = `${layout.label.width_mm} × ${layout.label.height_mm} mm`;
  return layout.kind === "sheet" ? `${size}, ${perPage(layout)} a sheet` : `${size}, label printer ${layout.dpi} dpi`;
}

/**
 * A product's sellable variants as rows to choose for labels. A product without sizes has
 * one variant (`variant_id`), shown with the product's own details.
 */
export function variantRows(product) {
  const sized = (product.variants ?? []).length > 1;
  if (!sized) {
    return [
      {
        id: product.variant_id,
        name: product.name,
        price: product.price,
        currency: product.currency,
        barcodes: product.barcodes ?? [],
        active: product.is_active,
      },
    ];
  }
  return product.variants.map((v) => ({
    id: v.id,
    name: `${product.name} ${v.name}`,
    price: v.price,
    currency: v.currency,
    barcodes: v.barcodes ?? [],
    active: product.is_active && v.is_active,
  }));
}

export const MAX_COPIES = 100;
export const MAX_LINES = 500;
export const MAX_LABELS = 2000;

/** Add rows to the chosen list (kept in order; a row already there keeps its copies). */
export function addChosen(chosen, rows, copies = 1) {
  const seen = new Set(chosen.map((c) => c.id));
  const added = rows
    .filter((r) => r.id && !seen.has(r.id))
    .map((r) => ({ id: r.id, name: r.name, copies, ...(r.barcodes ? { barcodes: r.barcodes } : {}) }));
  return [...chosen, ...added];
}

export function setCopies(chosen, id, value) {
  return chosen.map((c) => (c.id === id ? { ...c, copies: value } : c));
}

export function removeChosen(chosen, id) {
  return chosen.filter((c) => c.id !== id);
}

/** "1 label", "3 labels". */
export function labelsText(n) {
  return n === 1 ? "1 label" : `${n} labels`;
}

/** What giving in-store barcodes did. */
export function givenText({ given, skipped }) {
  const done = given.length === 1 ? "1 product now has an in-store barcode." : `${given.length} products now have in-store barcodes.`;
  return skipped.length ? `${done} ${skipped.length} already had one.` : done;
}

/** Total labels, counting copies that are not yet valid numbers as 0. */
export function labelCount(chosen) {
  return chosen.reduce((sum, c) => sum + (wholeNumber(c.copies) ?? 0), 0);
}

function wholeNumber(value) {
  const text = String(value ?? "").trim();
  if (!/^\d+$/.test(text)) return null;
  return Number(text);
}

/**
 * The body for preview and print, or the problem to show instead.
 * @returns {{ problem?: string, body?: object }}
 */
export function printBody({ template, branch, chosen, startPosition, layout }) {
  if (!template) return { problem: "Choose a template." };
  if (!branch) return { problem: "Choose a branch." };
  if (!chosen.length) return { problem: "Choose at least one product." };
  if (chosen.length > MAX_LINES) return { problem: `Print at most ${MAX_LINES} products at a time.` };
  const lines = [];
  for (const c of chosen) {
    const copies = wholeNumber(c.copies);
    if (!copies || copies > MAX_COPIES) {
      return { problem: `Copies of ${c.name} must be a whole number from 1 to ${MAX_COPIES}.` };
    }
    lines.push({ variant: c.id, copies });
  }
  if (labelCount(chosen) > MAX_LABELS) return { problem: `Print at most ${MAX_LABELS} labels at a time.` };
  let start = 1;
  if (layout?.kind === "sheet") {
    start = wholeNumber(startPosition);
    const most = perPage(layout);
    if (!start || start > most) return { problem: `Start position must be a whole number from 1 to ${most}.` };
  }
  return { body: { template, branch, start_position: start, lines } };
}

/** Pages a print will use, with the start position on the first sheet. */
export function pageCount(layout, count, startPosition = 1) {
  if (!count) return 0;
  const each = perPage(layout);
  const start = layout?.kind === "sheet" ? Math.max(1, Number(startPosition) || 1) : 1;
  return Math.ceil((count + start - 1) / each);
}

/** The products a "does not fit" refusal names, as lines to show. */
export function fitProblems(error) {
  const problems = error?.body?.problems;
  if (error?.code !== "label_does_not_fit" || !Array.isArray(problems)) return [];
  return problems.map((p) => `${p.name}: ${p.problem}`);
}

/** Whether the error is the plan not including labels (doc 22 D7-10). */
export function isPlanRefusal(error) {
  return error?.code === "entitlement_exceeded" && error?.body?.entitlement === "features.labels";
}

export const PLAN_MESSAGE = "Labels come with the Paid Mobile POS plan and above. Upgrade to print labels.";

/** The text for the prompt shown after prices change (doc 22 §5.3). */
export function staleText(count) {
  if (!count) return "";
  return count === 1 ? "1 label now shows an old price." : `${count} labels now show an old price.`;
}

/** Row in the out-of-date list: "GHS 10.00 → GHS 12.00". */
export function priceChangeText(row, format) {
  const old = row.printed_price == null ? "no price" : format(row.printed_price, row.currency);
  const now = row.current_price == null ? "no price" : format(row.current_price, row.currency);
  return `${old} → ${now}`;
}

// ---------------------------------------------------------------- template form

export const FIELD_LABELS = {
  business_name: "Business name",
  product_name: "Product name",
  variant: "Size or option",
  price: "Price",
  unit: "Unit",
  sku: "SKU",
  text: "Your own line of text",
};

export const BARCODE_TYPES = [
  { value: "auto", label: "As the product's barcode" },
  { value: "code128", label: "Code 128" },
  { value: "qr", label: "QR code" },
];

/** A layout as flat form values (strings, as typed). */
export function layoutToForm(layout) {
  const form = {
    kind: layout.kind,
    width: String(layout.label.width_mm),
    height: String(layout.label.height_mm),
    columns: String(layout.columns),
    rows: String(layout.rows),
    top: String(layout.margin_top_mm),
    left: String(layout.margin_left_mm),
    gapX: String(layout.gap_x_mm),
    gapY: String(layout.gap_y_mm),
    padding: String(layout.padding_mm),
    dpi: String(layout.dpi ?? 203),
    barcodeShow: layout.fields.barcode.show,
    barcodeType: layout.fields.barcode.type,
    barcodeHeight: String(layout.fields.barcode.height_mm),
    barcodeDigits: layout.fields.barcode.digits,
    textValue: layout.fields.text.value ?? "",
  };
  for (const key of Object.keys(FIELD_LABELS)) {
    form[`${key}Show`] = layout.fields[key].show;
    form[`${key}Size`] = String(layout.fields[key].size);
  }
  return form;
}

function number(value, name) {
  const text = String(value ?? "").trim();
  if (!/^\d+(\.\d+)?$/.test(text)) throw new Error(`${name} must be a number.`);
  return Number(text);
}

function whole(value, name) {
  const n = wholeNumber(value);
  if (n == null) throw new Error(`${name} must be a whole number.`);
  return n;
}

/**
 * Form values back to a layout, or the problem with them.
 * @returns {{ problem?: string, layout?: object }}
 */
export function formToLayout(form) {
  try {
    const fields = {};
    for (const key of Object.keys(FIELD_LABELS)) {
      fields[key] = { show: Boolean(form[`${key}Show`]), size: whole(form[`${key}Size`], `${FIELD_LABELS[key]} size`) };
    }
    fields.text.value = (form.textValue ?? "").trim();
    if (fields.text.show && !fields.text.value) throw new Error("Write the line of text, or don't show it.");
    fields.barcode = {
      show: Boolean(form.barcodeShow),
      type: form.barcodeType,
      height_mm: number(form.barcodeHeight, "Barcode height"),
      digits: Boolean(form.barcodeDigits),
    };
    const label = { width_mm: number(form.width, "Label width"), height_mm: number(form.height, "Label height") };
    const layout = { kind: form.kind, label, padding_mm: number(form.padding, "Padding"), fields };
    if (form.kind === "sheet") {
      Object.assign(layout, {
        page: { width_mm: 210, height_mm: 297 },
        columns: whole(form.columns, "Columns"),
        rows: whole(form.rows, "Rows"),
        margin_top_mm: number(form.top, "Top margin"),
        margin_left_mm: number(form.left, "Left margin"),
        gap_x_mm: number(form.gapX, "Gap across"),
        gap_y_mm: number(form.gapY, "Gap down"),
        dpi: null,
      });
    } else {
      layout.dpi = Number(form.dpi);
    }
    return { layout };
  } catch (error) {
    return { problem: error.message };
  }
}

/** In-store barcodes: the variants chosen that have no barcode yet. */
export function withoutBarcode(rows) {
  return rows.filter((r) => r.active !== false && (r.barcodes ?? []).length === 0);
}

/** "Copy of X", or "Copy of X (2)" when that name is taken (names are unique, any case). */
export function copyName(name, list) {
  const taken = new Set((list ?? []).map((t) => t.name.toLowerCase()));
  const base = `Copy of ${name}`.slice(0, 74);
  if (!taken.has(base.toLowerCase())) return base;
  for (let n = 2; ; n += 1) {
    const next = `${base} (${n})`;
    if (!taken.has(next.toLowerCase())) return next;
  }
}
