"use client";

import { useEffect, useState } from "react";

import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useSync } from "@/features/sync/sync-provider";

import { HARDWARE_CHANGED, safely, useHardwareSettings } from "./desktop-hardware";

const MODES = [
  ["dialog", "Ask each time (print dialog)"],
  ["driver", "Straight to a printer on this computer"],
  ["network", "Straight to a receipt printer on the shop's network"],
];

function formOf(settings) {
  return {
    mode: settings?.receipt?.mode ?? "dialog",
    printer: settings?.receipt?.printer ?? "",
    host: settings?.receipt?.host ?? "",
    port: String(settings?.receipt?.port ?? 9100),
    auto_print: settings?.receipt?.auto_print === true,
    print_logo: settings?.receipt?.print_logo !== false,
    drawer_enabled: settings?.drawer?.enabled === true,
    on_cash_sale: settings?.drawer?.on_cash_sale !== false,
    pin: settings?.drawer?.pin === 1 ? 1 : 0,
  };
}

function settingsOf(form) {
  return {
    version: 1,
    receipt: {
      mode: form.mode,
      printer: form.printer,
      host: form.host.trim(),
      port: form.port.trim() === "" ? 9100 : Number(form.port),
      auto_print: form.mode !== "dialog" && form.auto_print,
      print_logo: form.print_logo,
    },
    drawer: { enabled: form.mode === "network" && form.drawer_enabled, on_cash_sale: form.on_cash_sale, pin: form.pin },
  };
}

/**
 * The receipt printer and cash drawer on this computer (step 7.5, doc 22 §5.7). Desktop app
 * only: a browser can only print through its print dialog. Saved on this computer, not on
 * the server; a manager (organisations.register.edit) changes it.
 */
