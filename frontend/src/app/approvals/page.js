import { Approvals } from "@/features/approvals/approvals";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Approvals · Alfa Calix POS" };

export default function ApprovalsPage() {
  return (
    <SignedInShell>
      <Approvals />
    </SignedInShell>
  );
}
