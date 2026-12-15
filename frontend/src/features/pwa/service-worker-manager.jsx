"use client";

import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";

/**
 * Registers the service worker (ADR-048) and offers updates without disrupting a sale.
 *
 * Only in production builds (the dev server's files change constantly) and only where the
 * browser allows service workers: HTTPS or localhost (doc 11 §9).
 */
export function ServiceWorkerManager() {
  const [waiting, setWaiting] = useState(null);
  // The customer's screen faces the customer: no notices about the app on it.
  const onCustomerScreen = usePathname()?.startsWith("/customer-display");

  useEffect(() => {
    if (process.env.NODE_ENV !== "production") return undefined;
    // The desktop app carries its own copy of the app and is updated by its installer.
    if (globalThis.acposDesktop) return undefined;
    if (!("serviceWorker" in navigator) || !window.isSecureContext) return undefined;
    let cancelled = false;

    const watch = (registration) => {
      if (registration.waiting && navigator.serviceWorker.controller) setWaiting(registration.waiting);
      registration.addEventListener("updatefound", () => {
        const incoming = registration.installing;
        incoming?.addEventListener("statechange", () => {
          // "installed" with an existing controller = an update, not the first install.
          if (incoming.state === "installed" && navigator.serviceWorker.controller && !cancelled) {
            setWaiting(incoming);
          }
        });
      });
    };

    navigator.serviceWorker
      .register("/sw.js", { scope: "/", updateViaCache: "none" })
      .then(watch)
      .catch(() => {
        // Offline support is unavailable in this browser; the app still works online.
      });

    // Ask the browser to keep this site's data (sales not yet sent) under storage pressure.
    navigator.storage?.persist?.().catch(() => {});

    return () => {
      cancelled = true;
    };
  }, []);

  if (!waiting) return null;

  function update() {
    navigator.serviceWorker.addEventListener("controllerchange", () => window.location.reload(), {
      once: true,
    });
    waiting.postMessage("SKIP_WAITING");
  }

  if (onCustomerScreen) return null;

  return (
    <div
      role="status"
      className="no-print fixed inset-x-3 bottom-3 z-50 mx-auto flex max-w-xl animate-in flex-wrap items-center justify-center gap-3 rounded-2xl border bg-popover px-4 py-3 text-sm shadow-lift duration-300 slide-in-from-bottom-4 fade-in-0 sm:justify-between"
    >
      <span>A new version of the app is ready. Finish the current sale, then reload.</span>
      <Button size="sm" onClick={update}>
        Reload to update
      </Button>
    </div>
  );
}
