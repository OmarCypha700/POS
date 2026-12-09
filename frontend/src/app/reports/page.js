import { Reports } from "@/features/reports/reports";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Reports · Alfa Calix POS" };

export default function ReportsPage() {
  return (
    <SignedInShell wide>
      <Reports />
    </SignedInShell>
  );
}
