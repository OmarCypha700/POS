"use client";

import { CardsScreenSkeleton } from "@/components/skeleton-screens";
import { useCallback, useEffect, useRef, useState } from "react";

import { DataTable } from "@/components/data-table";
import { FormError } from "@/components/form-field";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import {
  addChosen,
  fitProblems,
  givenText,
  isPlanRefusal,
  labelCount,
  labelsText,
  MAX_LINES,
  pageCount,
  perPage,
  PLAN_MESSAGE,
  priceChangeText,
  printBody,
  removeChosen,
  setCopies,
  sizeText,
  variantRows,
  withoutBarcode,
} from "./labels-logic";
import { Templates } from "./label-templates";
import { PdfView } from "./pdf-view";

export const PRINT = "labels.label.print";
export const MANAGE = "labels.template.manage";
const selectClass = "h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs";

/** An API error as words, with the plan refusal said plainly. */
function problemText(error) {
  return isPlanRefusal(error) ? PLAN_MESSAGE : errorMessage(error);
}

/**
 * Labels (step 7.2, doc 22 §5.2–5.4): choose products and copies, preview the PDF, print it,
 * and see which shelf labels show an old price. The preview is the same PDF that prints.
 */
export function Labels() {
  const { till, online } = useSync();
  const context = till.context;
  const permissions = context?.permissions ?? [];
  const can = (code) => permissions.includes(code);
  const [branches, setBranches] = useState([]);
  const [chosenBranch, setChosenBranch] = useState(null);
  const branch = chosenBranch ?? context?.branch_id ?? branches[0]?.id ?? "";
  const [templates, setTemplates] = useState(null);
  const [status, setStatus] = useState(null);
  const [chosen, setChosen] = useState([]);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  const refresh = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    if (!online) return undefined;
    let cancelled = false;
    api.get("/api/v1/branches?page_size=200").then(
      (page) => !cancelled && setBranches(page.results.filter((b) => b.is_active !== false)),
      () => {},
    );
    return () => {
      cancelled = true;
    };
  }, [online]);

  useEffect(() => {
    if (!online) return undefined;
    let cancelled = false;
    api.get("/api/v1/label-templates?active=true&page_size=100").then(
      (page) => !cancelled && (setTemplates(page.results), setError("")),
      (err) => !cancelled && setError(problemText(err)),
    );
    return () => {
      cancelled = true;
    };
  }, [online, version]);

  useEffect(() => {
    if (!online || !branch) return undefined;
    let cancelled = false;
    api.get(`/api/v1/label-status?branch=${branch}`).then(
      (found) => !cancelled && setStatus({ branch, ...found }),
      () => !cancelled && setStatus(null),
    );
    return () => {
      cancelled = true;
    };
  }, [online, branch, version]);

  if (!context) return <CardsScreenSkeleton cards={3} />;
  if (!online) {
    return (
      <p className="rounded-xl border border-dashed border-input bg-card/60 px-4 py-10 text-center text-sm text-muted-foreground">
        Printing labels needs an internet connection. Selling keeps working offline.
      </p>
    );
  }
  const branchName = (id) => branches.find((b) => b.id === id)?.name ?? "";
  const add = (rows) => setChosen((c) => addChosen(c, rows).slice(0, MAX_LINES));
  return (
    <section className="grid gap-4">
      <div>
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Labels</h1>
        <p className="max-w-2xl text-sm text-muted-foreground">
          Price labels and barcode stickers, printed from a PDF. The preview is exactly what prints. Each print is
          kept, with the price it showed, so you can see which shelf labels show an old price.
        </p>
      </div>
      <FormError>{error}</FormError>
      {templates && (
        <PrintLabels
          templates={templates}
          branches={branches}
          branch={branch}
          setBranch={(id) => {
            setChosenBranch(id);
            setChosen([]);
          }}
          chosen={chosen}
          setChosen={setChosen}
          add={add}
          canGiveBarcodes={can("catalogue.product.edit")}
          onPrinted={refresh}
        />
      )}
      {status && status.branch === branch && (
        <OutOfDate status={status} branchName={branchName(branch)} add={add} onChanged={refresh} />
      )}
      <PrintJobs branchName={branchName} version={version} />
      {can(MANAGE) && templates && <Templates onChanged={refresh} canPrint={can(PRINT)} />}
    </section>
  );
}

