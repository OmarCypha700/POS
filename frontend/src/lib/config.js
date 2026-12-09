/**
 * Base URL of the Django API.
 * - NEXT_PUBLIC_API_BASE_URL, if set at build time, always wins (e.g. Capacitor/Electron
 *   builds that talk to a remote server).
 * - Otherwise `next dev` talks to the local Django dev server, and production builds use
 *   the same origin they are served from (demo hosting serves app and API together).
 */
const configured = process.env.NEXT_PUBLIC_API_BASE_URL;
const fallback = process.env.NODE_ENV === "development" ? "http://localhost:8000" : "";
export const API_BASE_URL = (configured ?? fallback).replace(/\/$/, "");

/** Platform reported when registering this installation as a device. */
export function detectPlatform() {
  if (typeof window === "undefined") return "web";
  if (window.Capacitor?.isNativePlatform?.()) return "capacitor";
  if (window.acposDesktop || navigator.userAgent.includes("Electron")) return "electron";
  if (window.matchMedia?.("(display-mode: standalone)").matches) return "pwa";
  return "web";
}

export const APP_VERSION = process.env.NEXT_PUBLIC_APP_VERSION || "0.1.0";
