import { PaymentAccount } from "@/features/payment-account/payment-account";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Payment account · Alfa Calix POS" };

export default function PaymentAccountPage() {
  return (
    <SignedInShell wide>
      <PaymentAccount />
    </SignedInShell>
  );
}
