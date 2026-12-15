"use client";

import { Maximize } from "lucide-react";
import { useEffect, useMemo, useState, useSyncExternalStore } from "react";

import { createDisplayReceiver, channelSupported } from "./display-channel";
import { cleanProfile, PROFILE_KEY } from "./display-profile";
import { IDLE_SNAPSHOT } from "./display-snapshot";
import { DisplayScreen } from "./display-screen";

/**
 * The customer's screen, in its own window (doc 29). It needs no sign-in: it only draws what
 * the till on this device sends and the shop details the till saved here, and it can change
 * nothing. Works offline.
 */
function subscribe(events, target) {
  return (callback) => {
    for (const name of events) target().addEventListener(name, callback);
    return () => {
      for (const name of events) target().removeEventListener(name, callback);
    };
  };
}
const subscribeProfile = subscribe(["storage"], () => window);
const subscribeFullscreen = subscribe(["fullscreenchange"], () => document);
const readProfile = () => {
  try {
    return window.localStorage.getItem(PROFILE_KEY);
  } catch {
    return null; // storage blocked: the idle screen has no logo or slides
  }
};

export function CustomerDisplay() {
  const [snapshot, setSnapshot] = useState(IDLE_SNAPSHOT);
  // The till saves the shop's name, logo and promotions in this browser's storage; changes
  // arrive as they happen. Read through the store hook so the first paint matches the server's.
  const stored = useSyncExternalStore(subscribeProfile, readProfile, () => null);
  const profile = useMemo(() => {
    try {
      return cleanProfile(JSON.parse(stored ?? "null"));
    } catch {
      return cleanProfile(null);
    }
  }, [stored]);
  const fullscreen = useSyncExternalStore(subscribeFullscreen, () => Boolean(document.fullscreenElement), () => false);
  const canFullscreen = useSyncExternalStore(() => () => {}, () => document.fullscreenEnabled, () => false);
  const supported = channelSupported();

  useEffect(() => {
    if (!supported) return undefined;
    const receiver = createDisplayReceiver({ onSnapshot: setSnapshot });
    return () => receiver.close();
  }, [supported]);

  if (!supported) {
    return (
      <p role="alert" className="p-6 text-lg">
        This browser can&apos;t connect the customer screen to the till. Use a current Chrome, Edge or Firefox.
      </p>
    );
  }

  return (
    <>
      <DisplayScreen snapshot={snapshot} profile={profile} />
      {/* Cashiers place the window on the second monitor and press this once; it goes away in full screen. */}
      {!fullscreen && canFullscreen && (
        <button
          type="button"
          onClick={() => document.documentElement.requestFullscreen?.()}
          className="fixed right-3 bottom-3 flex items-center gap-2 rounded-lg border bg-card/90 px-3 py-2 text-sm opacity-40 shadow-xs hover:opacity-100 focus-visible:opacity-100 focus-visible:ring-3 focus-visible:ring-ring/40 focus-visible:outline-none"
        >
          <Maximize className="size-4" aria-hidden="true" />
          Full screen
        </button>
      )}
    </>
  );
}
