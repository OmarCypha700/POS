"use client";

import { useState } from "react";

import { Button, buttonVariants } from "@/components/ui/button";

/**
 * The way to the new address (step 9.4). Nothing goes there by itself: a browser shows a
 * link; the desktop app asks once more, in its own window, before switching server.
 */
export function MovedTo({ notice }) {
  const [confirmed, setConfirmed] = useState(false);
  const [problem, setProblem] = useState("");
  const desktop = typeof window !== "undefined" ? window.acposDesktop : null;
  const allowed = notice.ready && (!notice.leftBehind || confirmed);

  async function switchServer() {
    setProblem("");
    const result = await desktop.switchServer(notice.address).catch(() => null);
    if (!result?.ok && result?.problem) setProblem(result.problem);
  }

  return (
    <div className="grid justify-items-start gap-2">
      <p className="font-medium">This business has moved to {notice.host}.</p>
      <p>Sign in there. Passwords don&apos;t move: the owner gets a new one and sets the staff&apos;s.</p>
      {!notice.ready && (
        <p>
          {notice.waiting} waiting to send. Press Sync now first: a browser can&apos;t take them to the new
          address.
        </p>
      )}
      {notice.leftBehind > 0 && (
        <label className="flex items-start gap-2">
          <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-1" />
          <span>
            I have dealt with the {notice.leftBehind} under Needs attention. They stay at this address.
          </span>
        </label>
      )}
      {desktop?.switchServer ? (
        <Button type="button" size="sm" onClick={switchServer}>
          Switch server
        </Button>
      ) : allowed ? (
        <a href={notice.address} className={buttonVariants({ size: "sm" })}>
          Open {notice.host}
        </a>
      ) : (
        <Button type="button" size="sm" disabled>
          Open {notice.host}
        </Button>
      )}
      {problem && <p className="text-destructive">{problem}</p>}
    </div>
  );
}
