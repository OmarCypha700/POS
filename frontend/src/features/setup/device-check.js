/**
 * What this browser can do for offline selling (step 3.8, spike S2 on phones). Shown in
 * Settings so device checks need no developer tools. Each check is read only; asking for
 * persistent storage is the one request made, and the app already makes it at start.
 */

function megabytes(bytes) {
  return bytes == null ? null : Math.round(bytes / (1024 * 1024));
}

/**
 * @param {{ win?: Window, nav?: Navigator }} [env]
 * @returns {Promise<Array<{ id: string, label: string, ok: boolean|null, detail: string }>>}
 */
export async function deviceChecks({ win = globalThis.window, nav = globalThis.navigator } = {}) {
  const secure = Boolean(win?.isSecureContext);
  const worker = Boolean(nav?.serviceWorker?.controller);
  let persisted = null;
  let estimate = null;
  try {
    persisted = nav?.storage?.persisted ? await nav.storage.persisted() : null;
    if (persisted === false && nav.storage.persist) persisted = await nav.storage.persist();
    estimate = nav?.storage?.estimate ? await nav.storage.estimate() : null;
  } catch {
    // Some browsers refuse storage calls in private mode; reported as unknown.
  }
  const installed = Boolean(
    win?.matchMedia?.("(display-mode: standalone)")?.matches || nav?.standalone === true,
  );
  const share = typeof nav?.share === "function";
  const used = megabytes(estimate?.usage);
  const quota = megabytes(estimate?.quota);
  return [
    {
      id: "secure",
      label: "Secure address (HTTPS or localhost)",
      ok: secure,
      detail: secure ? "Offline selling is possible." : "Offline selling needs HTTPS. This address works online only.",
    },
    {
      id: "offline",
      label: "App saved for offline use",
      ok: worker,
      detail: worker ? "Opens without internet." : "Not yet. Reload once while online; it needs a secure address.",
    },
    {
      id: "persisted",
      label: "Storage kept by the browser",
      ok: persisted,
      detail:
        persisted === true
          ? "The browser will not clear unsent sales to free space."
          : persisted === false
            ? "The browser may clear data when the phone is short of space. Install the app and sync daily."
            : "Unknown in this browser.",
    },
    {
      id: "space",
      label: "Storage space",
      ok: quota == null ? null : quota >= 50,
      detail: quota == null ? "Unknown in this browser." : `${used} MB used of about ${quota} MB.`,
    },
    {
      id: "installed",
      label: "Installed as an app",
      ok: installed,
      detail: installed ? "Opened from the home screen." : "Use the browser menu: Install app / Add to Home screen.",
    },
    {
      id: "share",
      label: "Share receipts to WhatsApp",
      ok: share,
      detail: share ? "The share sheet is available." : "No share sheet here; receipts are copied instead.",
    },
  ];
}
