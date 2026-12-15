/**
 * A receipt as a PDF file, for sharing (doc 13 D6, changed 15 December 2026). Built on the
 * device, with no library, so it works offline and for a sale that has not reached the server.
 * Text only in the standard Courier font (nothing to embed), plus the shop logo as a JPEG when
 * there is one. The page is as wide as the till's paper and as tall as the receipt.
 */

const POINTS_PER_MM = 72 / 25.4;
const PAPER_MM = { "80mm": 80, "58mm": 58 };
const FONT_SIZE = 9;
const LEADING = 11.5;
const CHAR_WIDTH = FONT_SIZE * 0.6; // Courier: every character is 0.6 em wide
const MARGIN = 12;
const LOGO_SHARE = 0.55; // the logo takes at most this much of the width
const LOGO_MAX_HEIGHT = 70;

/** What the standard fonts cannot draw becomes a near neighbour, or "?". */
const NEIGHBOURS = new Map([
  ["–", "-"], ["—", "-"], ["‘", "'"], ["’", "'"], ["“", '"'], ["”", '"'],
  ["•", "*"], ["…", "..."], ["₵", "GHS "], [" ", " "],
]);

/** Characters in the Latin-1 range pass; the rest are mapped or become "?". Returns a string
 * whose every character code is one byte. */
export function toPdfText(text) {
  let out = "";
  for (const char of String(text)) {
    const code = char.codePointAt(0);
    if (NEIGHBOURS.has(char)) out += NEIGHBOURS.get(char);
    else if (code >= 0x20 && code < 0x7f) out += char;
    else if (code >= 0xa0 && code <= 0xff) out += char;
    else if (code === 0x09 || code === 0x0a || code === 0x0d) out += " ";
    else out += "?";
  }
  return out;
}

/** Escape what a PDF string treats as special. */
export const escapePdf = (text) => text.replace(/[\\()]/g, (c) => `\\${c}`);

/** Break a line into pieces of at most `max` characters, at spaces where there is one. */
export function wrapLine(line, max) {
  if (line.length <= max) return [line];
  const out = [];
  let rest = line;
  while (rest.length > max) {
    let cut = rest.lastIndexOf(" ", max);
    if (cut <= 0) cut = max;
    out.push(rest.slice(0, cut).trimEnd());
    rest = rest.slice(cut).trimStart();
  }
  out.push(rest);
  return out;
}

const ascii = (text) => Uint8Array.from(text, (c) => c.charCodeAt(0) & 0xff);

function concat(chunks) {
  const total = chunks.reduce((n, c) => n + c.length, 0);
  const out = new Uint8Array(total);
  let at = 0;
  for (const c of chunks) {
    out.set(c, at);
    at += c.length;
  }
  return out;
}

const fixed = (n) => (Math.round(n * 100) / 100).toString();

/**
 * @param {string} text  the receipt, as `receiptText` gives it
 * @param {{ paper?: string, title?: string, logo?: { jpeg: Uint8Array, width: number, height: number } | null }} [options]
 * @returns {Uint8Array} the PDF
 */
export function buildReceiptPdf(text, { paper = "80mm", title = "Receipt", logo = null } = {}) {
  const width = (PAPER_MM[paper] ?? 80) * POINTS_PER_MM;
  const perLine = Math.max(10, Math.floor((width - 2 * MARGIN) / CHAR_WIDTH));
  const source = toPdfText(text).split("\n");
  // The business lines at the top (up to the first blank line) are centred, like the paper receipt.
  const firstBlank = source.indexOf("");
  const lines = [];
  source.forEach((line, i) => {
    for (const piece of wrapLine(line, perLine)) lines.push({ text: piece, centre: firstBlank > 0 && i < firstBlank });
  });

  let logoWidth = 0;
  let logoHeight = 0;
  if (logo?.jpeg?.length && logo.width > 0 && logo.height > 0) {
    const scale = Math.min(((width - 2 * MARGIN) * LOGO_SHARE) / logo.width, LOGO_MAX_HEIGHT / logo.height);
    logoWidth = logo.width * scale;
    logoHeight = logo.height * scale;
  }
  const logoSpace = logoHeight ? logoHeight + 8 : 0;
  const height = MARGIN * 2 + logoSpace + lines.length * LEADING;

  const body = [];
  if (logoHeight) {
    body.push(`q ${fixed(logoWidth)} 0 0 ${fixed(logoHeight)} ${fixed((width - logoWidth) / 2)} ${fixed(height - MARGIN - logoHeight)} cm /Im1 Do Q`);
  }
  body.push("BT", `/F1 ${FONT_SIZE} Tf`, `${fixed(LEADING)} TL`);
  let x = 0;
  let y = height - MARGIN - logoSpace - FONT_SIZE;
  lines.forEach((line, i) => {
    const lineX = line.centre ? Math.max(MARGIN, (width - line.text.length * CHAR_WIDTH) / 2) : MARGIN;
    // Td moves relative to the last line start; the first line sets the start.
    body.push(`${fixed(lineX - x)} ${fixed(i === 0 ? y : -LEADING)} Td`, `(${escapePdf(line.text)}) Tj`);
    x = lineX;
    y -= LEADING;
  });
  body.push("ET");
  const content = ascii(body.join("\n"));

  const objects = []; // [1-based id] -> bytes
  const add = (...parts) => objects.push(concat(parts.map((p) => (typeof p === "string" ? ascii(p) : p))));
  const hasLogo = logoHeight > 0;
  add("<< /Type /Catalog /Pages 2 0 R >>");
  add("<< /Type /Pages /Kids [3 0 R] /Count 1 >>");
  add(
    `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${fixed(width)} ${fixed(height)}] /Contents 4 0 R `
      + `/Resources << /Font << /F1 5 0 R >>${hasLogo ? " /XObject << /Im1 7 0 R >>" : ""} >> >>`,
  );
  add(`<< /Length ${content.length} >>\nstream\n`, content, "\nendstream");
  add("<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>");
  add(`<< /Title (${escapePdf(toPdfText(title))}) /Producer (Alfa Calix POS) >>`);
  if (hasLogo) {
    add(
      `<< /Type /XObject /Subtype /Image /Width ${logo.width} /Height ${logo.height} /ColorSpace /DeviceRGB `
        + `/BitsPerComponent 8 /Filter /DCTDecode /Length ${logo.jpeg.length} >>\nstream\n`,
      logo.jpeg,
      "\nendstream",
    );
  }

  const chunks = [ascii("%PDF-1.4\n")];
  const offsets = [];
  let size = chunks[0].length;
  objects.forEach((bytes, i) => {
    offsets.push(size);
    const head = ascii(`${i + 1} 0 obj\n`);
    const tail = ascii("\nendobj\n");
    chunks.push(head, bytes, tail);
    size += head.length + bytes.length + tail.length;
  });
  const xref = [`xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`];
  for (const offset of offsets) xref.push(`${String(offset).padStart(10, "0")} 00000 n \n`);
  xref.push(`trailer\n<< /Size ${objects.length + 1} /Root 1 0 R /Info 6 0 R >>\nstartxref\n${size}\n%%EOF\n`);
  chunks.push(ascii(xref.join("")));
  return concat(chunks);
}
