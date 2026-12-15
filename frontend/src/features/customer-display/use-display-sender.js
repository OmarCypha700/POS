"use client";

import { useEffect, useRef } from "react";

import { channelSupported, createTillSender } from "./display-channel";
import { IDLE_SNAPSHOT } from "./display-snapshot";

/**
 * Feed the customer screen from the till (doc 29 §4.1). While `enabled`, every change of
 * `snapshot` is published; switching off (or leaving the till) sends the idle screen once and
 * closes the channel. Everything here is best effort: a missing channel or a failed send must
 * never reach the sale, so errors are swallowed.
 */
export function useDisplaySender(enabled, snapshot) {
  const sender = useRef(null);
  const key = JSON.stringify(snapshot);

  useEffect(() => {
    if (!enabled || !channelSupported()) return undefined;
    try {
      sender.current = createTillSender();
      sender.current.publish(JSON.parse(key));
    } catch {
      sender.current = null;
    }
    return () => {
      try {
        sender.current?.publish({ ...IDLE_SNAPSHOT });
        sender.current?.close();
      } catch {
        /* nothing to tell the cashier */
      }
      sender.current = null;
    };
    // The channel lives as long as the switch; changes are sent by the effect below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled]);

  useEffect(() => {
    if (!enabled) return;
    try {
      sender.current?.publish(JSON.parse(key));
    } catch {
      /* best effort */
    }
  }, [enabled, key]);
}
