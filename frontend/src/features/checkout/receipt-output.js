"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { desktopHardware, drawerForSale, printsAutomatically, safely } from "@/features/hardware/desktop-hardware";

/**
 * What happens on paper after a sale or refund (step 7.5): the receipt prints by itself if
 * the shop turned that on, and on a fresh cash sale the cash drawer opens. Nothing here can
 * undo or hold up the sale: a printer problem is shown with a way to print again.
 *
 * A drawer opening is recorded (synced to the server, shown on the shift and in the audit
 * log) only once the desktop app says the drawer was sent the signal to open.
 *
 *   const output = useReceiptOutput({ printer, record, copy, build, drawerSale, onDrawerOpened });
 *   output.printOnPaper()  // the Print button
 *   output.problem         // "The receipt didn't print: …" or null
 */
export function useReceiptOutput({ printer, copy = false, build, drawerSale = null, onDrawerOpened }) {
  const [printed, setPrinted] = useState(false);
  const [problem, setProblem] = useState(null);
  const [drawerProblem, setDrawerProblem] = useState(null);
  const started = useRef(false);

  const printOnPaper = useCallback(
    async ({ drawer = false } = {}) => {
      setProblem(null);
      const result = await printer.print({ copy: copy || printed, document: build, drawer });
      if (result.ok) setPrinted(true);
      else setProblem(result.problem || "The receipt didn't print.");
      return result;
    },
    [printer, copy, printed, build],
  );

  // Once, when the printer settings are known and the paper copy is drawn.
  const ready = printer.ready && printer.attached;
  useEffect(() => {
    if (copy || started.current || !ready) return;
    started.current = true;
    const settings = printer.settings;
    const wantDrawer = drawerSale ? drawerForSale(settings, drawerSale) : false;
    const auto = printsAutomatically(settings);
    if (!auto && !wantDrawer) return;
    (async () => {
      let opened = false;
      if (auto) opened = Boolean((await printOnPaper({ drawer: wantDrawer })).drawer_opened);
      if (wantDrawer && !opened) {
        // The receipt didn't print (or isn't set to): the drawer can still open for change.
        const result = await safely(() => desktopHardware().openDrawer(), "The cash drawer didn't open.");
        opened = result.ok;
        if (!result.ok) setDrawerProblem(`The cash drawer didn't open: ${result.problem}`);
      }
      if (opened && onDrawerOpened) {
        try {
          await onDrawerOpened();
        } catch (error) {
          setDrawerProblem(`The drawer opened, but this till couldn't record it: ${error.message}`);
        }
      }
    })();
  }, [ready, copy, printer.settings, drawerSale, printOnPaper, onDrawerOpened]);

  return { printOnPaper, printed: copy || printed, problem, drawerProblem };
}
