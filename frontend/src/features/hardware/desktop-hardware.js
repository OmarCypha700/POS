"use client";

import { useCallback, useEffect, useState } from "react";

/**
 * The desktop app's receipt printer and cash drawer (step 7.5, doc 22 §5.7, ADR-053/054).
 * Only the desktop app has them; in a browser or on a phone every helper here says "none"
 * and receipts print through the browser's print dialog as before (step 7.3).
 *
 * The bridge answers `{ ok, problem }` and never throws; a printer that is off, out of
 * paper or unplugged never stops a sale (the till offers a reprint instead).
 */

/** The bridge, or null outside the desktop app. */
export function desktopHardware(desktop = globalThis.acposDesktop) {
  return desktop?.hardware ?? null;
}

/** How receipts print: "dialog" (browser print dialog), "driver" (Windows printer) or "network". */
export function receiptMode(settings) {
  return settings?.receipt?.mode ?? "dialog";
}

/** Receipts print by themselves after a sale (not in dialog mode: a dialog each time gets in the way). */
export function printsAutomatically(settings) {
  return receiptMode(settings) !== "dialog" && settings?.receipt?.auto_print === true;
}

/** A cash drawer is set up: it hangs off a network receipt printer (ADR-054). */
export function hasDrawer(settings) {
  return receiptMode(settings) === "network" && settings?.drawer?.enabled === true;
}

/** A sale paid at least partly in cash (a sale saved before split payments is all cash). */
export function isCashSale(sale) {
  if (!sale) return false;
  if (!sale.tenders?.length) return true;
  return sale.tenders.some((tender) => tender.method === "cash");
}

/** The drawer should open for this sale: a fresh cash sale, with "open on cash sales" on. */
export function drawerForSale(settings, sale, { copy = false } = {}) {
  return !copy && hasDrawer(settings) && settings.drawer.on_cash_sale !== false && isCashSale(sale);
}

/** Sent when this computer's printer settings are saved, so every screen re-reads them. */
export const HARDWARE_CHANGED = "acpos:hardware-changed";

/**
 * This computer's printer settings, read from the desktop app (again after a save). `settings` is null
 * until read and stays null outside the desktop app.
 */
export function useHardwareSettings() {
  const hardware = desktopHardware();
  const [settings, setSettings] = useState(null);
  const [loaded, setLoaded] = useState(!hardware);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (!hardware) return undefined;
    let cancelled = false;
    Promise.resolve(hardware.settings())
      .then((value) => !cancelled && setSettings(value ?? null))
      .catch(() => !cancelled && setSettings(null))
      .finally(() => !cancelled && setLoaded(true));
    return () => {
      cancelled = true;
    };
  }, [hardware, version]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);
  useEffect(() => {
    if (!hardware) return undefined;
    window.addEventListener(HARDWARE_CHANGED, reload);
    return () => window.removeEventListener(HARDWARE_CHANGED, reload);
  }, [hardware, reload]);
  return { hardware, settings, loaded, reload };
}

/** Run a bridge call; anything thrown becomes `{ ok: false, problem }`. */
export async function safely(call, fallback = "The desktop app didn't answer.") {
  try {
    const result = await call();
    return result && typeof result === "object" ? result : { ok: false, problem: fallback };
  } catch (error) {
    return { ok: false, problem: error?.message || fallback };
  }
}
