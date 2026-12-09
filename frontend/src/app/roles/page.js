import { Roles } from "@/features/roles/roles";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Roles · Alfa Calix POS" };

export default function RolesPage() {
  return (
    <SignedInShell>
      <Roles />
    </SignedInShell>
  );
}
