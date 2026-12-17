import { TableScreenSkeleton } from "@/components/skeleton-screens";
import { Suspense } from "react";

import { AuditLog } from "@/features/audit/audit-log";
import { SignedInShell } from "@/features/shell/signed-in-shell";

export const metadata = { title: "Audit log · Alfa Calix POS" };

export default function AuditPage() {
  return (
    <SignedInShell>
      {/* The filters come from the address bar, known only in the browser. */}
      <Suspense fallback={<TableScreenSkeleton filters selects={1} columns={5} />}>
        <AuditLog />
      </Suspense>
    </SignedInShell>
  );
}
