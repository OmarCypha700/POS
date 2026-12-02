"use client";

import Link from "next/link";

import { Button } from "@/components/ui/button";

import { useSync } from "./sync-provider";

const DAY_MS = 24 * 60 * 60_000;

function ago(iso, reference) {
  if (!iso) return null;
  const minutes = Math.max(0, Math.round((reference - new Date(iso).getTime()) / 60_000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.round(hours / 24)} days ago`;
}

function clock(iso) {
  return iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : null;
}

const BLOCKED = {
  client_upgrade_required: "Update the app to send sales and payments. They are kept on this device.",
  tenant_write_frozen: "The server is moving your data. Sales are kept and will be sent shortly.",
  signed_out: "Sign in again to send sales and payments. They are kept on this device.",
};

/** One line saying whether this device's sales have reached the server (doc 06 §4). */
export function SyncIndicator() {
  const { status, online, syncNow } = useSync();
  if (!status) return null;

  let message;
  if (status.blocked && BLOCKED[status.blocked]) message = BLOCKED[status.blocked];
  else if (status.syncing) message = "Sending…";
  else if (status.waiting > 0) {
    message = `${status.waiting} waiting to send`;
    if (status.oldestWaitingAt) message += ` (oldest ${ago(status.oldestWaitingAt, status.checkedAt)})`;
  } else message = "Everything sent";

  // The browser can be online while the server is unreachable (server down, bad Wi-Fi).
  const unreachable = online && status.lastError === "network_error";
  const connection = !online ? "Offline" : unreachable ? "Can't reach the server" : "Online";

  const stale =
    status.waiting > 0 &&
    status.oldestWaitingAt &&
    status.checkedAt - new Date(status.oldestWaitingAt).getTime() > DAY_MS;

  return (
    <div
      role="status"
      aria-live="polite"
      className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md border px-3 py-2 text-sm"
      data-testid="sync-indicator"
    >
      <span className="flex items-center gap-1.5 font-medium">
        <span
          aria-hidden="true"
          className={`size-2 rounded-full ${connection === "Online" ? "bg-emerald-500" : "bg-amber-500"}`}
        />
        {connection}
      </span>
      <span>{message}</span>
      {status.needsAttention > 0 && (
        <Link href="/attention/" className="font-medium text-destructive underline underline-offset-4">
          {status.needsAttention} need{status.needsAttention === 1 ? "s" : ""} attention
        </Link>
      )}
      {status.catalogueSyncedAt && (
        <span className="text-muted-foreground">Products updated {clock(status.catalogueSyncedAt)}</span>
      )}
      <Button
        size="sm"
        variant="outline"
        className="ml-auto"
        onClick={syncNow}
        disabled={!online || status.syncing}
      >
        Sync now
      </Button>
      {stale && (
        <p className="basis-full text-amber-700 dark:text-amber-400">
          Some sales or payments have not reached the server for over a day. Connect to the internet soon: if
          this device is lost or reset, anything unsent is lost with it.
        </p>
      )}
    </div>
  );
}
