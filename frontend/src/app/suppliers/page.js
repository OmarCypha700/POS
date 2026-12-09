import { SignedInShell } from "@/features/shell/signed-in-shell";
import { Suppliers } from "@/features/suppliers/suppliers";

export const metadata = { title: "Suppliers · Alfa Calix POS" };

export default function SuppliersPage() {
  return (
    <SignedInShell>
      <Suppliers />
    </SignedInShell>
  );
}
