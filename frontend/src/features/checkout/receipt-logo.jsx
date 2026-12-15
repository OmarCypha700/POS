"use client";

import { useEffect, useMemo, useState, useSyncExternalStore } from "react";

import { loadProfile, PROFILE_KEY } from "@/features/customer-display/display-profile";
import { PROFILE_EVENT } from "@/features/customer-display/display-sync";
import { useSync } from "@/features/sync/sync-provider";

import { paperOf } from "./receipt-paper";
import { packRaster, rasterSize, toBase64 } from "./receipt-raster";

function subscribe(callback) {
  window.addEventListener("storage", callback);
  window.addEventListener(PROFILE_EVENT, callback);
  return () => {
    window.removeEventListener("storage", callback);
    window.removeEventListener(PROFILE_EVENT, callback);
  };
}
const read = () => {
  try {
    return window.localStorage.getItem(PROFILE_KEY);
  } catch {
    return null;
  }
};

/** The shop logo this device has (the copy the customer screen uses), or "" if none. */
export function useShopLogo() {
  const stored = useSyncExternalStore(subscribe, read, () => null);
  return useMemo(() => (stored ? (loadProfile({ getItem: () => stored }).logo ?? "") : ""), [stored]);
}

/** Draw the logo at printer size and pack it; null if the browser cannot. Never throws. */
async function makeRaster(logo, paper) {
  try {
    // An <img>, not fetch(): the desktop app's content policy allows data: pictures, not data: requests.
    const bitmap = new Image();
    bitmap.src = logo;
    await bitmap.decode();
    const { width, height } = rasterSize(bitmap.naturalWidth, bitmap.naturalHeight, paper);
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext("2d", { willReadFrequently: true });
    context.drawImage(bitmap, 0, 0, width, height);
    const { data } = context.getImageData(0, 0, width, height);
    return { width, height, data: toBase64(packRaster(data, width, height)) };
  } catch {
    return null; // a logo that cannot be drawn never holds a receipt back
  }
}

/**
 * The till's details for a receipt, with the shop logo added: `receipt_logo` (the picture, for
 * the screen and the browser's print) and, in the desktop app, `receipt_logo_raster` (the bits
 * for a network receipt printer, sized to this till's paper). Everything is from this device,
 * so offline receipts have it too.
 */
export function useReceiptContext() {
  const { till } = useSync();
  const logo = useShopLogo();
  const paper = paperOf(till.context?.receipt_paper);
  const desktop = typeof window !== "undefined" && Boolean(window.acposDesktop?.hardware);
  const [raster, setRaster] = useState({ key: "", value: null });
  const key = `${paper}|${logo}`;

  useEffect(() => {
    if (!logo || !desktop) return undefined;
    let cancelled = false;
    makeRaster(logo, paper).then((value) => !cancelled && setRaster({ key, value }));
    return () => {
      cancelled = true;
    };
  }, [logo, paper, desktop, key]);

  return useMemo(
    () => ({
      ...(till.context ?? {}),
      receipt_logo: logo || null,
      receipt_logo_raster: logo && raster.key === key ? raster.value : null,
    }),
    [till.context, logo, raster, key],
  );
}

/** The logo at the top of a receipt body. A picture that fails to load is simply not shown. */
export function ReceiptLogo({ logo }) {
  const [failed, setFailed] = useState(false);
  if (!logo || failed) return null;
  return (
    // A data address from this business's own settings: next/image has nothing to optimise.
    // eslint-disable-next-line @next/next/no-img-element
    <img src={logo} alt="" className="receipt-logo mx-auto mb-2 max-h-16 max-w-[60%] object-contain" onError={() => setFailed(true)} />
  );
}
