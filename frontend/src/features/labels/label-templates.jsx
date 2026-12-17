"use client";

import { Archive, ArchiveRestore, Copy, FileText, MoreHorizontal } from "lucide-react";
import { useEffect, useState } from "react";

import { ActionMenu } from "@/components/action-menu";
import { Dialog } from "@/components/dialog";
import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { errorMessage } from "@/lib/errors";
import { api } from "@/services/api/client";

import { BARCODE_TYPES, copyName, FIELD_LABELS, formToLayout, layoutToForm, sizeText } from "./labels-logic";
import { PdfView } from "./pdf-view";

const selectClass = "h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs";

/**
 * Label templates (step 7.2, doc 22 §5.2): copy a starter, measure your own sheets or labels,
 * choose what shows. A change makes a new version; earlier prints keep theirs.
 */
export function Templates({ onChanged, canPrint = false }) {
  const [list, setList] = useState(null);
  const [testPdf, setTestPdf] = useState(null); // { url, name, test: { name, leftOut } }
  const [testing, setTesting] = useState(null);
  useEffect(() => () => testPdf && URL.revokeObjectURL(testPdf.url), [testPdf]);
  const [editing, setEditing] = useState(null);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  const changed = () => {
    setVersion((v) => v + 1);
    onChanged();
  };

  useEffect(() => {
    let cancelled = false;
    api.get("/api/v1/label-templates?page_size=100").then(
      (page) => !cancelled && setList(page.results),
      (err) => !cancelled && setError(errorMessage(err)),
    );
    return () => {
      cancelled = true;
    };
  }, [version]);

  async function act(promise) {
    setError("");
    try {
      const template = await promise;
      changed();
      return template;
    } catch (err) {
      setError(errorMessage(err));
      return null;
    }
  }

  async function copy(t) {
    const made = await act(api.post("/api/v1/label-templates", { name: copyName(t.name, list), copy_from: t.id }));
    if (made) setEditing(made.id);
  }

  /** The printer test page at this template's size (step 7.5): nothing is recorded. */
  async function testPage(t) {
    setError("");
    setTesting(t.id);
    try {
      const response = await api.getRaw(`/api/v1/label-templates/${t.id}/test-page`);
      const blob = await response.blob();
      setTestPdf({
        url: URL.createObjectURL(blob),
        name: "label-test-page.pdf",
        test: { name: t.name, leftOut: response.headers.get("x-left-out") ?? "" },
      });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setTesting(null);
    }
  }

  const shown = list?.find((t) => t.id === editing);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Label templates</CardTitle>
        <CardDescription>
          Copy a template to match your own label sheets or label printer: measure a sheet with a ruler and enter the
          sizes. Changing a template doesn&apos;t change prints already made.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        <FormError>{error}</FormError>
        {list && (
          <ul className="grid gap-1">
            {list.map((t) => (
              <li key={t.id} className="flex flex-wrap items-center gap-2">
                <span className={t.is_active ? "font-medium" : "text-muted-foreground"}>{t.name}</span>
                <span className="text-muted-foreground">
                  {sizeText(t.layout)}, version {t.version}
                  {t.is_active ? "" : ", archived"}
                </span>
                <span className="ml-auto flex gap-1">
                  <Button type="button" size="sm" variant="outline" onClick={() => setEditing(editing === t.id ? null : t.id)}>
                    Change
                  </Button>
                  <ActionMenu
                    ariaLabel={`More for ${t.name}`}
                    icon={MoreHorizontal}
                    chevron={false}
                    variant="ghost"
                    size="icon-sm"
                    items={[
                      { label: "Copy", icon: Copy, onClick: () => copy(t) },
                      canPrint && t.is_active && { label: testing === t.id ? "Making…" : "Test page", icon: FileText, disabled: testing === t.id, onClick: () => testPage(t) },
                      {
                        label: t.is_active ? "Archive" : "Bring back",
                        icon: t.is_active ? Archive : ArchiveRestore,
                        separatorBefore: true,
                        onClick: () => act(api.patch(`/api/v1/label-templates/${t.id}`, { is_active: !t.is_active })),
                      },
                    ]}
                  />
                </span>
              </li>
            ))}
          </ul>
        )}
        {testPdf && <PdfView pdf={testPdf} />}
        {shown && (
          <Dialog open onClose={() => setEditing(null)} title={`Change ${shown.name}`} className="w-[min(40rem,calc(100vw-1.5rem))]">
            <TemplateForm
              key={`${shown.id}-${shown.version}`}
              template={shown}
              onSaved={() => {
                setEditing(null);
                changed();
              }}
              onCancel={() => setEditing(null)}
            />
          </Dialog>
        )}
      </CardContent>
    </Card>
  );
}

