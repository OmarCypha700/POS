"use client";

import { Cloud, CloudOff, RefreshCw } from "lucide-react";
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
  business_moved: "This business has moved. Sales are kept on this device.",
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
  } else if (status.held > 0) {
    message = `${status.held} held by the server while your data moves`;
  } else message = "Everything sent";

  // The browser can be online while the server is unreachable (server down, bad Wi-Fi).
  const unreachable = online && status.lastError === "network_error";
  const connection = !online ? "Offline" : unreachable ? "Can't reach the server" : "Online";
  // The same, short enough for a phone's header.
  const shortConnection = !online ? "Offline" : unreachable ? "No server" : "Online";

  const stale =
    status.waiting > 0 &&
    status.oldestWaitingAt &&
    status.checkedAt - new Date(status.oldestWaitingAt).getTime() > DAY_MS;

  const good = connection === "Online";
  const allSent = !status.blocked && !status.syncing && !(status.waiting > 0);
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1 text-sm sm:gap-x-3"
      data-testid="sync-indicator"
      title={`${connection}. ${message}`}
    >
      {/* The words wrap among themselves, so Sync now stays at the end of the first line. */}
      <div className="flex min-w-0 flex-1 flex-nowrap items-center gap-x-2 gap-y-1 sm:flex-wrap sm:gap-x-3">
        <span
          className={`inline-flex h-7 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-xs font-medium whitespace-nowrap ${
            good ? "bg-success/12 text-success" : "bg-highlight/20 text-highlight-foreground dark:text-highlight"
          }`}
        >
          {good ? <Cloud aria-hidden="true" className="size-3.5" /> : <CloudOff aria-hidden="true" className="size-3.5" />}
          <span className="max-sm:sr-only">{connection}</span>
          <span aria-hidden="true" className="sm:hidden">{shortConnection}</span>
        </span>
        {/* On a phone "Everything sent" is left out (the pill says online; Sync now is beside it),
            and anything else is one line that is cut with an ellipsis, not wrapped. */}
        <span className={`min-w-0 max-sm:truncate ${allSent ? "text-muted-foreground max-sm:sr-only" : "font-medium"}`}>
          {message}
        </span>
        {status.needsAttention > 0 && (
          <Link
            href="/attention/"
            className="inline-flex h-7 shrink-0 items-center gap-1 rounded-full bg-destructive/10 px-2.5 text-xs font-medium whitespace-nowrap text-destructive hover:bg-destructive/15"
          >
            {status.needsAttention} need{status.needsAttention === 1 ? "s" : ""} attention
          </Link>
        )}
        {status.catalogueSyncedAt && (
          <span className="hidden text-xs text-muted-foreground md:inline">
            Products updated {clock(status.catalogueSyncedAt)}
          </span>
        )}
      </div>
      <Button size="sm" variant="ghost" className="shrink-0" onClick={syncNow} disabled={!online || status.syncing}
        aria-label="Sync now">
        <RefreshCw aria-hidden="true" className={status.syncing ? "animate-spin" : ""} />
        <span className="hidden sm:inline">Sync now</span>
      </Button>
      {stale && (
        <p className="basis-full rounded-lg bg-highlight/15 px-3 py-2 text-highlight-foreground dark:text-highlight">
          Some sales or payments have not reached the server for over a day. Connect to the internet soon: if
          this device is lost or reset, anything unsent is lost with it.
        </p>
      )}
    </div>
  );
}
