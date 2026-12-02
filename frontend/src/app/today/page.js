import { Today } from "@/features/reports/today";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Today · Alfa Calix POS" };

export default function TodayPage() {
  return (
    <SignedInShell>
      <Today />
    </SignedInShell>
  );
}
