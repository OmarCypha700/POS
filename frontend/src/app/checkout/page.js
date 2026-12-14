import { Checkout } from "@/features/checkout/checkout";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Checkout · Alfa Calix POS" };

export default function CheckoutPage() {
  return (
    <SignedInShell wide fill>
      <Checkout />
    </SignedInShell>
  );
}
