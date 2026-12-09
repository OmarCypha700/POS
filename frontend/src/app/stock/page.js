import { SignedInShell } from "@/features/shell/signed-in-shell";
import { Stock } from "@/features/stock/stock";

export const metadata = { title: "Stock · Alfa Calix POS" };

export default function StockPage() {
  return (
    <SignedInShell>
      <Stock />
    </SignedInShell>
  );
}
