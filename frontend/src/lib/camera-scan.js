/**
 * Reading barcodes with a phone or terminal camera. The browser's own BarcodeDetector does the
 * reading (Chrome and Edge on Android, and desktop Chrome with a webcam); where it is missing,
 * or the page is not served over HTTPS (browsers refuse the camera then), the scan icon is
 * simply not shown and a typed or keyboard-wedge scanner works as before.
 */
export const SCAN_FORMATS = ["ean_13", "ean_8", "upc_a", "upc_e", "code_128", "code_39", "itf", "codabar", "qr_code"];

export function cameraScanSupported() {
  return (
    typeof window !== "undefined" &&
    window.isSecureContext &&
    "BarcodeDetector" in window &&
    Boolean(navigator.mediaDevices?.getUserMedia)
  );
}

/** A detector for the formats this browser can read among the ones shops use. */
export async function makeDetector() {
  let formats = SCAN_FORMATS;
  try {
    const known = await window.BarcodeDetector.getSupportedFormats();
    formats = SCAN_FORMATS.filter((f) => known.includes(f));
  } catch {
    // Older builds cannot list formats: let the detector use its defaults.
  }
  return new window.BarcodeDetector(formats.length ? { formats } : undefined);
}

/** Add a scanned code to a comma-separated list of barcodes, without repeating one. */
export function addCode(existing, code) {
  const codes = String(existing ?? "")
    .split(/[,;\n]/)
    .map((c) => c.trim())
    .filter(Boolean);
  const scanned = String(code).trim();
  if (scanned && !codes.includes(scanned)) codes.push(scanned);
  return codes.join(", ");
}

/** A readable reason the camera could not start. */
export function cameraErrorMessage(error) {
  switch (error?.name) {
    case "NotAllowedError":
    case "SecurityError":
      return "Camera access was blocked. Allow the camera for this site in the browser, then try again.";
    case "NotFoundError":
    case "OverconstrainedError":
      return "No camera was found on this device.";
    case "NotReadableError":
      return "The camera is being used by another app. Close it and try again.";
    default:
      return "The camera could not be started.";
  }
}
