import { Customers } from "@/features/customers/customers";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Customers · Alfa Calix POS" };

export default function CustomersPage() {
  return (
    <SignedInShell>
      <Customers />
    </SignedInShell>
  );
}
