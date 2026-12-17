"use client";

import { AppSkeleton } from "@/components/skeleton-screens";
import { useEffect, useState } from "react";

// Loaded with the app, so the browser's early "can be installed" offer is not missed.
import "@/lib/install";

import { sessionStore } from "@/services/api/session-store";

/**
 * Loads device-local state (installation id, session) from IndexedDB once, before any page
 * renders. Pages can then read the session synchronously.
 */
export function AppBootstrap({ children }) {
  const [state, setState] = useState(sessionStore.loaded ? "ready" : "loading");

  useEffect(() => {
    if (sessionStore.loaded) return;
    sessionStore.load().then(
      () => setState("ready"),
      () => setState("failed"),
    );
  }, []);

  if (state === "ready") return children;
  if (state === "failed") {
    return (
      <p role="alert" className="p-6 text-sm text-destructive">
        This browser blocked local storage, which the app needs to work offline. Turn off private
        browsing or allow site data, then reload.
      </p>
    );
  }
  return <AppSkeleton />;
}
