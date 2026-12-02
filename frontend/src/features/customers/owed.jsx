import Big from "big.js";

import { formatMoney } from "@/domain/money";

/** "Owes GHS 45.00", "In credit GHS 10.00" or "Owes nothing". */
export function owedText(owed, currency) {
  const value = new Big(owed ?? "0");
  if (value.gt(0)) return `Owes ${formatMoney(value.toFixed(), currency)}`;
  if (value.lt(0)) return `In credit ${formatMoney(value.abs().toFixed(), currency)}`;
  return "Owes nothing";
}

export function OwedAmount({ owed, currency, compact = false }) {
  const owes = new Big(owed ?? "0").gt(0);
  return (
    <span
      className={`${compact ? "text-xs" : "text-sm"} ${owes ? "font-medium text-amber-700 dark:text-amber-400" : "text-muted-foreground"}`}
    >
      {owedText(owed, currency)}
    </span>
  );
}
