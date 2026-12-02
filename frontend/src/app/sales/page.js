import { SalesHistory } from "@/features/sales/sales-history";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Sales · Alfa Calix POS" };

export default function SalesPage() {
  return (
    <SignedInShell>
      <SalesHistory />
    </SignedInShell>
  );
}
