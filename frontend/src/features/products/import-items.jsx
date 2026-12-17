"use client";

import { Download, Upload } from "lucide-react";
import { useState } from "react";

import { ActionMenu } from "@/components/action-menu";
import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import { downloadFile } from "./download-file";

import { importButtonLabel, importDone, importSummary } from "./import-logic";

function toBase64(buffer) {
  let binary = "";
  const bytes = new Uint8Array(buffer);
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

/**
 * Add many products from an Excel or CSV file, and download them in the same format. The file is checked first and nothing is saved; only a
 * file with no problems can be imported, and then every item is added or none is.
 */
export function ImportItems({ canEdit, canStock, branchId, branchName, onImported, onClose }) {
  const [text, setText] = useState(null);
  const [fileName, setFileName] = useState("");
  const [report, setReport] = useState(null);
  const [done, setDone] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState("add");

  async function chooseFile(event) {
    const file = event.target.files?.[0];
    setReport(null);
    setDone(null);
    setError("");
    if (!file) return;
    setFileName(file.name);
    // An Excel file travels as base64; a CSV file as its text.
    const content = /\.xlsx$/i.test(file.name)
      ? { xlsx: toBase64(await file.arrayBuffer()) }
      : { csv: await file.text() };
    setText(content);
    await run(content, true);
  }

  async function run(content, dryRun, chosenMode = mode) {
    setBusy(true);
    setError("");
    try {
      const result = await api.post("/api/v1/item-imports", {
        ...content, dry_run: dryRun, existing_items: chosenMode, branch: canStock ? branchId : null,
      });
      if (dryRun) setReport(result);
      else {
        setDone(result);
        setReport(null);
        setText(null);
        setFileName("");
        onImported();
      }
    } catch (err) {
      setError(errorMessage(err));
      setReport(null);
    } finally {
      setBusy(false);
    }
  }

  async function changeMode(next) {
    setMode(next);
    setDone(null);
    if (text) await run(text, true, next);
  }

  async function save(path, name) {
    setError("");
    try {
      await downloadFile(path, name);
    } catch (err) {
      setError(errorMessage(err));
    }
  }
  const stockQuery = canStock ? `&branch=${branchId}` : "";

  const clean = report && report.errors.length === 0;
  return (
    <div className="grid gap-4">
      <details className="rounded-lg bg-muted/50 px-3 py-2 text-muted-foreground">
        <summary className="cursor-pointer font-medium text-foreground">What should the file contain?</summary>
        <p className="mt-2">
          The first row names the columns (a downloaded product list can be edited and used as is). Name and price are needed; category, unit, sku,
          barcodes (separate several with ;), cost_price, track_stock (yes or no) and opening_stock are optional.
          {canStock ? ` Opening stock is counted at ${branchName}, only for products with no stock history there.` : ""} The file is checked first, and
          nothing is saved unless every row is fine.
        </p>
      </details>
        {canEdit && (
          <fieldset className="grid gap-1 text-sm">
            <legend className="font-medium">What should the file do?</legend>
            <label className="flex items-start gap-2">
              <input type="radio" name="import-mode" checked={mode === "add"} onChange={() => changeMode("add")} />
              <span>Add new products only. A product that already exists (same SKU or barcode) is reported as a problem.</span>
            </label>
            <label className="flex items-start gap-2">
              <input type="radio" name="import-mode" checked={mode === "update"} onChange={() => changeMode("update")} />
              <span>Add new products and change existing ones. Products are found by SKU or barcode; empty cells are left as they are. Price changes are recorded as new prices.</span>
            </label>
          </fieldset>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-lg border bg-card px-3 text-sm font-medium shadow-xs hover:bg-muted pointer-coarse:min-h-11">
            <Upload aria-hidden="true" className="size-4" />
            {fileName || "Choose an Excel or CSV file"}
            <input type="file" accept=".xlsx,.csv,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              className="sr-only" onChange={chooseFile} disabled={busy} />
          </label>
          <ActionMenu
            label="Get a template"
            icon={Download}
            variant="ghost"
            align="start"
            items={[
              { group: "Blank template", label: "Excel (.xlsx)", onClick: () => save("/api/v1/item-imports?file=xlsx", "items-template.xlsx") },
              { group: "Blank template", label: "CSV (.csv)", onClick: () => save("/api/v1/item-imports?file=csv", "items-template.csv") },
              { group: "Your products, to edit", label: "Excel (.xlsx)", separatorBefore: true, onClick: () => save(`/api/v1/item-exports?file=xlsx${stockQuery}`, "items.xlsx") },
              { group: "Your products, to edit", label: "CSV (.csv)", onClick: () => save(`/api/v1/item-exports?file=csv${stockQuery}`, "items.csv") },
            ]}
          />
        </div>
        <FormError>{error}</FormError>
        {done && (
          <p role="status">
            {importDone(done)}
          </p>
        )}
        {report && (
          <div className="grid gap-3">
            <p role="status">
              {clean
                ? importSummary(report)
                : `${report.errors.length} problem${report.errors.length === 1 ? "" : "s"} found. Fix the file and choose it again. Nothing has been saved.`}
            </p>
            {report.errors.length > 0 && (
              <ul className="grid max-h-64 gap-1 overflow-auto text-sm">
                {report.errors.map((e, i) => (
                  <li key={i}>
                    <strong>{e.line ? `Line ${e.line}` : "File"}{e.name ? ` (${e.name})` : ""}:</strong> {e.problems.join(" ")}
                  </li>
                ))}
              </ul>
            )}
            {clean && report.items.some((i) => i.action === "update") && (
              <ul className="grid max-h-64 gap-1 overflow-auto text-sm">
                {report.items.filter((i) => i.action === "update").map((i) => (
                  <li key={i.line}><strong>Line {i.line} ({i.name}):</strong> {i.changes.join("; ")}</li>
                ))}
              </ul>
            )}
            {report.warnings.length > 0 && (
              <ul className="grid max-h-32 gap-1 overflow-auto text-sm text-muted-foreground">
                {report.warnings.map((w, i) => (
                  <li key={i}>Line {w.line} ({w.name}): {w.message}</li>
                ))}
              </ul>
            )}
          </div>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>Close</Button>
          <Button type="button" disabled={!clean || busy || !(report.created + report.updated)} onClick={() => run(text, false)}>
            {busy ? "Working…" : clean ? importButtonLabel(report) : "Import"}
          </Button>
        </div>
    </div>
  );
}