export function HardwareCard() {
  const { till, drawerOpened } = useSync();
  const { hardware, settings, loaded } = useHardwareSettings();
  const permissions = till.context?.permissions ?? [];
  const canEdit = permissions.includes("organisations.register.edit");
  const canOpenDrawer = permissions.includes("cash_management.drawer.open");
  // Unsaved changes; until there are some, the form shows the saved settings.
  const [edits, setEdits] = useState(null);
  const form = edits ?? (loaded && settings ? formOf(settings) : null);
  const [printers, setPrinters] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");

  useEffect(() => {
    if (!hardware || form?.mode !== "driver" || printers) return;
    let cancelled = false;
    safely(() => hardware.printers()).then((result) => {
      if (cancelled) return;
      if (result.ok) setPrinters(result.printers);
      else setError(result.problem);
    });
    return () => {
      cancelled = true;
    };
  }, [hardware, form?.mode, printers]);

  if (!hardware || !form) return null;
  const set = (key) => (e) => {
    const value = e.target.type === "checkbox" ? e.target.checked : e.target.value;
    setEdits({ ...form, [key]: key === "pin" ? Number(value) : value });
    setNote("");
  };
  const saved = JSON.stringify(settingsOf(formOf(settings))) === JSON.stringify(settingsOf(form));
  const drawerReady = settings?.receipt?.mode === "network" && settings?.drawer?.enabled === true;

  async function save(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNote("");
    const result = await safely(() => hardware.save(settingsOf(form)), "The settings weren't saved.");
    setBusy(false);
    if (!result.ok) {
      setError(result.problem);
      return;
    }
    window.dispatchEvent(new Event(HARDWARE_CHANGED));
    setEdits(null);
    setNote("Saved on this computer.");
  }

  async function testDrawer() {
    setError("");
    setNote("");
    const result = await safely(() => hardware.openDrawer(), "The cash drawer didn't open.");
    if (!result.ok) {
      setError(result.problem);
      return;
    }
    try {
      await drawerOpened({ reason: "no_sale", note: "Drawer test from Settings" });
      setNote("The drawer was sent the signal to open. This is recorded.");
    } catch (err) {
      setError(`The drawer opened, but this till couldn't record it: ${err.message}`);
    }
  }

  const disabled = !canEdit || busy;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Receipt printer and cash drawer on this computer</CardTitle>
        <CardDescription>
          Print receipts without the print dialog, and open the cash drawer on cash sales. A printer problem never stops a
          sale: the till says the receipt didn&apos;t print and offers to print it again. Labels always print through the
          print dialog.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={save} className="grid max-w-lg gap-3 text-sm" aria-label="Receipt printer">
          <div className="grid gap-1.5">
            <Label htmlFor="hw-mode">How receipts print</Label>
            <select id="hw-mode" value={form.mode} onChange={set("mode")} disabled={disabled}
              className="h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs">
              {MODES.map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          </div>

          {form.mode === "driver" && (
            <div className="grid gap-1.5">
              <Label htmlFor="hw-printer">Receipt printer</Label>
              <select id="hw-printer" value={form.printer} onChange={set("printer")} disabled={disabled}
                className="h-10 rounded-lg border bg-card pl-3 text-sm shadow-xs">
                <option value="">{printers ? "Choose…" : "Looking for printers…"}</option>
                {(printers ?? []).map((p) => (
                  <option key={p.name} value={p.name}>{p.label}{p.default ? " (default)" : ""}</option>
                ))}
                {form.printer && printers && !printers.some((p) => p.name === form.printer) && (
                  <option value={form.printer}>{form.printer} (not connected now)</option>
                )}
              </select>
              <p className="text-muted-foreground">
                Printers installed in Windows. The receipt is printed as it looks on screen; the drawer can&apos;t be
                opened this way.
              </p>
            </div>
          )}

          {form.mode === "network" && (
            <div className="flex flex-wrap gap-2">
              <div className="grid flex-1 gap-1.5">
                <Label htmlFor="hw-host">Printer address</Label>
                <Input id="hw-host" value={form.host} onChange={set("host")} disabled={disabled}
                  placeholder="192.168.1.50" autoComplete="off" inputMode="url" />
              </div>
              <div className="grid w-24 gap-1.5">
                <Label htmlFor="hw-port">Port</Label>
                <Input id="hw-port" value={form.port} onChange={set("port")} disabled={disabled} inputMode="numeric" />
              </div>
              <p className="basis-full text-muted-foreground">
                The address of an ESC/POS receipt printer on the shop&apos;s own network (printed on its self-test page).
                Addresses on the internet are refused.
              </p>
            </div>
          )}

          {form.mode !== "dialog" && (
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={form.auto_print} onChange={set("auto_print")} disabled={disabled} />
              Print the receipt by itself after each sale
            </label>
          )}

          {form.mode === "network" && (
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={form.print_logo} onChange={set("print_logo")} disabled={disabled} />
              Print the shop logo at the top (turn off if this printer cannot print pictures)
            </label>
          )}

          {form.mode === "network" && (
            <fieldset className="grid gap-2 rounded-xl bg-muted/60 p-3">
              <legend className="px-1 font-medium">Cash drawer</legend>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={form.drawer_enabled} onChange={set("drawer_enabled")} disabled={disabled} />
                A cash drawer is plugged into this printer
              </label>
              {form.drawer_enabled && (
                <>
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={form.on_cash_sale} onChange={set("on_cash_sale")} disabled={disabled} />
                    Open it on cash sales
                  </label>
                  <div className="grid gap-1.5">
                    <Label htmlFor="hw-pin">Drawer connector</Label>
                    <select id="hw-pin" value={form.pin} onChange={set("pin")} disabled={disabled}
                      className="h-9 w-48 rounded-lg border border-input bg-card shadow-xs px-3 text-sm">
                      <option value={0}>Pin 2 (most drawers)</option>
                      <option value={1}>Pin 5</option>
                    </select>
                  </div>
                  <p className="text-muted-foreground">
                    Every opening is recorded with who opened it. Opening it without a sale needs permission.
                  </p>
                </>
              )}
            </fieldset>
          )}

          {!canEdit && <p className="text-muted-foreground">A manager can change this.</p>}
          <FormError>{error}</FormError>
          {note && <p role="status">{note}</p>}
          <div className="flex flex-wrap gap-2">
            {canEdit && (
              <Button type="submit" disabled={busy || saved}>{busy ? "Saving…" : "Save"}</Button>
            )}
            {drawerReady && canOpenDrawer && saved && (
              <Button type="button" variant="outline" onClick={testDrawer}>Test the drawer</Button>
            )}
          </div>
          {!saved && <p className="text-muted-foreground">Save first, then print a test receipt (above).</p>}
        </form>
      </CardContent>
    </Card>
  );
}
