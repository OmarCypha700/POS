import { SignedInShell } from "@/features/shell/signed-in-shell";
import { Staff } from "@/features/staff/staff";

export const metadata = { title: "Staff · Alfa Calix POS" };

export default function StaffPage() {
  return (
    <SignedInShell>
      <Staff />
    </SignedInShell>
  );
}
