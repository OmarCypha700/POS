"use client";

import { CircleCheck, CircleHelp, CircleX } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { FormError, FormField } from "@/components/form-field";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { ApprovalPinCard } from "@/features/approvals/approvals";
import { TillOfflineApprovers } from "@/features/approvals/offline-keys-card";
import { ApprovalRulesCard } from "@/features/approvals/approval-rules";
import { TwoStepCard, TwoStepRequirementCard } from "@/features/auth/two-step";
import { FEATURE_TWO_STEP } from "@/features/auth/two-step-logic";
import { HardwareCard } from "@/features/hardware/hardware-card";
import { RolesCard } from "@/features/roles/roles";
import { MyPasswordCard } from "@/features/staff/staff";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";

import { deviceChecks } from "./device-check";
import { ReceiptPaperCard } from "./receipt-paper-card";
import { api } from "@/services/api/client";
import { moveReportApi } from "@/services/api/move-report";
import { organisationApi } from "@/services/api/organisation";

const LIMIT_LABELS = {
  "limits.products": "Products",
  "limits.customers": "Customers",
  "limits.staff": "Staff",
  "limits.devices": "Devices",
  "limits.registers": "Tills",
  "limits.branches": "Branches",
};

/** Settings (step 3.6): business details for receipts and plan usage. Online only. */
export function Settings() {
  const { till, online } = useSync();
  if (!till.context) return <p className="text-sm text-muted-foreground">Loading…</p>;
  const permissions = till.context.permissions ?? [];
  return (
    <section className="grid gap-4">
      <div>
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Settings</h1>
        {!online && <p className="text-sm text-muted-foreground">Connect to change business settings.</p>}
      </div>
      {online && permissions.includes("organisations.organisation.edit") && <ReceiptDetails />}
      {online && permissions.includes("organisations.organisation.edit") && <ShiftSetting />}
      {online && permissions.includes("approvals.request.approve") && <ApprovalPinCard />}
      {online && permissions.includes("access_control.role.view") && <RolesCard />}
      {online && permissions.includes("approvals.request.view") && <ApprovalRulesCard />}
      {online && permissions.includes("subscriptions.subscription.view") && <PlanUsage />}
      {online && permissions.includes("migration.data.export") && <DownloadData />}
      {online && permissions.includes("migration.data.export") && <MoveReportCard />}
      {online && <MyPasswordCard />}
      {FEATURE_TWO_STEP && online && <TwoStepCard business={till.context.business_name} />}
      {FEATURE_TWO_STEP && online && permissions.includes("access_control.two_step.require") && (
        <TwoStepRequirementCard />
      )}
      {till.context.register_id && <ReceiptPaperCard />}
      {till.context.register_id && <HardwareCard />}
      {till.context.register_id && <TillOfflineApprovers />}
      <DeviceCheck />
    </section>
  );
}

/** What this browser can do for offline selling; works offline (step 3.8). */
function DeviceCheck() {
  const [checks, setChecks] = useState(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let cancelled = false;
    deviceChecks().then((found) => !cancelled && setChecks(found));
    return () => {
      cancelled = true;
    };
  }, [version]);

  if (!checks) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>This device</CardTitle>
        <CardDescription>What this phone or computer can do for selling offline.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        <ul className="grid max-w-lg gap-2 text-sm" data-testid="device-checks">
          {checks.map((c) => (
            <li key={c.id} className="flex gap-2" data-check={c.id} data-ok={String(c.ok)}>
              <span aria-hidden className={c.ok ? "text-success" : c.ok === false ? "text-warning" : "text-muted-foreground"}>
                {c.ok ? <CircleCheck className="mt-0.5 size-4" /> : c.ok === false ? <CircleX className="mt-0.5 size-4" /> : <CircleHelp className="mt-0.5 size-4" />}
              </span>
              <span className="grid">
                <span className="font-medium">
                  {c.label}
                  <span className="sr-only">: {c.ok === true ? "yes" : c.ok === false ? "no" : "unknown"}</span>
                </span>
                <span className="text-muted-foreground">{c.detail}</span>
              </span>
            </li>
          ))}
        </ul>
        <div>
          <Button type="button" size="sm" variant="outline" onClick={() => setVersion((v) => v + 1)}>
            Check again
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

