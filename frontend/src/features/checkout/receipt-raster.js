/**
 * The shop logo on receipts (step 29.6b, doc 29 §4.6): sizing it for the paper, and turning it
 * into the one-colour bits an ESC/POS printer takes. Pure functions; the drawing itself is in
 * receipt-logo.jsx.
 */

/** Dots across the printable width (203 dpi): 80 mm and 58 mm paper. */
export const PAPER_DOTS = { "80mm": 576, "58mm": 384 };
const MAX_SHARE = 0.6; // the logo takes at most this much of the width
const MAX_HEIGHT = 120; // and this many rows, so it never dominates the receipt

/** The size in dots for a logo of `width` x `height` pixels on `paper`: whole bytes wide. */
export function rasterSize(width, height, paper) {
  const dots = PAPER_DOTS[paper] ?? PAPER_DOTS["80mm"];
  const maxWidth = Math.floor((dots * MAX_SHARE) / 8) * 8;
  const scale = Math.min(maxWidth / width, MAX_HEIGHT / height, 1);
  return {
    width: Math.max(8, Math.min(maxWidth, Math.ceil((width * scale) / 8) * 8)),
    height: Math.max(1, Math.round(height * scale)),
  };
}

/**
 * Pack picture pixels (RGBA, as from a canvas) into printer bits: 1 = a dot, most significant
 * bit first, rows padded to whole bytes. A pixel is a dot when it is dark and not see-through,
 * so a clear background stays blank paper.
 */
export function packRaster(rgba, width, height, threshold = 150) {
  const perRow = Math.ceil(width / 8);
  const bytes = new Uint8Array(perRow * height);
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const i = (y * width + x) * 4;
      const alpha = rgba[i + 3] / 255;
      // Blend onto white so partly clear pixels count as lighter.
      const luminance = (0.299 * rgba[i] + 0.587 * rgba[i + 1] + 0.114 * rgba[i + 2]) * alpha + 255 * (1 - alpha);
      if (luminance < threshold) bytes[y * perRow + (x >> 3)] |= 0x80 >> (x & 7);
    }
  }
  return bytes;
}

export function toBase64(bytes) {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

/** The `{ image }` line of a receipt document for a raster, or nothing. */
export function logoLine(raster) {
  if (!raster?.data) return [];
  return [{ image: { width: raster.width, height: raster.height, data: raster.data }, align: "center" }];
}
