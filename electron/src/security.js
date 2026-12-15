"use strict";

/**
 * The desktop app's security settings in one place (step 7.4, ADR-054, doc 08 §2), so the
 * security test (test/security.test.js) checks exactly what the app uses.
 *
 * Pure Node: no Electron here.
 */

const path = require("node:path");

/** The app's own origin. The window never loads anything else. */
const SCHEME = "app";
const HOST = "acpos";
const APP_ORIGIN = `${SCHEME}://${HOST}`;

/** Privileges for app://: a standard, secure origin (IndexedDB, fetch, code cache). No service worker. */
const SCHEME_PRIVILEGES = {
  standard: true,
  secure: true,
  supportFetchAPI: true,
  stream: true,
  codeCache: true,
  corsEnabled: false,
  allowServiceWorkers: false,
  bypassCSP: false,
};

/**
 * Content Security Policy for every page from app://. Everything comes from the app itself;
 * the API is reached through app://acpos/api/ (forwarded by the main process), so no other
 * origin is ever contacted from the page. Next.js's static export puts its start-up data in
 * inline scripts, hence 'unsafe-inline' for scripts; no remote script can load.
 */
const CSP = [
  "default-src 'self'",
  "script-src 'self' 'unsafe-inline'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "connect-src 'self'",
  "worker-src 'self' blob:",
  "frame-src 'self' blob:",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

/** Window settings. `devTools` only in a development run, never in the installed app. */
function windowOptions({ preload, packaged }) {
  return {
    width: 1280,
    height: 820,
    minWidth: 360,
    minHeight: 500,
    show: false,
    backgroundColor: "#ffffff",
    autoHideMenuBar: true,
    title: "Alfa Calix POS",
    webPreferences: {
      preload,
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      nodeIntegrationInWorker: false,
      nodeIntegrationInSubFrames: false,
      webSecurity: true,
      allowRunningInsecureContent: false,
      experimentalFeatures: false,
      webviewTag: false,
      navigateOnDragDrop: false,
      safeDialogs: true,
      spellcheck: false,
      // Chromium's own PDF viewer, for label PDFs shown in the page (step 7.5; labels always
      // print through the print dialog, ADR-053). Electron has no other plugins.
      plugins: true,
      devTools: !packaged,
    },
  };
}

/** Only pages of the app itself; never a remote site, a file or a blob. */
function isAppUrl(url) {
  try {
    const u = new URL(url);
    return u.protocol === `${SCHEME}:` && u.host === HOST;
  } catch {
    return false;
  }
}

/** Permissions a page may use: copying a receipt to share it. Everything else is refused. */
const ALLOWED_PERMISSIONS = new Set(["clipboard-sanitized-write"]);

/**
 * The only IPC channels, and which page may use each. `app`: any app page (top frame);
 * `setup`: only the server setup page.
 */
const IPC = {
  "acpos:info": "app",
  "acpos:store:read": "app",
  "acpos:store:write": "app",
  "acpos:store:remove": "app",
  "acpos:server:change": "app",
  // Step 9.4: go to the address a moved business gave (after the person's yes, asked here).
  "acpos:server:switch": "app",
  // Step 7.5: printers and the cash drawer.
  "acpos:hw:settings": "app",
  "acpos:hw:save": "app",
  "acpos:hw:printers": "app",
  "acpos:hw:print-page": "app",
  "acpos:hw:print-receipt": "app",
  "acpos:hw:drawer": "app",
  // Step 8.8: whether an update is ready, and restarting into it (after the person's yes).
  "acpos:update:status": "app",
  "acpos:update:restart": "app",
  // Step 29.6: the customer screen window on a second monitor (doc 29 §4.4).
  "acpos:display:status": "app",
  "acpos:display:open": "app",
  "acpos:display:close": "app",
  "acpos:setup:current": "setup",
  "acpos:setup:connect": "setup",
  "acpos:setup:cancel": "setup",
};

const SETUP_PATH = "/_desktop/setup.html";

/** Keys the page may keep in encrypted storage, and the most it may store per key. */
const STORE_KEYS = new Set(["installation_id", "session"]);
const STORE_MAX_BYTES = 16 * 1024;

/** Whether an IPC call comes from a page allowed to make it (top frame of an app page). */
function senderAllowed(channel, frameUrl, isTopFrame) {
  const who = IPC[channel];
  if (!who || !isTopFrame || !isAppUrl(frameUrl)) return false;
  if (who === "setup") return new URL(frameUrl).pathname === SETUP_PATH;
  return true;
}

/** Request headers passed on to the server; the rest (cookies, origin) stay behind. */
const FORWARD_HEADERS = new Set([
  "accept",
  "accept-language",
  "authorization",
  "content-type",
  "idempotency-key",
  "x-request-id",
]);
const RETURN_HEADERS = new Set([
  "cache-control",
  "content-disposition",
  "content-type",
  "retry-after",
  "x-left-out", // label test page: barcode types that didn't fit (step 7.5)
  "x-request-id",
]);

/**
 * The file for an app:// path inside `root`, or null if it would leave `root`.
 * "/" → index.html, "/sales/" → sales/index.html, "/sales" → sales/index.html.
 */
function staticFile(root, pathname) {
  let decoded;
  try {
    decoded = decodeURIComponent(pathname);
  } catch {
    return null;
  }
  if (decoded.includes("\0")) return null;
  let rel = decoded.replace(/^\/+/, "");
  if (rel === "" || rel.endsWith("/")) rel += "index.html";
  else if (!path.extname(rel)) rel += "/index.html";
  const full = path.resolve(root, rel);
  const base = path.resolve(root) + path.sep;
  return full.startsWith(base) ? full : null;
}

/**
 * Next.js asks for a page's data as "/sales/__next.sales.__PAGE__.txt", while the static
 * export writes it as "/sales/__next.sales/__PAGE__.txt". The path to try instead, or null.
 */
function nextDataFallback(pathname) {
  const m = /^(.*\/)__next\.([^/]+)\.txt$/.exec(pathname);
  if (!m) return null;
  const parts = m[2].split(".");
  if (parts.length < 2) return null;
  return `${m[1]}__next.${parts[0]}/${parts.slice(1).join("/")}.txt`;
}

/**
 * Start-up switches the installed app refuses: they would let another program drive the page
 * (and so read the signed-in session). The fuses already disable --inspect and NODE_OPTIONS;
 * Chromium's remote debugging has no fuse.
 */
function forbiddenSwitch(argv) {
  return argv.find((a) => /^--(remote-debugging-(port|pipe|address)|inspect|inspect-brk|js-flags)(=|$)/i.test(a)) ?? null;
}

module.exports = {
  forbiddenSwitch,
  nextDataFallback,
  APP_ORIGIN,
  SCHEME,
  HOST,
  SCHEME_PRIVILEGES,
  CSP,
  windowOptions,
  isAppUrl,
  ALLOWED_PERMISSIONS,
  IPC,
  SETUP_PATH,
  STORE_KEYS,
  STORE_MAX_BYTES,
  senderAllowed,
  FORWARD_HEADERS,
  RETURN_HEADERS,
  staticFile,
};