/** "Download my data" (step 3.7): everything the business has, as one zip. */
function DownloadData() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");

  async function download() {
    setBusy(true);
    setError("");
    setDone("");
    try {
      const response = await api.getRaw("/api/v1/data-export");
      const blob = await response.blob();
      const disposition = response.headers.get("Content-Disposition") ?? "";
      const name = /filename="?([^";]+)"?/.exec(disposition)?.[1] ?? "acpos-data.zip";
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = name;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
      setDone(`Downloaded ${name}.`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Your data</CardTitle>
        <CardDescription>
          Everything recorded for your business in one zip file: products, stock, sales, customers
          and what they owe, expenses, staff and the audit trail. It includes a checked summary of
          the totals. Passwords and sign-in tokens are never included. Sales still on a device
          are included once it has synced.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-2">
        <div>
          <Button type="button" onClick={download} disabled={busy}>
            {busy ? "Preparing…" : "Download my data"}
          </Button>
        </div>
        <FormError>{error}</FormError>
        {done && <p role="status" className="text-sm text-success">{done}</p>}
      </CardContent>
    </Card>
  );
}

/** A business that was moved here (or away) has its report (step 9.6). */
function MoveReportCard() {
  const [report, setReport] = useState(null);
  useEffect(() => {
    let cancelled = false;
    moveReportApi.summary().then(
      (found) => !cancelled && setReport(found.report),
      () => {},
    );
    return () => {
      cancelled = true;
    };
  }, []);
  if (!report) return null;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Move report</CardTitle>
        <CardDescription>
          What was moved between servers, the totals on both and whether they match.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Link href="/move-report/" className={buttonVariants({ variant: "outline" })}>
          Open the report
        </Link>
      </CardContent>
    </Card>
  );
}

