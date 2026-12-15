import { buildReceiptPdf } from "./receipt-pdf";
import { receiptText, shareReceipt } from "./receipt-text";

/**
 * Sharing a receipt (doc 13 D6, changed 15 December 2026): a PDF file, built on the device.
 * Where the browser can hand a file to the phone's share sheet, it does; where it cannot (most
 * desktops, the desktop app) the PDF is saved instead. If the PDF cannot be made at all, the
 * receipt is shared as plain text, as before, so sharing never fails because of the file.
 */

const BYTES = (base64) => Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));

/** The shop logo as a JPEG on white (a PDF image cannot be see-through), or null. */
export async function logoJpeg(dataUrl, { doc = globalThis.document, Img = globalThis.Image } = {}) {
  if (!dataUrl || !doc || !Img) return null;
  try {
    const image = new Img();
    image.src = dataUrl;
    await image.decode();
    const scale = Math.min(1, 480 / image.naturalWidth);
    const width = Math.max(1, Math.round(image.naturalWidth * scale));
    const height = Math.max(1, Math.round(image.naturalHeight * scale));
    const canvas = doc.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext("2d");
    context.fillStyle = "#fff";
    context.fillRect(0, 0, width, height);
    context.drawImage(image, 0, 0, width, height);
    const url = canvas.toDataURL("image/jpeg", 0.85);
    if (!url.startsWith("data:image/jpeg;base64,")) return null;
    return { jpeg: BYTES(url.slice(url.indexOf(",") + 1)), width, height };
  } catch {
    return null; // a logo that will not draw never holds a receipt back
  }
}

/** Save a file the way a link with a download name does. */
export function saveFile(file, { doc = globalThis.document, urls = globalThis.URL } = {}) {
  const href = urls.createObjectURL(file);
  const link = doc.createElement("a");
  link.href = href;
  link.download = file.name;
  doc.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => urls.revokeObjectURL(href), 10_000);
}

/** Share a file through the share sheet, or save it. Returns "shared", "saved" or "cancelled". */
export async function shareFile(file, { title, nav = globalThis.navigator, save = saveFile } = {}) {
  if (nav?.share && nav.canShare?.({ files: [file] })) {
    try {
      await nav.share({ files: [file], title });
      return "shared";
    } catch (error) {
      if (error?.name === "AbortError") return "cancelled";
      // Refused outside a click or for another reason: save it instead.
    }
  }
  save(file);
  return "saved";
}

/**
 * Share a sale's receipt as a PDF. Returns "shared", "saved", "cancelled", or (when the PDF
 * could not be made) what `shareReceipt` returns for the text.
 */
export async function shareReceiptPdf(sale, context = {}, { customerOwes = null, nav, save, makeLogo = logoJpeg } = {}) {
  const text = receiptText(sale, context, { customerOwes });
  const title = `Receipt ${sale.receipt_no}`;
  let file;
  try {
    const logo = await makeLogo(context.receipt_logo);
    const bytes = buildReceiptPdf(text, { paper: context.receipt_paper, title, logo });
    file = new File([bytes], `receipt-${String(sale.receipt_no).replace(/[^\w-]+/g, "_")}.pdf`, { type: "application/pdf" });
  } catch {
    return shareReceipt(text, { title, nav });
  }
  return shareFile(file, { title, nav, save });
}
