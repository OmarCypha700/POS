import qrcode from "qrcode-generator";

const QUIET = 4; // modules of blank border scanners need around the code

/**
 * A QR code as one SVG path (step 6.3: the provider's checkout page, scanned by the customer).
 * Returns { size, path }: `size` is the side in modules, quiet border included; the path draws
 * every dark module as a 1×1 square. Error correction M survives a scuffed or glaring screen.
 */
export function qrPath(text) {
  const qr = qrcode(0, "M");
  qr.addData(String(text));
  qr.make();
  const count = qr.getModuleCount();
  const parts = [];
  for (let row = 0; row < count; row += 1) {
    for (let col = 0; col < count; col += 1) {
      if (qr.isDark(row, col)) parts.push(`M${col + QUIET} ${row + QUIET}h1v1h-1z`);
    }
  }
  return { size: count + QUIET * 2, path: parts.join("") };
}
