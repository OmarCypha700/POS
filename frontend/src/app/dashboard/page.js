import { SignedInShell } from "@/features/shell/signed-in-shell";
import { BusinessSetup } from "@/features/setup/business-setup";

export const metadata = { title: "Business · Alfa Calix POS" };

export default function DashboardPage() {
  return (
    <SignedInShell>
      <BusinessSetup />
    </SignedInShell>
  );
}
