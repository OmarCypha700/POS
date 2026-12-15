"use client";

import { Input } from "@/components/ui/input";
import { cleanAmount } from "@/lib/clean-amount";

/**
 * An amount of money: a text box (not type="number", which accepts "e" and signs and hides
 * what was typed) that keeps only digits and one decimal point, however it is filled
 * (typing, pasting, autofill). Phones show the decimal keypad.
 * `onValueChange` gets the cleaned text.
 */
export function MoneyInput({ value, onValueChange, decimals = 2, ...props }) {
  return (
    <Input
      type="text"
      inputMode="decimal"
      pattern="[0-9]*[.]?[0-9]*"
      autoComplete="off"
      enterKeyHint="done"
      value={value}
      onChange={(e) => onValueChange(cleanAmount(e.target.value, decimals))}
      {...props}
    />
  );
}
