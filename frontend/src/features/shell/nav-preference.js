"use client";

import { useSyncExternalStore } from "react";

import { parseNavPrefs } from "./nav-logic";

/** The sidebar choice of this device, in localStorage (like the light / dark choice). */
const NAV_KEY = "pos-nav";
const CHANGE_EVENT = "pos-nav-change";

let memory = null; // used when storage is blocked: the choice lasts until a reload

function read() {
  try {
    return localStorage.getItem(NAV_KEY) ?? memory;
  } catch {
    return memory;
  }
}

function write(prefs) {
  memory = JSON.stringify(prefs);
  try {
    localStorage.setItem(NAV_KEY, memory);
  } catch {
    // Storage blocked: kept in memory only.
  }
  window.dispatchEvent(new Event(CHANGE_EVENT));
}

function subscribe(onChange) {
  window.addEventListener(CHANGE_EVENT, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(CHANGE_EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

/** [choice, update]: update takes a function from the old choice to the new one. */
export function useNavPrefs() {
  const raw = useSyncExternalStore(subscribe, read, () => null);
  const update = (change) => {
    const current = parseNavPrefs(read());
    const next = change(current);
    if (next !== current) write(next);
  };
  return [parseNavPrefs(raw), update];
}
