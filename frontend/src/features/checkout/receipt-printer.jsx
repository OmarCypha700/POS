"use client";

import { useCallback, useState } from "react";
import { createPortal, flushSync } from "react-dom";

import { receiptMode, safely, useHardwareSettings } from "@/features/hardware/desktop-hardware";

import { PAPERS, pageRule, paperOf, receiptLengthMm } from "./receipt-paper";

/**
 * Prints a receipt on the till's receipt paper (step 7.3, doc 22 §5.5). The receipt is drawn
 * a second time, off screen, at the paper's width; when printing, only that copy is shown
 * and the page is one receipt long.
 *
 * In the desktop app (step 7.5) the shop chooses how receipts print on this computer:
 * - "dialog": the print dialog, as in a browser;
 * - "driver": the same page, straight to the chosen Windows printer, with no dialog;
 * - "network": text lines sent to a receipt printer on the shop's network, which can also
 *   cut the paper and open the cash drawer. `print({ document })` builds those lines.
 *
 *   const printer = useReceiptPrinter(paper);
 *   const { ok, problem } = await printer.print({ copy: true, document: (job) => saleDocument(...) });
 *   <PaperReceipt printer={printer}>{(job) => <Body copy={job?.copy} />}</PaperReceipt>
 *
 * `print` never throws: a printer problem comes back as `{ ok: false, problem }` and the sale
 * stands. In dialog mode the page cannot tell whether paper came out, so it answers ok.
 */
export function useReceiptPrinter(paper) {
  // The off-screen receipt's element, through a callback ref (setNode).
  const [node, setNode] = useState(null);
  const [job, setJob] = useState(null);
  const chosen = paperOf(paper);
  const { hardware, settings, loaded } = useHardwareSettings();
  const mode = hardware ? receiptMode(settings) : "dialog";

  const print = useCallback(
    async ({ copy = false, document: buildDocument = null, drawer = false } = {}) => {
      const at = new Date().toISOString();
      if (mode === "network") {
        if (!buildDocument) return { ok: false, problem: "This receipt can't be sent to a network printer." };
        const doc = buildDocument({ copy, at, drawer });
        return safely(() => hardware.printReceipt(doc), "The receipt didn't print.");
      }
      // Draw the copy to print first, so its height is known.
      flushSync(() => setJob({ copy, at }));
      const root = document.documentElement;
      document.querySelectorAll("style[data-receipt-page]").forEach((s) => s.remove());
      const height = node?.getBoundingClientRect().height ?? 0;
      const style = document.createElement("style");
      style.dataset.receiptPage = "";
      style.textContent = pageRule(chosen, height);
      document.head.append(style);
      // Only this receipt prints, if a page has more than one.
      const paperNode = node;
      paperNode?.setAttribute("data-printing", "");
      root.classList.add("printing-receipt");
      let cleaned = false;
      const done = () => {
        if (cleaned) return;
        cleaned = true;
        style.remove();
        paperNode?.removeAttribute("data-printing");
        root.classList.remove("printing-receipt");
        window.removeEventListener("afterprint", done);
      };
      if (mode === "driver") {
        const result = await safely(
          () => hardware.printPage({ width_mm: PAPERS[chosen].width, length_mm: receiptLengthMm(height) }),
          "The receipt didn't print.",
        );
        done();
        return result;
      }
      window.addEventListener("afterprint", done);
      window.print();
      return { ok: true };
    },
    [chosen, node, mode, hardware],
  );

  return { setNode, job, paper: chosen, print, mode, settings, ready: loaded, attached: Boolean(node) };
}

/** The off-screen receipt at paper width. `children(job)` draws it; job.copy marks a reprint. */
export function PaperReceipt({ printer, children }) {
  return <PaperSlot attach={printer.setNode} paper={printer.paper} job={printer.job} draw={children} />;
}

function PaperSlot({ attach, paper, job, draw }) {
  if (typeof document === "undefined") return null;
  return createPortal(
    <div ref={attach} className="receipt-print" data-paper={paper} aria-hidden="true">
      {draw(job)}
    </div>,
    document.body,
  );
}
