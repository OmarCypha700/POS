"use client";

import { Monitor } from "lucide-react";
import { useEffect, useState, useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";
import { useSync } from "@/features/sync/sync-provider";

import { cleanStatus, desktopDisplay, shouldAutoOpen } from "./desktop-display";
import { DISPLAY_PATH, moduleOn, readSwitch, SWITCH_EVENT, WINDOW_NAME, writeSwitch } from "./till-switch";

function subscribe(callback) {
  window.addEventListener("storage", callback);
  window.addEventListener(SWITCH_EVENT, callback);
  return () => {
    window.removeEventListener("storage", callback);
    window.removeEventListener(SWITCH_EVENT, callback);
  };
}

/** This device's switch, live (changes in Settings reach the till without a reload). */
export function useTillSwitch() {
  return useSyncExternalStore(subscribe, () => readSwitch(), () => false);
}

/** Whether this till shows the customer screen button and feeds the screen. */
export function useDisplayEnabled() {
  const { till } = useSync();
  const on = useTillSwitch();
  return on && moduleOn(till.context);
}

/** The customer screen button. In a browser it opens a window to drag to the second monitor;
 * in the desktop app the app places the window itself. Failure never affects a sale. */
export function CustomerScreenButton() {
  const enabled = useDisplayEnabled();
  if (!enabled) return null;
  const desktop = desktopDisplay();
  return desktop ? <DesktopButton desktop={desktop} /> : <BrowserButton />;
}

function BrowserButton() {
  function open() {
    try {
      window.open(DISPLAY_PATH, WINDOW_NAME, "popup,width=1024,height=640");
    } catch {
      /* the cashier can open /customer-display/ by hand */
    }
  }
  return (
    <div className="flex justify-end">
      <Button type="button" size="sm" variant="outline" onClick={open} data-testid="open-customer-screen">
        <Monitor aria-hidden className="size-4" />
        Customer screen
      </Button>
    </div>
  );
}

const STATUS_MS = 4000;
let triedThisRun = false; // opened by itself once since the app started

function DesktopButton({ desktop }) {
  const [status, setStatus] = useState({ available: false, open: false });

  useEffect(() => {
    let cancelled = false;
    async function check() {
      try {
        const next = cleanStatus(await desktop.status());
        if (cancelled) return;
        setStatus(next);
        if (shouldAutoOpen({ status: next, tried: triedThisRun })) {
          triedThisRun = true;
          setStatus(cleanStatus(await desktop.open()));
        }
      } catch {
        /* the app did not answer: the till carries on */
      }
    }
    check();
    const timer = setInterval(check, STATUS_MS); // notices a monitor being plugged in
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [desktop]);

  async function toggle() {
    try {
      setStatus(cleanStatus(await (status.open ? desktop.close() : desktop.open())));
    } catch {
      /* nothing to tell the cashier: the sale is unaffected */
    }
  }

  return (
    <div className="flex items-center justify-end gap-2" data-testid="customer-screen-desktop">
      {!status.available && !status.open && (
        <p className="text-xs text-muted-foreground">Connect a second monitor to use the customer screen.</p>
      )}
      <Button
        type="button"
        size="sm"
        variant="outline"
        disabled={!status.available && !status.open}
        aria-pressed={status.open}
        onClick={toggle}
        data-testid="open-customer-screen"
      >
        <Monitor aria-hidden className="size-4" />
        {status.open ? "Close customer screen" : "Customer screen"}
      </Button>
    </div>
  );
}

export { writeSwitch };
