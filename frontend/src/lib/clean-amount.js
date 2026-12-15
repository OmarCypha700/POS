/**
 * Keeps only what can be part of a money amount as it is typed or pasted: digits and one
 * decimal point, with at most `decimals` digits after it. Letters, symbols, a minus sign and
 * a second point are dropped, so a cash field can never hold text.
 */
export function cleanAmount(raw, decimals = 2) {
  const text = String(raw ?? "").replace(",", ".").replace(/[^\d.]/g, "");
  const dot = text.indexOf(".");
  if (dot === -1) return text;
  const whole = text.slice(0, dot);
  const fraction = text.slice(dot + 1).replace(/\./g, "").slice(0, decimals);
  return decimals === 0 ? whole : `${whole}.${fraction}`;
}
