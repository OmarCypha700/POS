import { Labels } from "@/features/labels/labels";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Labels · Alfa Calix POS" };

export default function LabelsPage() {
  return (
    <SignedInShell wide>
      <Labels />
    </SignedInShell>
  );
}
