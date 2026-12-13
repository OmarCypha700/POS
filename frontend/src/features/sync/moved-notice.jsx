"use client";

import { movedNotice } from "./moved-logic";
import { MovedTo } from "./moved-to";
import { useSync } from "./sync-provider";

/** Step 9.4: shown on every signed-in page once the business has moved. */
export function MovedNotice() {
  const { status } = useSync();
  if (!status?.movedTo) return null;
  const desktop = window.acposDesktop;
  const notice = movedNotice({
    movedTo: status.movedTo,
    here: desktop?.serverOrigin ?? window.location.origin,
    desktop: Boolean(desktop),
    waiting: status.waiting,
    needsAttention: status.needsAttention,
  });
  if (!notice) return null;
  return (
    <div role="alert" className="no-print rounded-xl border border-highlight/50 bg-highlight/12 px-4 py-3 text-sm">
      <MovedTo notice={notice} />
    </div>
  );
}
