import { Settings } from "@/features/setup/settings";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Settings · Alfa Calix POS" };

export default function SettingsPage() {
  return (
    <SignedInShell>
      <Settings />
    </SignedInShell>
  );
}
