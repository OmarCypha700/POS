import { Expenses } from "@/features/expenses/expenses";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Expenses · Alfa Calix POS" };

export default function ExpensesPage() {
  return (
    <SignedInShell>
      <Expenses />
    </SignedInShell>
  );
}
