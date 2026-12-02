import { SignedInShell } from "@/features/shell/signed-in-shell";
import { NeedsAttention } from "@/features/sync/needs-attention";

export const metadata = { title: "Needs attention · Alfa Calix POS" };

export default function AttentionPage() {
  return (
    <SignedInShell>
      <NeedsAttention />
    </SignedInShell>
  );
}
