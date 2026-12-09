import { ApprovalRules } from "@/features/approvals/approval-rules";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Approval rules · Alfa Calix POS" };

export default function ApprovalRulesPage() {
  return (
    <SignedInShell>
      <ApprovalRules />
    </SignedInShell>
  );
}
