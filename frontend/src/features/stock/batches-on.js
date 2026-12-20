"use client";

import { useSync } from "@/features/sync/sync-provider";

/** Whether this business uses batches and expiry. False unless the server says so. */
export function useBatchesOn() {
  const { till } = useSync();
  return till.context?.batches_on === true;
}
