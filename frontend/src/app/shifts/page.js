import { SignedInShell } from "@/features/shell/signed-in-shell";
import { Shifts } from "@/features/shifts/shifts";

export const metadata = { title: "Shifts · Alfa Calix POS" };

export default function ShiftsPage() {
  return (
    <SignedInShell>
      <Shifts />
    </SignedInShell>
  );
}