function ReceiptDetails() {
  const { till, reloadTill } = useSync();
  const [form, setForm] = useState(null);
  const [branch, setBranch] = useState(null);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const branchId = till.context.branch_id;
  const canEditBranch = till.context.permissions.includes("organisations.branch.edit");

  useEffect(() => {
    let cancelled = false;
    Promise.all([organisationApi.getOrganisation(), organisationApi.listBranches()]).then(
      ([org, branches]) => {
        if (cancelled) return;
        const here = branches.find((b) => b.id === branchId) ?? branches[0] ?? null;
        setBranch(here);
        setForm({
          trading_name: org.trading_name || org.legal_name,
          phone: org.phone,
          tin: org.tin,
          receipt_footer: org.receipt_footer,
          address: here?.address ?? "",
        });
      },
      (err) => !cancelled && setError(errorMessage(err)),
    );
    return () => {
      cancelled = true;
    };
  }, [branchId]);

  if (!form) return error ? <FormError>{error}</FormError> : null;
  const set = (name) => (e) => setForm({ ...form, [name]: e.target.value });

  async function save(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setDone("");
    try {
      const { address, ...organisation } = form;
      await organisationApi.updateOrganisation({
        ...organisation,
        trading_name: organisation.trading_name.trim(),
        phone: organisation.phone.trim(),
        tin: organisation.tin.trim(),
        receipt_footer: organisation.receipt_footer.trim(),
      });
      if (branch && canEditBranch && address.trim() !== (branch.address ?? "")) {
        setBranch(await organisationApi.updateBranch(branch.id, { address: address.trim() }));
      }
      reloadTill(); // receipts on this device pick up the new details
      setDone("Saved. Receipts on this device show the new details now; other devices at their next start.");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Business details on receipts</CardTitle>
        <CardDescription>Printed and shared receipts show these. Leave out anything you don&apos;t want shown.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={save} className="grid max-w-lg gap-3">
          <FormField id="settings-name" label="Business name" value={form.trading_name} maxLength={200}
            required onChange={set("trading_name")} />
          {branch && (
            <div className="grid gap-1.5">
              <Label htmlFor="settings-address">Address ({branch.name})</Label>
              <textarea id="settings-address" value={form.address} rows={2} disabled={!canEditBranch}
                className="rounded-lg border border-input bg-card px-3 py-2 text-sm shadow-xs"
                placeholder="e.g. Shop 12, Makola Market, Accra" onChange={set("address")} />
            </div>
          )}
          <FormField id="settings-phone" label="Phone (optional)" value={form.phone} maxLength={30}
            inputMode="tel" autoComplete="off" onChange={set("phone")} />
          <FormField id="settings-tin" label="TIN (optional)" value={form.tin} maxLength={50}
            autoComplete="off" onChange={set("tin")} />
          <p className="-mt-2 text-xs text-muted-foreground">
            Shown as given. This app does not calculate tax.
          </p>
          <FormField id="settings-footer" label="Message at the bottom (optional)" value={form.receipt_footer}
            maxLength={120} placeholder="e.g. Thank you for buying!" autoComplete="off" onChange={set("receipt_footer")} />
          <FormError>{error}</FormError>
          {done && <p role="status" className="text-sm text-success">{done}</p>}
          <div>
            <Button type="submit" disabled={busy || !form.trading_name.trim()}>{busy ? "Saving…" : "Save"}</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function PlanUsage() {
  const [data, setData] = useState(null);

  useEffect(() => {
    let cancelled = false;
    organisationApi.getPlanUsage().then(
      (found) => !cancelled && setData(found),
      (err) => !cancelled && setData({ error: errorMessage(err) }),
    );
    return () => {
      cancelled = true;
    };
  }, []);

  if (data === null) return null;
  if (data.error) return <FormError>{data.error}</FormError>;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Your plan: {data.plan_name}</CardTitle>
        <CardDescription>How much of your plan you are using.</CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="grid max-w-lg gap-3" data-testid="plan-usage">
          {data.items.map((item) => (
            <UsageRow key={item.key} item={item} />
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

function UsageRow({ item }) {
  const label = LIMIT_LABELS[item.key] ?? item.key;
  const unlimited = item.limit === null;
  const share = unlimited || item.limit === 0 ? 0 : Math.min(1, item.used / item.limit);
  const full = !unlimited && item.used >= item.limit;
  return (
    <li className="grid gap-1 text-sm">
      <p className="flex justify-between">
        <span>{label}</span>
        <span className={full ? "font-medium text-warning" : ""}>
          {unlimited ? `${item.used} (no limit)` : `${item.used} of ${item.limit}`}
        </span>
      </p>
      {!unlimited && (
        <div className="h-1.5 rounded-full bg-muted" role="progressbar" aria-label={label}
          aria-valuemin={0} aria-valuemax={item.limit} aria-valuenow={item.used}>
          <div className={`h-1.5 rounded-full ${full ? "bg-highlight" : "bg-primary"}`}
            style={{ width: `${share * 100}%` }} />
        </div>
      )}
      {full && <p className="text-xs text-muted-foreground">Limit reached.</p>}
    </li>
  );
}

/** Till shifts on or off for the whole business (step 4.1, doc 16 D3). */
function ShiftSetting() {
  const { reloadTill } = useSync();
  const [org, setOrg] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    organisationApi.getOrganisation().then(
      (result) => !cancelled && setOrg(result),
      (err) => !cancelled && setError(errorMessage(err)),
    );
    return () => {
      cancelled = true;
    };
  }, []);

  if (!org) return error ? <FormError>{error}</FormError> : null;
  const choice = org.use_shifts === null ? "default" : org.use_shifts ? "on" : "off";

  async function choose(value) {
    setBusy(true);
    setError("");
    try {
      const use = value === "default" ? null : value === "on";
      setOrg(await organisationApi.updateOrganisation({ use_shifts: use }));
      reloadTill();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const options = [
    ["default", "Your plan's default (on for Business plans, off for Mobile plans)"],
    ["on", "On: tills ask for the float and close with a count"],
    ["off", "Off: no shifts"],
  ];
  return (
    <Card>
      <CardHeader>
        <CardTitle>Till shifts</CardTitle>
        <CardDescription>
          With shifts on, each till opens with the cash in the drawer and closes with a count; the app
          works out the cash expected and records any difference. Selling is never blocked.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <fieldset className="grid gap-2 text-sm" disabled={busy}>
          <legend className="sr-only">Till shifts</legend>
          {options.map(([value, label]) => (
            <label key={value} className="flex items-center gap-2">
              <input type="radio" name="use-shifts" value={value} checked={choice === value}
                onChange={() => choose(value)} />
              {label}
            </label>
          ))}
        </fieldset>
        <p className="mt-2 text-sm text-muted-foreground" data-testid="shifts-state">
          Shifts are {org.shifts_on ? "on" : "off"}. Other tills pick this up at their next start.
        </p>
        <FormError>{error}</FormError>
      </CardContent>
    </Card>
  );
}
