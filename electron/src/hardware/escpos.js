"use strict";

/**
 * ESC/POS commands for network receipt printers (step 7.5, doc 22 §5.7, ADR-053).
 *
 * The page never sends bytes: it sends a receipt as lines of text (checked by
 * `checkDocument`), and this module turns them into printer commands. Only the commonly
 * documented commands are used; the exact bytes are confirmed against the chosen printer's
 * own manual in the hardware session (7.6, S10 §5):
 *
 *   ESC @        initialise                 1B 40
 *   ESC a n      align (0 left, 1 centre, 2 right)   1B 61 n
 *   ESC E n      bold on/off                1B 45 n
 *   GS ! n       character size (0x00 normal, 0x11 double width and height)   1D 21 n
 *   LF           print the line             0A
 *   ESC d n      feed n lines               1B 64 n
 *   GS V 66 n    feed n and cut (partial)   1D 56 42 n
 *   GS v 0 m xL xH yL yH d...  print a raster image (the shop logo, step 29.6b): m = 0,
 *                 xL xH = bytes per row, yL yH = rows, then the one-colour bits   1D 76 30 00 ...
 *   ESC p m t1 t2  drawer pulse on pin m (0 = pin 2, 1 = pin 5), t1/t2 × 2 ms   1B 70 m t1 t2
 *
 * Pure Node: tested byte for byte (test/escpos.test.js).
 */

const ESC = 0x1b;
const GS = 0x1d;
const LF = 0x0a;

const INIT = [ESC, 0x40];
const ALIGN = { left: 0, center: 1, right: 2 };
const SIZE = { normal: 0x00, large: 0x11 };
const PULSE_ON = 25; // 50 ms
const PULSE_OFF = 250; // 500 ms

/** Characters per line in the printer's standard font (12 dots wide at 203 dpi). */
const COLUMNS = { "80mm": 48, "58mm": 32 };

const MAX_LINES = 400;
const MAX_TEXT = 200;
// The logo: one image per receipt, at most 576 dots wide (80 mm at 203 dpi) and 240 rows.
const MAX_IMAGE_WIDTH = 576;
const MAX_IMAGE_HEIGHT = 240;
const BASE64 = /^[A-Za-z0-9+/]+={0,2}$/;

/** Letters a receipt printer's basic character set doesn't have, as the nearest plain ones. */
const REPLACE = {
  "‘": "'",
  "’": "'",
  "“": '"',
  "”": '"',
  "–": "-",
  "—": "-",
  "…": "...",
  "×": "x",
  "·": "-",
  "₵": "GHS ",
  " ": " ",
};

/** Text → printable ASCII bytes. Accents are dropped (é → e); anything else becomes "?". */
function encodeText(text) {
  const plain = String(text)
    .replace(/[‘’“”–—…×·₵ ]/g, (c) => REPLACE[c])
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "");
  const out = [];
  for (const ch of plain) {
    const code = ch.codePointAt(0);
    out.push(code >= 0x20 && code <= 0x7e ? code : 0x3f);
  }
  return out;
}

/** Split text into lines of at most `width` characters, at spaces where possible. */
function wrap(text, width) {
  const out = [];
  for (const raw of String(text).split("\n")) {
    let rest = raw.replace(/\s+$/, "");
    if (!rest) {
      out.push("");
      continue;
    }
    while (rest.length > width) {
      let cut = rest.lastIndexOf(" ", width);
      if (cut <= 0) cut = width;
      out.push(rest.slice(0, cut).replace(/\s+$/, ""));
      rest = rest.slice(cut).replace(/^\s+/, "");
    }
    out.push(rest);
  }
  return out;
}

/**
 * The page's receipt, checked: { paper, lines: [{ text, align, bold, size } | { rule: true }
 * | { feed: n } | { image: { width, height, data }, align }], cut, drawer }. `data` is the
 * image's bits (1 = dot), most significant bit first, as base64. Returns { doc } or { problem }.
 */
