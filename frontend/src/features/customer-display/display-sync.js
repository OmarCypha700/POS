/**
 * Keeping this device's copy of the shop's customer-screen profile (name, logo, promotions)
 * current (doc 29, step 29.4). The server sends only a short `display_version` with /me; the
 * pictures are fetched when that changes, and saved where the customer screen window reads
 * them. Offline, or on any failure, the copy already here keeps being used.
 */
import { displayApi } from "@/services/api/display";

import { cleanProfile, saveProfile } from "./display-profile";

export const VERSION_KEY = "pos.customer-display.version.v1";
/** Fired in this window after the profile is saved (the `storage` event only reaches other windows). */
export const PROFILE_EVENT = "acpos-display-profile";

function read(storage, key) {
  try {
    return storage?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

/**
 * Fetch and save the profile when `version` is not the one saved here (or `force` is set).
 * Resolves to true when something was saved. Never throws.
 */
export async function syncDisplayProfile(
  version,
  { force = false, storage = globalThis.localStorage, fetchProfile = displayApi.profile } = {},
) {
  if (!force && (!version || read(storage, VERSION_KEY) === version)) return false;
  try {
    const fresh = await fetchProfile();
    saveProfile(cleanProfile(fresh), storage);
    storage?.setItem(VERSION_KEY, fresh.version ?? version ?? "");
    globalThis.window?.dispatchEvent?.(new Event(PROFILE_EVENT));
    return true;
  } catch {
    return false; // offline or a server error: keep what this device has
  }
}
