import Big from "big.js";

/**
 * Money helpers (ADR-031). Amounts are decimal STRINGS everywhere in the app and exact
 * `Big` values in calculations. Never use JavaScript numbers for money.
 */

// Must match backend/apps/platform_core/money.py MINOR_UNITS.
export const MINOR_UNITS = { GHS: 2, USD: 2, EUR: 2, GBP: 2, NGN: 2, XOF: 0 };

export function minorUnits(currency) {
  return MINOR_UNITS[currency] ?? 2;
}

/** Round half-up to the currency's minor units; returns a Big. */
export function roundMoney(value, currency) {
  return new Big(value).round(minorUnits(currency), Big.roundHalfUp);
}

/** Decimal string at currency precision, e.g. "35.00". */
export function formatAmount(value, currency) {
  return roundMoney(value, currency).toFixed(minorUnits(currency));
}

/** Display string, e.g. "GHS 35.00". */
export function formatMoney(value, currency) {
  return `${currency} ${formatAmount(value, currency)}`;
}

const DECIMAL = /^\d+(\.\d+)?$/;

/** Parse user input like "50", "50.5" into a decimal string; null if invalid. */
export function parseAmount(input, currency) {
  const text = String(input ?? "").trim().replace(/,/g, "");
  if (!DECIMAL.test(text)) return null;
  const big = new Big(text);
  if (!big.eq(big.round(minorUnits(currency), Big.roundDown))) return null; // too many places
  return big.toFixed(minorUnits(currency));
}