// ---------------------------------------------------------------- printing

function PrintLabels({ templates, branches, branch, setBranch, chosen, setChosen, add, canGiveBarcodes, onPrinted }) {
  const [templateId, setTemplateId] = useState("");
  const template = templates.find((t) => t.id === templateId) ?? templates[0];
  const layout = template?.layout;
  const [start, setStart] = useState("1");
  const [pdf, setPdf] = useState(null); // { url, name, printed: job | null }
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState({ text: "", lines: [] });
  const [given, setGiven] = useState("");

  // A new choice makes the shown PDF out of date.
  const [shownFor, setShownFor] = useState("");
  const key = JSON.stringify([template?.id, template?.version, branch, start, chosen]);
  useEffect(() => () => pdf && URL.revokeObjectURL(pdf.url), [pdf]);

  async function run(kind) {
    const { problem, body } = printBody({ template: template?.id, branch, chosen, startPosition: start, layout });
    if (problem) return setError({ text: problem, lines: [] });
    setBusy(true);
    setError({ text: "", lines: [] });
    try {
      let response;
      let printed = null;
      if (kind === "preview") {
        response = await api.request("/api/v1/label-print-jobs/preview", { method: "POST", body, raw: true });
      } else {
        printed = await api.post("/api/v1/label-print-jobs", body);
        response = await api.getRaw(`/api/v1/label-print-jobs/${printed.id}/pdf`);
      }
      const blob = await response.blob();
      setPdf({
        url: URL.createObjectURL(blob),
        name: printed ? `labels-${printed.number}.pdf` : "label-preview.pdf",
        printed,
      });
      setShownFor(key);
      if (printed) {
        setChosen([]);
        onPrinted();
      }
    } catch (err) {
      setError({ text: problemText(err), lines: fitProblems(err) });
    } finally {
      setBusy(false);
    }
  }

  const count = labelCount(chosen);
  const pages = pageCount(layout, count, start);
  const stale = pdf && !pdf.printed && shownFor !== key;
  const noBarcode = withoutBarcode(chosen.filter((c) => Array.isArray(c.barcodes)));
  return (
    <Card>
      <CardHeader>
        <CardTitle>Print labels</CardTitle>
        <CardDescription>Choose the products, how many of each, and the template. Preview, then print.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 text-sm">
        <div className="flex flex-wrap items-end gap-3">
          <div className="grid gap-1">
            <Label htmlFor="label-template">Template</Label>
            <select id="label-template" className={selectClass} value={template?.id ?? ""} onChange={(e) => setTemplateId(e.target.value)}>
              {templates.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </div>
          {branches.length > 1 && (
            <div className="grid gap-1">
              <Label htmlFor="label-branch">Prices for</Label>
              <select id="label-branch" className={selectClass} value={branch} onChange={(e) => setBranch(e.target.value)}>
                {branches.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            </div>
          )}
          {layout?.kind === "sheet" && (
            <div className="grid gap-1">
              <Label htmlFor="label-start">Start at label</Label>
              <Input id="label-start" inputMode="numeric" className="w-20" value={start} onChange={(e) => setStart(e.target.value)} />
            </div>
          )}
        </div>
        {layout && (
          <p className="text-muted-foreground">
            {sizeText(layout)}.
            {layout.kind === "sheet" &&
              ` On a sheet that is partly used, start at the first free label (1 to ${perPage(layout)}, counted across, then down).`}
          </p>
        )}
        <ProductPicker add={add} />
        <ChosenList chosen={chosen} setChosen={setChosen} />
        {chosen.length > 0 && (
          <p>
            {labelsText(count)}
            {layout?.kind === "sheet" ? ` on ${pages} ${pages === 1 ? "sheet" : "sheets"}` : ""}.
          </p>
        )}
        {canGiveBarcodes && noBarcode.length > 0 && (
          <GiveBarcodes
            rows={noBarcode}
            onGiven={(result) => {
              setChosen((c) =>
                c.map((row) => {
                  const code = result.given.find((g) => g.variant === row.id)?.code;
                  return code ? { ...row, barcodes: [code] } : row;
                }),
              );
              setGiven(givenText(result));
            }}
          />
        )}
        {given && <p role="status">{given}</p>}
        <FormError>{error.text}</FormError>
        {error.lines.length > 0 && (
          <ul className="list-disc pl-5 text-destructive" aria-label="Labels that do not fit">
            {error.lines.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        )}
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" disabled={busy || !chosen.length} onClick={() => run("preview")}>
            {busy ? "Working…" : "Preview"}
          </Button>
          <Button type="button" disabled={busy || !chosen.length} onClick={() => run("print")}>
            {count ? `Print ${labelsText(count)}` : "Print labels"}
          </Button>
        </div>
        {pdf && <PdfView pdf={pdf} stale={stale} />}
      </CardContent>
    </Card>
  );
}

function ProductPicker({ add }) {
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [categories, setCategories] = useState([]);
  const [found, setFound] = useState({ query: "", rows: null });
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    api.get("/api/v1/categories?page_size=200").then(
      (page) => !cancelled && setCategories(page.results.filter((c) => c.is_active)),
      () => {},
    );
    return () => {
      cancelled = true;
    };
  }, []);

  const term = search.trim();
  const query = term || category ? `${term ? `&search=${encodeURIComponent(term)}` : ""}${category ? `&category=${category}` : ""}` : "";
  // Results belong to the query they answer; an empty query shows none.
  const rows = query && found.query === query ? found.rows : null;
  useEffect(() => {
    if (!query) return undefined;
    let cancelled = false;
    const timer = setTimeout(() => {
      api.get(`/api/v1/products?page_size=100&active=true${query}`).then(
        (page) => {
          if (cancelled) return;
          setFound({ query, rows: page.results.flatMap(variantRows).filter((r) => r.active) });
          setError("");
        },
        (err) => !cancelled && setError(errorMessage(err)),
      );
    }, 200);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [query]);

  return (
    <fieldset className="grid gap-2 rounded-xl border bg-card shadow-card p-3">
      <legend className="px-1 font-medium">Add products</legend>
      <div className="flex flex-wrap items-end gap-3">
        <div className="grid flex-1 gap-1">
          <Label htmlFor="label-search">Find</Label>
          <Input id="label-search" placeholder="Name, SKU or barcode" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        {categories.length > 0 && (
          <div className="grid gap-1">
            <Label htmlFor="label-category">Category</Label>
            <select id="label-category" className={selectClass} value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="">Any</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>
      <FormError>{error}</FormError>
      {rows && rows.length === 0 && <p className="text-muted-foreground">No products found.</p>}
      {rows && rows.length > 0 && (
        <>
          <ul className="grid max-h-64 gap-1 overflow-y-auto" aria-label="Products found">
            {rows.map((r) => (
              <li key={r.id} className="flex items-center gap-2">
                <Button type="button" size="sm" variant="outline" onClick={() => add([r])} aria-label={`Add ${r.name}`}>
                  Add
                </Button>
                <span>{r.name}</span>
                <span className="text-muted-foreground">{formatMoney(r.price, r.currency)}</span>
                {r.barcodes.length === 0 && <span className="text-xs text-muted-foreground">no barcode</span>}
              </li>
            ))}
          </ul>
          <Button type="button" size="sm" variant="ghost" className="w-fit" onClick={() => add(rows)}>
            Add all {rows.length} shown
          </Button>
        </>
      )}
    </fieldset>
  );
}

function ChosenList({ chosen, setChosen }) {
  if (!chosen.length) return <p className="text-muted-foreground">No products chosen yet.</p>;
  return (
    <div className="grid gap-1">
      <div className="flex items-center justify-between">
        <span className="font-medium">To print ({chosen.length} products)</span>
        <Button type="button" size="sm" variant="ghost" onClick={() => setChosen([])}>
          Clear
        </Button>
      </div>
      <ul className="grid max-h-80 gap-1 overflow-y-auto" aria-label="Products to print">
        {chosen.map((c) => (
          <li key={c.id} className="flex items-center gap-2">
            <Input
              aria-label={`Copies of ${c.name}`}
              inputMode="numeric"
              className="w-16"
              value={c.copies}
              onChange={(e) => setChosen((list) => setCopies(list, c.id, e.target.value))}
            />
            <span className="flex-1">{c.name}</span>
            <Button type="button" size="sm" variant="ghost" aria-label={`Remove ${c.name}`} onClick={() => setChosen((list) => removeChosen(list, c.id))}>
              Remove
            </Button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function GiveBarcodes({ rows, onGiven }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function give() {
    setBusy(true);
    setError("");
    try {
      const result = await api.post("/api/v1/products/give-barcodes", { variants: rows.map((r) => r.id) });
      setOpen(false);
      onGiven(result);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-2 rounded-md bg-muted/40 p-3">
      <p>
        {rows.length === 1 ? "1 product chosen has" : `${rows.length} products chosen have`} no barcode. Labels print
        without one, or you can give them in-store barcodes.
      </p>
      {!open ? (
        <Button type="button" size="sm" variant="outline" className="w-fit" onClick={() => setOpen(true)}>
          Give these products barcodes
        </Button>
      ) : (
        <div className="grid gap-2">
          <p>
            In-store barcodes start with 04 and <strong>only work in your own shops</strong>: a supplier or another shop
            cannot scan them. Products that already have a barcode keep it.
          </p>
          <FormError>{error}</FormError>
          <div className="flex gap-2">
            <Button type="button" size="sm" disabled={busy} onClick={give}>
              Give {rows.length === 1 ? "1 product a barcode" : `${rows.length} products barcodes`}
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setOpen(false)}>
              Cancel
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- out of date

function OutOfDate({ status, branchName, add, onChanged }) {
  useEffect(() => {
    if (window.location.hash === "#out-of-date") document.getElementById("out-of-date")?.scrollIntoView();
  }, []);
  const [marking, setMarking] = useState([]);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showNever, setShowNever] = useState(false);
  const rows = status.out_of_date;
  const never = status.never_printed;

  async function markDone() {
    if (!marking.length) return setError("Choose the labels you dealt with.");
    setBusy(true);
    setError("");
    try {
      await api.post("/api/v1/label-status/mark-done", { branch: status.branch, variants: marking, reason: reason.trim() });
      setMarking([]);
      setReason("");
      onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const asRows = (list) => list.map((r) => ({ id: r.variant, name: r.name }));
  return (
    <Card id="out-of-date">
      <CardHeader>
        <CardTitle>
          Out of date{branchName ? ` at ${branchName}` : ""}: {status.out_of_date_count}
        </CardTitle>
        <CardDescription>
          Shelf labels printed with a price that has since changed, newest change first. Reprinting clears them; so does
          marking them done, for example when the new price was written on by hand.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        {rows.length === 0 ? (
          <p className="text-muted-foreground">Every printed label shows the current price.</p>
        ) : (
          <>
            <Button type="button" size="sm" className="w-fit" onClick={() => add(asRows(rows))}>
              {rows.length === 1 ? "Add it to print" : `Add all ${rows.length} to print`}
            </Button>
            <div className="max-h-80 overflow-auto">
              <DataTable
                label="Labels showing an old price"
                columns={[
                  {
                    id: "done",
                    header: "Done",
                    className: "w-px",
                    cell: (r) => (
                      <input
                        type="checkbox"
                        aria-label={`Mark ${r.name} done`}
                        checked={marking.includes(r.variant)}
                        onChange={(e) =>
                          setMarking((m) => (e.target.checked ? [...m, r.variant] : m.filter((x) => x !== r.variant)))
                        }
                      />
                    ),
                  },
                  {
                    id: "product",
                    header: "Product",
                    sortValue: (r) => r.name,
                    cell: (r) => (
                      <>
                        {r.name}
                        <span className="block text-xs text-muted-foreground sm:hidden">{priceChangeText(r, formatMoney)}</span>
                      </>
                    ),
                  },
                  { id: "price", header: "Price", hideBelow: "sm", cell: (r) => priceChangeText(r, formatMoney) },
                  {
                    id: "printed",
                    header: "Printed",
                    hideBelow: "md",
                    sortValue: (r) => r.printed_at,
                    cell: (r) => (
                      <span className="text-muted-foreground">
                        {new Date(r.printed_at).toLocaleDateString()} (job {r.print_job})
                      </span>
                    ),
                  },
                  {
                    id: "changed",
                    header: "Changed",
                    hideBelow: "lg",
                    sortValue: (r) => r.changed_at,
                    cell: (r) => <span className="text-muted-foreground">{new Date(r.changed_at).toLocaleString()}</span>,
                  },
                ]}
                rows={rows}
                rowKey={(r) => r.variant}
              />
            </div>
            {marking.length > 0 && (
              <div className="flex flex-wrap items-end gap-2">
                <div className="grid flex-1 gap-1">
                  <Label htmlFor="mark-reason">Why (optional)</Label>
                  <Input id="mark-reason" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)}
                    placeholder="For example: price written on by hand" />
                </div>
                <Button type="button" variant="outline" disabled={busy} onClick={markDone}>
                  Mark {marking.length} done without reprinting
                </Button>
              </div>
            )}
            <FormError>{error}</FormError>
          </>
        )}
        <div className="grid gap-2 border-t pt-3">
          <div className="flex flex-wrap items-center gap-2">
            <span>{status.never_printed_count} products have never had a label printed here.</span>
            {never.length > 0 && (
              <Button type="button" size="sm" variant="ghost" onClick={() => setShowNever((s) => !s)}>
                {showNever ? "Hide" : "Show"}
              </Button>
            )}
          </div>
          {showNever && (
            <>
              <ul className="grid max-h-48 gap-0.5 overflow-y-auto" aria-label="Never printed">
                {never.map((r) => (
                  <li key={r.variant}>
                    {r.name} <span className="text-muted-foreground">{r.current_price == null ? "" : formatMoney(r.current_price, r.currency)}</span>
                  </li>
                ))}
              </ul>
              <Button type="button" size="sm" variant="outline" className="w-fit" onClick={() => add(asRows(never))}>
                Add {Math.min(never.length, MAX_LINES)} to print
              </Button>
            </>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

// ---------------------------------------------------------------- print jobs

function PrintJobs({ branchName, version }) {
  const [jobs, setJobs] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    api.get("/api/v1/label-print-jobs?page_size=20").then(
      (page) => !cancelled && setJobs(page.results),
      (err) => !cancelled && setError(problemText(err)),
    );
    return () => {
      cancelled = true;
    };
  }, [version]);

  async function open(job) {
    setError("");
    const view = window.open("", "_blank");
    try {
      const response = await api.getRaw(`/api/v1/label-print-jobs/${job.id}/pdf`);
      const url = URL.createObjectURL(await response.blob());
      if (view) view.location.href = url;
      else window.location.assign(url);
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      view?.close();
      setError(errorMessage(err));
    }
  }

  if (!jobs || jobs.length === 0) return error ? <FormError>{error}</FormError> : null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Recent prints</CardTitle>
        <CardDescription>Open a print again exactly as it was, with the prices it showed then.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-1 text-sm">
        <FormError>{error}</FormError>
        <ul className="grid gap-1">
          {jobs.map((job) => (
            <li key={job.id} className="flex flex-wrap items-center gap-2">
              <Button type="button" size="sm" variant="outline" onClick={() => open(job)}>
                Print job {job.number}
              </Button>
              <span>{new Date(job.created_at).toLocaleString()}</span>
              <span className="text-muted-foreground">
                {labelsText(job.label_count)}, {job.template_name}, {branchName(job.branch)}, by {job.printed_by_name}
              </span>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
