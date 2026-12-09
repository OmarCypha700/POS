import { Fees } from "@/features/fees/fees";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Payment fees · Alfa Calix POS" };

export default function FeesPage() {
  return (
    <SignedInShell wide>
      <Fees />
    </SignedInShell>
  );
}
