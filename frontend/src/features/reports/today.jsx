"use client";

import { TodayScreenSkeleton } from "@/components/skeleton-screens";
import { SkeletonStats } from "@/components/skeleton";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";

import { ShareBar, StatGrid, StatTile } from "@/components/data-viz";
import { FormError } from "@/components/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatMoney } from "@/domain/money";
import { isRecordedMethod, PAYMENT_LABELS, PAYMENT_METHODS } from "@/domain/sale";
import { addDays, businessDate, DEFAULT_TIME_ZONE } from "@/domain/time";
import { useSync } from "@/features/sync/sync-provider";
import { errorMessage } from "@/lib/errors";
import { deviceDaySummary } from "@/offline/reports/daily-summary";
import { api } from "@/services/api/client";

/**
 * The day's summary (step 3.5). "This device" works offline from what was recorded here.
 * Managers also see the server's figures for the whole business, or for this device only,
 * which match the device's once everything has been sent.
 */
export function Today() {
  const { till, status, online } = useSync();
  const timeZone = till.context?.timezone || DEFAULT_TIME_ZONE;
  const [date, setDate] = useState(() => businessDate(new Date(), timeZone));
  const permissions = till.context?.permissions ?? [];
  const canViewBusiness = permissions.includes("reporting.summary.view");

  if (!till.context) return <TodayScreenSkeleton />;
  const today = businessDate(new Date(), timeZone);

  return (
    <section className="grid gap-5">
      <div>
        <h1 className="text-2xl font-semibold sm:text-[1.75rem]">Today</h1>
        <p className="text-sm text-muted-foreground">
          The day&apos;s sales, money in and money out. Days run midnight to midnight, {timeZone} time.
        </p>
      </div>
      <div className="flex flex-wrap items-end gap-2 rounded-2xl border bg-card p-4 shadow-card">
        <div className="grid gap-1.5">
          <Label htmlFor="summary-date">Day</Label>
          <Input id="summary-date" type="date" value={date} max={today}
            onChange={(e) => e.target.value && setDate(e.target.value)} className="w-44" />
        </div>
        <Button type="button" variant="outline" onClick={() => setDate(addDays(date, -1))}>
          <ChevronLeft aria-hidden="true" />
          Previous day
        </Button>
        <Button type="button" variant="outline" disabled={date >= today} onClick={() => setDate(addDays(date, 1))}>
          Next day
          <ChevronRight aria-hidden="true" />
        </Button>
        {date !== today && <Button type="button" variant="ghost" onClick={() => setDate(today)}>Back to today</Button>}
      </div>
      <DeviceSummary date={date} timeZone={timeZone} currency={till.context.currency} status={status} />
      {canViewBusiness && online && (
        <ServerSummary date={date} currency={till.context.currency} deviceId={till.context.device_id} status={status} />
      )}
      {canViewBusiness && !online && (
        <p className="rounded-2xl border border-dashed border-input bg-card/60 px-4 py-8 text-center text-sm text-muted-foreground">
          Connect to see the whole business.
        </p>
      )}
    </section>
  );
}

function DeviceSummary({ date, timeZone, currency, status }) {
  const { repo } = useSync();
  const [summary, setSummary] = useState(null);
  const [hasCost, setHasCost] = useState(false);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      deviceDaySummary(repo, { date, timeZone, currency }),
      repo.query("variants"),
    ]).then(([found, variants]) => {
      if (cancelled) return;
      setSummary(found);
      setHasCost(variants.some((v) => v.cost_price != null));
    });
    return () => {
      cancelled = true;
    };
  }, [repo, date, timeZone, currency, status]);

  if (summary === null) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>This device</CardTitle>
        <CardDescription>
          Works offline. Only what was recorded on this device.
          {summary.unsent > 0 && (
            <span className="block text-warning" data-testid="unsent-note">
              {summary.unsent} {summary.unsent === 1 ? "record has" : "records have"} not reached the server yet.
            </span>
          )}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Figures summary={summary} currency={currency} showProfit={hasCost} testId="device-summary" />
      </CardContent>
    </Card>
  );
}

function ServerSummary({ date, currency, deviceId, status }) {
  const [scope, setScope] = useState("business");
  const [data, setData] = useState(null);

  useEffect(() => {
    let cancelled = false;
    const device = scope === "device" ? `&device=${encodeURIComponent(deviceId)}` : "";
    api.get(`/api/v1/reports/daily-summary?date=${date}${device}`).then(
      (found) => !cancelled && setData({ summary: found }),
      (error) => !cancelled && setData({ error: errorMessage(error) }),
    );
    return () => {
      cancelled = true;
    };
  }, [date, scope, deviceId, status?.lastSuccessAt]);

  return (
    <Card>
      <CardHeader>
        <CardTitle>{scope === "business" ? "Whole business (on the server)" : "This device (on the server)"}</CardTitle>
        <CardDescription>
          Everything that has reached the server, in the branches you can see. Records still on a
          device are not included until it syncs.
        </CardDescription>
        <div className="mt-2 flex gap-1.5" role="group" aria-label="What to show">
          {[["business", "Whole business"], ["device", "This device only"]].map(([value, label]) => (
            <Button key={value} type="button" size="sm" className="rounded-full px-3.5" variant={scope === value ? "default" : "outline"}
              aria-pressed={scope === value} onClick={() => setScope(value)}>
              {label}
            </Button>
          ))}
        </div>
      </CardHeader>
      <CardContent>
        {data === null ? (
          <SkeletonStats count={4} />
        ) : data.error ? (
          <FormError>{data.error}</FormError>
        ) : (
          <Figures summary={data.summary} currency={currency} showProfit testId="server-summary" />
        )}
      </CardContent>
    </Card>
  );
}

