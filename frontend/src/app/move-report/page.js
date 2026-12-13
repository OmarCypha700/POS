import { MoveReport } from "@/features/move-report/move-report";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Move report · Alfa Calix POS" };

export default function MoveReportPage() {
  return (
    <SignedInShell>
      <MoveReport />
    </SignedInShell>
  );
}
