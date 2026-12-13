"use client";

import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";

import { POLL_MS, updateNotice } from "./update-status";

/**
 * The desktop till's "Update ready" notice (step 8.8). The app downloads updates in the
 * background; the new version starts with the next restart, which the person chooses (the
 * desktop app asks once more before restarting). Nothing shows in the browser or the PWA.
 */
export function DesktopUpdateNotice() {
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const updates = globalThis.acposDesktop?.updates;
    if (!updates) return undefined;
    let stopped = false;
    const look = () =>
      updates
        .status()
        .then((status) => {
          if (!stopped) setNotice(updateNotice(status));
        })
        .catch(() => {});
    look();
    const timer = setInterval(look, POLL_MS);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, []);

  if (!notice) return null;

  async function restart() {
    setBusy(true);
    try {
      await globalThis.acposDesktop.updates.restart();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      role="status"
      className="no-print fixed inset-x-3 bottom-3 z-50 mx-auto flex max-w-xl animate-in flex-wrap items-center justify-center gap-3 rounded-2xl border bg-popover px-4 py-3 text-sm shadow-lift duration-300 slide-in-from-bottom-4 fade-in-0 sm:justify-between"
    >
      <span>{notice.text}</span>
      <Button size="sm" onClick={restart} disabled={busy}>
        {notice.action}
      </Button>
    </div>
  );
}
