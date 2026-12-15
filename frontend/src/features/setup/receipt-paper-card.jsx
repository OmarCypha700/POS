"use client";

import { useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { SaleReceiptBody } from "@/features/checkout/receipt";
import { PAPERS, paperOf } from "@/features/checkout/receipt-paper";
import { useReceiptContext } from "@/features/checkout/receipt-logo";
import { PaperReceipt, useReceiptPrinter } from "@/features/checkout/receipt-printer";
import { testDocument } from "@/features/hardware/receipt-document";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

/** A made-up sale for the test print; never saved. */
function testSale(currency) {
  return {
    receipt_no: "TEST",
    created_at: new Date().toISOString(),
    currency,
    lines: [
      { id: "1", name: "Test item with a long name to see how it wraps", quantity: "2", unit_price: "12.50", line_total: "25.00" },
      { id: "2", name: "Another item", quantity: "1", unit_price: "4.00", line_total: "4.00" },
    ],
    subtotal: "29.00",
    total: "29.00",
    tenders: [{ id: "t", method: "cash", amount: "30.00" }],
    change: "1.00",
  };
}

/**
 * This till's receipt paper (step 7.3, doc 22 §5.5): 80 or 58 mm. Receipts print through the
 * browser's print dialog at that width; choose the receipt printer there.
 */
export function ReceiptPaperCard() {
  const { till, online, reloadTill } = useSync();
  const context = useReceiptContext();
  const canEdit = context.permissions.includes("organisations.register.edit");
  const [paper, setPaper] = useState(paperOf(context.receipt_paper));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const printer = useReceiptPrinter(paper);
  const [printNote, setPrintNote] = useState("");
  const changed = paper !== paperOf(context.receipt_paper);

  async function save() {
    setBusy(true);
    setError("");
    setDone("");
    try {
      await api.patch(`/api/v1/registers/${context.register_id}`, { receipt_paper: paper });
      reloadTill();
      setDone("Saved for this till.");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function testPrint() {
    setPrintNote("");
    const result = await printer.print({
      document: (job) => testDocument({ ...context, receipt_paper: paper }, { now: new Date(job.at) }),
    });
    if (!result.ok) setPrintNote(`Not printed: ${result.problem}`);
    else if (printer.mode !== "dialog") setPrintNote("Sent to the printer.");
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Receipt paper at this till</CardTitle>
        <CardDescription>
          Receipts print at the width of the till&apos;s receipt printer paper. In the print dialog, choose the receipt
          printer; if it adds a header and footer with the date and web address, turn &quot;Headers and footers&quot; off.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid max-w-lg gap-3 text-sm">
        <div className="grid gap-1.5">
          <Label htmlFor="receipt-paper">Paper width ({context.register_code})</Label>
          <select
            id="receipt-paper"
            value={paper}
            disabled={!canEdit || !online}
            onChange={(e) => setPaper(e.target.value)}
            className="h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs"
          >
            {Object.entries(PAPERS).map(([value, p]) => (
              <option key={value} value={value}>
                {p.label}
              </option>
            ))}
          </select>
          {!canEdit && <p className="text-muted-foreground">A manager can change this.</p>}
        </div>
        <FormError>{error}</FormError>
        {done && <p role="status">{done}</p>}
        {printNote && <p role="status" data-testid="test-print-note">{printNote}</p>}
        <div className="flex flex-wrap gap-2">
          {canEdit && online && (
            <Button type="button" disabled={busy || !changed} onClick={save}>
              Save
            </Button>
          )}
          <Button type="button" variant="outline" onClick={testPrint}>
            Print a test receipt
          </Button>
        </div>
        <PaperReceipt printer={printer}>
          {() => <SaleReceiptBody sale={testSale(context.currency ?? "GHS")} context={context} />}
        </PaperReceipt>
      </CardContent>
    </Card>
  );
}
