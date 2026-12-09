"use client";

import { useRef } from "react";

import { Button, buttonVariants } from "@/components/ui/button";

import { labelsText } from "./labels-logic";

/**
 * A labels PDF on the page, with Print (the browser's print dialog: labels never print
 * silently, ADR-053), Download and Open. `pdf.printed` is a recorded print job; `pdf.test`
 * a printer test page (step 7.5), which records nothing.
 */
export function PdfView({ pdf, stale = false }) {
  const frame = useRef(null);
  function print() {
    try {
      frame.current.contentWindow.focus();
      frame.current.contentWindow.print();
    } catch {
      window.open(pdf.url, "_blank", "noopener");
    }
  }
  return (
    <div className="grid gap-2">
      {pdf.test ? (
        <p className="font-medium">
          Test page for &quot;{pdf.test.name}&quot;. Nothing is recorded. Print it on a label sheet, or hold it against
          one, to check the labels line up and the barcodes scan.
          {pdf.test.leftOut && <span className="block text-muted-foreground">Too big for this label, so left out: {pdf.test.leftOut}.</span>}
        </p>
      ) : pdf.printed ? (
        <p className="font-medium">
          Print job {pdf.printed.number} recorded: {labelsText(pdf.printed.label_count)}. Print the PDF now.
        </p>
      ) : (
        <p className="font-medium">Preview{stale ? " (you have changed the choice since: preview again)" : ""}. Nothing is recorded yet.</p>
      )}
      <p className="text-muted-foreground">
        Print at actual size (100 %), not &quot;fit to page&quot;, so the labels line up with the sheet and the barcodes scan.
      </p>
      <div className="flex flex-wrap gap-2">
        {(pdf.printed || pdf.test) && (
          <Button type="button" onClick={print}>
            Print
          </Button>
        )}
        <a className={buttonVariants({ variant: "outline" })} href={pdf.url} download={pdf.name}>
          Download PDF
        </a>
        {/* The desktop app opens no other windows; its PDF viewer is in the page. */}
        {!globalThis.acposDesktop && (
          <a className={buttonVariants({ variant: "outline" })} href={pdf.url} target="_blank" rel="noopener">
            Open in a new tab
          </a>
        )}
      </div>
      <iframe ref={frame} title="Labels PDF" src={pdf.url} className="h-[32rem] w-full rounded-xl border bg-card shadow-card" />
    </div>
  );
}