function TemplateForm({ template, onSaved, onCancel }) {
  const [name, setName] = useState(template.name);
  const [form, setForm] = useState(() => layoutToForm(template.layout));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));
  const sheet = form.kind === "sheet";

  async function save(event) {
    event.preventDefault();
    const { problem, layout } = formToLayout(form);
    if (problem) return setError(problem);
    if (!name.trim()) return setError("Give the template a name.");
    setBusy(true);
    setError("");
    try {
      await api.patch(`/api/v1/label-templates/${template.id}`, { name: name.trim(), layout });
      onSaved();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const mm = (key, label) => <MmField key={key} id={`tpl-${key}`} label={label} value={form[key]} onChange={set(key)} />;
  return (
    <form onSubmit={save} className="grid gap-4" aria-label={`Change ${template.name}`}>
      <div className="grid gap-1">
        <Label htmlFor="tpl-name">Name</Label>
        <Input id="tpl-name" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
      </div>
      <fieldset className="flex flex-wrap items-end gap-3">
        <legend className="mb-1 font-medium">{sheet ? "Sheet (A4), in mm" : "Label printer, in mm"}</legend>
        {mm("width", "Label width")}
        {mm("height", "Label height")}
        {sheet && mm("columns", "Across")}
        {sheet && mm("rows", "Down")}
        {sheet && mm("top", "Top margin")}
        {sheet && mm("left", "Left margin")}
        {sheet && mm("gapX", "Gap across")}
        {sheet && mm("gapY", "Gap down")}
        {mm("padding", "Space inside")}
        {!sheet && (
          <div className="grid gap-1">
            <Label htmlFor="tpl-dpi">Printer resolution</Label>
            <select id="tpl-dpi" className={selectClass} value={form.dpi} onChange={set("dpi")}>
              <option value="203">203 dpi</option>
              <option value="300">300 dpi</option>
            </select>
          </div>
        )}
      </fieldset>
      <fieldset className="grid gap-2">
        <legend className="mb-1 font-medium">What the label shows (text size in points)</legend>
        {Object.entries(FIELD_LABELS).map(([key, label]) => (
          <div key={key} className="flex flex-wrap items-center gap-2">
            <label className="flex w-48 items-center gap-2">
              <input type="checkbox" checked={form[`${key}Show`]} onChange={set(`${key}Show`)} />
              {label}
            </label>
            <Input aria-label={`${label} size`} inputMode="numeric" className="w-16" value={form[`${key}Size`]} onChange={set(`${key}Size`)} />
            {key === "text" && form.textShow && (
              <Input aria-label="Your own line of text" maxLength={60} className="flex-1" value={form.textValue} onChange={set("textValue")} />
            )}
          </div>
        ))}
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex w-48 items-center gap-2">
            <input type="checkbox" checked={form.barcodeShow} onChange={set("barcodeShow")} />
            Barcode
          </label>
          {form.barcodeShow && (
            <>
              <select aria-label="Barcode type" className={selectClass} value={form.barcodeType} onChange={set("barcodeType")}>
                {BARCODE_TYPES.map((b) => (
                  <option key={b.value} value={b.value}>
                    {b.label}
                  </option>
                ))}
              </select>
              <Input aria-label="Barcode height (mm)" inputMode="decimal" className="w-16" value={form.barcodeHeight} onChange={set("barcodeHeight")} />
              <span className="text-muted-foreground">mm high</span>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={form.barcodeDigits} onChange={set("barcodeDigits")} />
                Digits under it
              </label>
            </>
          )}
        </div>
      </fieldset>
      <FormError>{error}</FormError>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={busy}>
          {busy ? "Saving…" : "Save as a new version"}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function MmField({ id, label, value, onChange }) {
  return (
    <div className="grid gap-1">
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} inputMode="decimal" className="w-20" value={value} onChange={onChange} />
    </div>
  );
}
