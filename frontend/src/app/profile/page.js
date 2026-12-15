import { Profile } from "@/features/profile/profile";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Your profile · Alfa Calix POS" };

export default function ProfilePage() {
  return (
    <SignedInShell>
      <Profile />
    </SignedInShell>
  );
}
