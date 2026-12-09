/**
 * Receipts on paper (step 7.3, doc 22 §5.5): sizes for 58 mm and 80 mm receipt printers, and
 * the page rule that makes the browser print one receipt-length page at that width.
 */

/** Paper width, and the space each side the printer can't print on. */
export const PAPERS = {
  // `columns`: characters per line on a network (ESC/POS) printer's standard font (step 7.5).
  "80mm": { width: 80, side: 4, fontPt: 9, columns: 48, label: "80 mm (most receipt printers)" },
  "58mm": { width: 58, side: 3, fontPt: 8, columns: 32, label: "58 mm (small and mobile printers)" },
};

export const DEFAULT_PAPER = "80mm";

export function paperOf(value) {
  return PAPERS[value] ? value : DEFAULT_PAPER;
}

const PX_PER_MM = 96 / 25.4;
/** Blank paper after the last line, so the receipt tears off below the footer. */
const TEAR_MM = 8;

/** The receipt's length in whole millimetres, from its height on screen in CSS pixels. */
export function receiptLengthMm(heightPx) {
  return Math.ceil(heightPx / PX_PER_MM + TEAR_MM);
}

/** `@page` rule for one receipt: the paper's width, the receipt's length, no margins. */
export function pageRule(paper, heightPx) {
  const { width } = PAPERS[paperOf(paper)];
  return `@page { size: ${width}mm ${receiptLengthMm(heightPx)}mm; margin: 0; }`;
}

/** The line a reprint shows at the top (doc 22 §5.5). */
export function copyLine(printedAt, format) {
  return printedAt ? `COPY · printed again ${format(printedAt)}` : "COPY";
}
