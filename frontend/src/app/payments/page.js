import { Payments } from "@/features/payments/payments";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Payments · Alfa Calix POS" };

export default function PaymentsPage() {
  return (
    <SignedInShell wide>
      <Payments />
    </SignedInShell>
  );
}