function checkDocument(input) {
  if (!input || typeof input !== "object") return { problem: "No receipt." };
  const paper = input.paper;
  if (!(paper in COLUMNS)) return { problem: "Unknown paper width." };
  if (!Array.isArray(input.lines) || input.lines.length === 0 || input.lines.length > MAX_LINES) {
    return { problem: "The receipt has no lines, or too many." };
  }
  const lines = [];
  let images = 0;
  for (const line of input.lines) {
    if (!line || typeof line !== "object") return { problem: "A receipt line isn't valid." };
    if (line.image !== undefined) {
      const image = checkImage(line.image);
      const align = line.align ?? "center";
      if (!image || !(align in ALIGN) || ++images > 1) return { problem: "The logo on the receipt isn't valid." };
      lines.push({ image, align });
      continue;
    }
    if (line.rule === true) {
      lines.push({ rule: true });
      continue;
    }
    if (line.feed !== undefined) {
      if (!Number.isInteger(line.feed) || line.feed < 1 || line.feed > 10) return { problem: "Bad feed." };
      lines.push({ feed: line.feed });
      continue;
    }
    if (typeof line.text !== "string" || line.text.length > MAX_TEXT) {
      return { problem: "A receipt line is too long." };
    }
    const align = line.align ?? "left";
    const size = line.size ?? "normal";
    if (!(align in ALIGN) || !(size in SIZE) || (line.bold !== undefined && typeof line.bold !== "boolean")) {
      return { problem: "A receipt line isn't valid." };
    }
    lines.push({ text: line.text, align, bold: line.bold === true, size });
  }
  return { doc: { paper, lines, cut: input.cut !== false, drawer: input.drawer === true } };
}

/** { width, height, data } -> the same with the bits decoded, or null when anything is off. */
function checkImage(image) {
  if (!image || typeof image !== "object") return null;
  const { width, height, data } = image;
  if (!Number.isInteger(width) || width < 8 || width > MAX_IMAGE_WIDTH || width % 8 !== 0) return null;
  if (!Number.isInteger(height) || height < 1 || height > MAX_IMAGE_HEIGHT) return null;
  const expected = (width / 8) * height;
  if (typeof data !== "string" || data.length > Math.ceil(expected / 3) * 4 + 4 || !BASE64.test(data)) return null;
  const bytes = Buffer.from(data, "base64");
  return bytes.length === expected ? { width, height, bytes } : null;
}

function pulse(pin = 0) {
  if (pin !== 0 && pin !== 1) throw new Error("The drawer pin is 0 (pin 2) or 1 (pin 5).");
  return [ESC, 0x70, pin, PULSE_ON, PULSE_OFF];
}

/** A checked receipt → the bytes for the printer. The drawer pulse, if asked, comes first. */
function buildReceipt(doc, { drawerPin = 0 } = {}) {
  const width = COLUMNS[doc.paper];
  const out = [...INIT];
  if (doc.drawer) out.push(...pulse(drawerPin));
  let align = "left";
  let bold = false;
  let size = "normal";
  const set = (next) => {
    if (next.align !== align) out.push(ESC, 0x61, ALIGN[next.align]);
    if (next.bold !== bold) out.push(ESC, 0x45, next.bold ? 1 : 0);
    if (next.size !== size) out.push(GS, 0x21, SIZE[next.size]);
    ({ align, bold, size } = next);
  };
  for (const line of doc.lines) {
    if (line.rule) {
      set({ align: "left", bold: false, size: "normal" });
      out.push(...encodeText("-".repeat(width)), LF);
    } else if (line.feed) {
      out.push(ESC, 0x64, line.feed);
    } else if (line.image) {
      set({ align: line.align, bold: false, size: "normal" });
      const perRow = line.image.width / 8;
      out.push(GS, 0x76, 0x30, 0x00, perRow & 0xff, perRow >> 8, line.image.height & 0xff, line.image.height >> 8);
      out.push(...line.image.bytes);
    } else {
      set(line);
      const room = line.size === "large" ? Math.floor(width / 2) : width;
      for (const part of wrap(line.text, room)) out.push(...encodeText(part), LF);
    }
  }
  set({ align: "left", bold: false, size: "normal" });
  if (doc.cut) out.push(GS, 0x56, 0x42, 3);
  else out.push(ESC, 0x64, 3);
  return Buffer.from(out);
}

/** Only the drawer pulse (a no-sale opening, or the drawer test). */
function buildDrawerPulse({ drawerPin = 0 } = {}) {
  return Buffer.from([...INIT, ...pulse(drawerPin)]);
}

module.exports = { COLUMNS, encodeText, wrap, checkDocument, buildReceipt, buildDrawerPulse };
