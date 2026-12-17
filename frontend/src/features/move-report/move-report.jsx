"use client";

import { TableScreenSkeleton } from "@/components/skeleton-screens";
import { useEffect, useState } from "react";

import { DataTable } from "@/components/data-table";
import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { moveReportApi } from "@/services/api/move-report";

import { approval, handoverText, verdict, when } from "./move-report-logic";

/**
 * The reconciliation report of the business's move (step 9.6, doc 25 §5.5): what was moved,
 * the totals on both servers and whether they match. Printable, and downloadable as a file.
 */
export function MoveReport() {
  const { till, online } = useSync();
  const [state, setState] = useState({ loading: true, report: null, error: "" });
  const allowed = till.context?.permissions?.includes("migration.data.export") ?? false;

  useEffect(() => {
    if (!online || !allowed) return undefined;
    let cancelled = false;
    moveReportApi.summary().then(
      (found) => !cancelled && setState({ loading: false, report: found.report, error: "" }),
      (err) => !cancelled && setState({ loading: false, report: null, error: errorMessage(err) }),
    );
    return () => {
      cancelled = true;
    };
  }, [online, allowed]);

  // Who is signed in isn't known until the till has loaded.
  if (till.loading) return <TableScreenSkeleton filters selects={2} columns={5} />;
  if (!allowed) return <p className="text-sm text-muted-foreground">Only the owner can see the move report.</p>;
  if (!online && !state.report) return <p className="text-sm text-muted-foreground">Connect to see the move report.</p>;
  if (state.loading) return <TableScreenSkeleton filters selects={2} columns={5} />;
  if (state.error) return <FormError>{state.error}</FormError>;
  if (!state.report) return <p className="text-sm text-muted-foreground">This business has not been moved.</p>;
  return <Report report={state.report} />;
}

function Report({ report }) {
  const [error, setError] = useState("");

  async function download() {
    setError("");
    try {
      const response = await moveReportApi.file();
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `acpos-move-report-${report.migration_id}.json`;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  return (
    <article className="printed-report grid gap-4">
      <header className="grid gap-1">
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Move report</h1>
        <p className={report.passed ? "font-medium text-success" : "font-medium text-destructive"}>
          {verdict(report)}
        </p>
        <p className="text-sm text-muted-foreground">
          {report.business}. Checked {when(report.created_at)}. {report.records.source} records on the
          old server, {report.records.destination} on the new one. Audit trail {report.audit_trail}.
        </p>
        <p className="text-xs break-all text-muted-foreground">
          Package {report.migration_id}, checksum {report.package_sha256}. Versions: old{" "}
          {report.source_version}, new {report.destination_version}.
        </p>
      </header>

      <div className="no-print flex flex-wrap gap-2">
        <Button type="button" onClick={() => window.print()}>Print</Button>
        <Button type="button" variant="outline" onClick={download}>Download the file</Button>
      </div>
      <FormError>{error}</FormError>

      <Section title="Totals">
        <Totals lines={report.lines} />
        <p className="mt-2 text-sm text-muted-foreground">
          {report.other_checks} further checks are in the file.
        </p>
      </Section>

      {report.branches.map((branch) => (
        <Section key={branch.name} title={branch.name}>
          <Totals lines={branch.lines} />
        </Section>
      ))}
      <p className="text-sm text-muted-foreground">
        Each branch compared day by day (days are in UTC): {report.branch_days.compared}
        {report.branch_days.different.length === 0
          ? "; all match."
          : `; these differ: ${report.branch_days.different.join(", ")}.`}
      </p>

      {report.differences.length > 0 && (
        <Section title="Differences">
          <ul className="grid gap-2 text-sm">
            {report.differences.map((difference) => (
              <li key={difference.what}>
                <span className="font-medium">{difference.what}</span>: old {difference.source}, new{" "}
                {difference.destination}. {approval(difference.explanation)}
              </li>
            ))}
          </ul>
        </Section>
      )}

      {report.handover && (
        <Section title="Opened on the new server">
          <div className="grid gap-2 text-sm">
            <p>
              {when(report.handover.at)}, on the plan {report.handover.plan}. {handoverText(report.handover)}
            </p>
            {report.handover.plan_notes.map((note) => (
              <p key={note.what}>
                <span className="font-medium">{note.what}</span>: {approval(note.explanation)}
              </p>
            ))}
          </div>
        </Section>
      )}

      <Section title="What to do next">
        <ol className="list-decimal pl-5 text-sm">
          {report.next_steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      </Section>
    </article>
  );
}

function Section({ title, children }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

function Totals({ lines }) {
  return (
    <DataTable
      bare
      label="Totals compared"
      columns={[
        { id: "total", header: "Total", srOnly: true, rowHeader: true, cell: (line) => line.label },
        { id: "source", header: "Old server", numeric: true, cell: (line) => line.source },
        { id: "destination", header: "New server", numeric: true, cell: (line) => line.destination },
        {
          id: "match",
          header: "Match",
          cell: (line) => <span className={line.match ? "" : "font-medium text-destructive"}>{line.match ? "Yes" : "No"}</span>,
        },
      ]}
      rows={lines}
      rowKey={(line) => line.label}
      rowClassName={() => "break-inside-avoid"}
    />
  );
}
