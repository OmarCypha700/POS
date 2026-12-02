import { Products } from "@/features/products/products";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Products · Alfa Calix POS" };

export default function ProductsPage() {
  return (
    <SignedInShell>
      <Products />
    </SignedInShell>
  );
}