/** Each payment method keeps its chart colour everywhere (colour follows the method). */
const METHOD_COLOURS = {
  cash: "var(--chart-1)",
  momo: "var(--chart-2)",
  card: "var(--chart-3)",
  bank_transfer: "var(--chart-4)",
};

function Row({ label, value, currency, strong = false, muted = false, minus = false, testId }) {
  return (
    <p className={`flex justify-between gap-2 py-0.5 ${strong ? "font-medium" : ""} ${muted ? "text-muted-foreground" : ""}`}
      data-testid={testId}>
      <span>{label}</span>
      <span className="tabular-nums">{minus ? "−" : ""}{formatMoney(value, currency)}</span>
    </p>
  );
}

function Block({ title, children }) {
  return (
    <div className="grid content-start gap-1">
      <h3 className="mb-1 text-sm font-semibold">{title}</h3>
      {children}
    </div>
  );
}

function Figures({ summary, currency, showProfit, testId }) {
  const { sales, takings, debts_collected: debts, expenses, money_in: moneyIn, gross_profit: profit } = summary;
  const recordedUsed = PAYMENT_METHODS.some(
    (m) => isRecordedMethod(m) && (Number(moneyIn.by_method[m] ?? 0) > 0 || Number(expenses.by_method[m] ?? 0) > 0),
  );
  const mark = (m) => `${PAYMENT_LABELS[m]}${isRecordedMethod(m) ? "*" : ""}`;
  const salesFigure = summary.refunds?.count > 0 ? summary.net_sales : sales.total;
  return (
    <div className="grid gap-5 text-sm" data-testid={testId}>
      <StatGrid>
        <StatTile
          inset
          label={summary.refunds?.count > 0 ? "Net sales" : "Sales"}
          value={formatMoney(salesFigure, currency)}
          sub={`${sales.count} ${sales.count === 1 ? "sale" : "sales"}`}
        />
        <StatTile inset label="Money in" value={formatMoney(moneyIn.total, currency)} sub="Sales paid and debts collected" />
        <StatTile
          inset
          label="Money out"
          value={formatMoney(expenses.total, currency)}
          sub={`${expenses.count} ${expenses.count === 1 ? "expense" : "expenses"}`}
        />
        <StatTile
          inset
          tone="highlight"
          label="Cash expected in the drawer"
          value={formatMoney(summary.cash_expected, currency)}
          sub="Opening cash not included"
          testId={`${testId}-cash-expected`}
        />
      </StatGrid>

      <ShareBar
        label="How money came in"
        segments={PAYMENT_METHODS.map((m) => ({
          key: m,
          label: mark(m),
          value: moneyIn.by_method[m] ?? 0,
          display: formatMoney(moneyIn.by_method[m] ?? 0, currency),
          color: METHOD_COLOURS[m],
        }))}
      />

      <div className="grid gap-5 border-t pt-4 sm:grid-cols-3">
        <Block title="Sales">
          <Row label={`${sales.count} ${sales.count === 1 ? "sale" : "sales"}`} value={sales.total}
            currency={currency} strong testId={`${testId}-sales`} />
          {PAYMENT_METHODS.map((m) => Number(takings[m]) > 0 && (
            <Row key={m} label={mark(m)} value={takings[m]} currency={currency} muted />
          ))}
          {Number(takings.credit) > 0 && (
            <Row label="On credit (owed)" value={takings.credit} currency={currency} muted />
          )}
          {Number(summary.discounts ?? 0) > 0 && (
            <Row label="Discounts given" value={summary.discounts} currency={currency} muted
              testId={`${testId}-discounts`} />
          )}
          {summary.refunds?.count > 0 && (
            <>
              <Row label={`Refunds (${summary.refunds.count})`} value={summary.refunds.total} minus
                currency={currency} testId={`${testId}-refunds`} />
              <Row label="Net sales" value={summary.net_sales} currency={currency} strong
                testId={`${testId}-net-sales`} />
            </>
          )}
        </Block>
        <Block title="Credit">
          <Row label="Credit given" value={summary.credit_given} currency={currency} />
          <Row label={`Debts collected (${debts.count})`} value={debts.total} currency={currency} />
        </Block>
        <Block title="Money out">
          <Row label={`Expenses (${expenses.count})`} value={expenses.total} currency={currency} strong />
          {PAYMENT_METHODS.map((m) => expenses.by_method[m] && Number(expenses.by_method[m]) > 0 && (
            <Row key={m} label={mark(m)} value={expenses.by_method[m]} currency={currency} muted />
          ))}
        </Block>
      </div>

      {showProfit && profit && (
        <div className="grid gap-1 rounded-xl bg-muted/60 px-4 py-3">
          <Row label="Estimated gross profit" value={profit.amount} currency={currency} strong
            testId={`${testId}-profit`} />
          <p className="text-xs text-muted-foreground">
            An estimate: sales minus today&apos;s cost prices, not the cost when the stock was bought.
            {profit.estimate_partial && (
              <> {profit.lines_without_cost} {profit.lines_without_cost === 1 ? "item has" : "items have"} no
                cost price, so only {formatMoney(profit.revenue_counted, currency)} of sales is counted.</>
            )}
          </p>
        </div>
      )}
      {recordedUsed && (
        <p className="text-xs text-muted-foreground">* Recorded, not verified with the provider.</p>
      )}
    </div>
  );
}
