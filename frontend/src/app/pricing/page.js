import { Pricing } from "@/features/pricing/pricing";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Pricing assistant · Alfa Calix POS" };

export default function PricingPage() {
  return (
    <SignedInShell wide>
      <Pricing />
    </SignedInShell>
  );
}
