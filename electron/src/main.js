"use strict";

/**
 * Alfa Calix POS desktop app: main process (step 7.4, doc 22 §5.6, ADR-054).
 *
 * - The app is the same static bundle as the PWA, served from app://acpos/ (never file://,
 *   never a remote site). It works fully offline.
 * - app://acpos/api/… is passed on to the chosen server here, so the page only ever talks to
 *   its own origin. The shop's local server is trusted only through its pinned certificate
 *   authority.
 * - The page gets one narrow API (preload.js). Every call is checked here: channel, sender
 *   and arguments.
 */

const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { app, autoUpdater, BrowserWindow, Menu, dialog, ipcMain, net, protocol, safeStorage, screen, session } = require("electron");

const { chainFromElectron, fingerprintOf, normaliseFingerprint, verifyPinned } = require("./pinning");
const security = require("./security");
const { createSecureStore, electronCrypto } = require("./secure-store");
const { authorityUrl, loadConfig, parseAddress, saveConfig, switchTarget } = require("./server-config");
const { createHardware, electronPrintPage } = require("./hardware/bridge");
const networkPrinter = require("./hardware/network-printer");
const { createUpdater, loadSettings } = require("./updates");
const customerDisplay = require("./display");

/**
 * The Windows installer (Squirrel) starts the app with --squirrel-* while installing,
 * updating and removing it: add or remove the shortcuts, then quit at once.
 */
function handleInstallerEvent() {
  if (process.platform !== "win32") return false;
  const event = process.argv[1];
  if (!event?.startsWith("--squirrel-")) return false;
  const { spawn } = require("node:child_process");
  const updateExe = path.resolve(path.dirname(process.execPath), "..", "Update.exe");
  const exe = path.basename(process.execPath);
  const run = (args) => {
    try {
      spawn(updateExe, args, { detached: true }).on("close", () => app.quit());
    } catch {
      app.quit();
    }
  };
  if (event === "--squirrel-install" || event === "--squirrel-updated") run(["--createShortcut", exe]);
  else if (event === "--squirrel-uninstall") run(["--removeShortcut", exe]);
  else app.quit();
  return true;
}

if (app.isPackaged && security.forbiddenSwitch(process.argv)) {
  // Never run the installed till with remote debugging on.
  app.exit(1);
}

const installing = handleInstallerEvent();

protocol.registerSchemesAsPrivileged([{ scheme: security.SCHEME, privileges: security.SCHEME_PRIVILEGES }]);

// One window per computer: a second start brings the open one forward.
const primary = !installing && app.requestSingleInstanceLock();
if (!primary) app.quit();

const DATA_DIR = () => app.getPath("userData");
const BUNDLE_DIR = () =>
  app.isPackaged ? path.join(process.resourcesPath, "out") : path.join(__dirname, "..", "..", "frontend", "out");
const SETUP_DIR = path.join(__dirname, "setup");

let config = null; // the saved server choice
let store = null;
let hardware = null;
let mainWindow = null;
let displayWindow = null; // the customer screen (step 29.6)
let updates = null; // step 8.8: the update check

// ---------------------------------------------------------------- the server's certificate

function pinnedFor(choice, hostname) {
  if (choice?.mode === "local" && new URL(choice.origin).hostname === hostname) return choice.authorityPem;
  return null;
}

/** `choice()` gives the server choice whose pinned authority applies to this session. */
function checkCertificates(ses, choice) {
  ses.setCertificateVerifyProc((request, callback) => {
    const authorityPem = pinnedFor(choice(), request.hostname);
    if (!authorityPem) return callback(-3); // anything else: Windows and Chromium decide
    const result = verifyPinned({
      chain: chainFromElectron(request.certificate),
      hostname: request.hostname,
      authorityPem,
    });
    if (!result.ok) console.warn(`Refused the certificate of ${request.hostname}: ${result.why}`);
    callback(result.ok ? 0 : -2);
  });
}

/**
 * A fresh in-memory session for one setup attempt. Chromium remembers certificate decisions
 * per session, so an attempt never inherits an earlier one's "refused" or "accepted", and the
 * app's own session meets a server only once it has been chosen.
 */
function probeSession(choice) {
  const probe = session.fromPartition(`acpos-probe-${require("node:crypto").randomUUID()}`, { cache: false });
  checkCertificates(probe, () => choice);
  return probe;
}

// ---------------------------------------------------------------- app:// pages and the API

function withHeaders(response, extra) {
  const headers = new Headers(response.headers);
  for (const [k, v] of Object.entries(extra)) headers.set(k, v);
  return new Response(response.body, { status: response.status, headers });
}

async function serveFile(root, pathname) {
  let file = security.staticFile(root, pathname);
  if (file && !fs.existsSync(file)) {
    const other = security.nextDataFallback(pathname);
    file = other ? security.staticFile(root, other) : null;
    if (file && !fs.existsSync(file)) file = null;
  }
  if (!file) {
    const missing = path.join(root, "404.html");
    if (!fs.existsSync(missing)) return new Response("Not found", { status: 404 });
    const page = await net.fetch(pathToFileURL(missing).toString());
    return withHeaders(new Response(page.body, { status: 404, headers: page.headers }), {
      "Content-Security-Policy": security.CSP,
    });
  }
  const response = await net.fetch(pathToFileURL(file).toString());
  return withHeaders(response, {
    "Content-Security-Policy": security.CSP,
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-cache",
  });
}

async function forwardToServer(request, url) {
  if (!config) return new Response(null, { status: 503 });
  const headers = new Headers();
  for (const [k, v] of request.headers) if (security.FORWARD_HEADERS.has(k.toLowerCase())) headers.set(k, v);
  const init = { method: request.method, headers, redirect: "manual" };
  if (!["GET", "HEAD"].includes(request.method)) init.body = await request.arrayBuffer();
  let response;
  try {
    response = await net.fetch(`${config.origin}${url.pathname}${url.search}`, init);
  } catch {
    // Unreachable or refused: the page sees a network error, as in the browser, and works offline.
    return Response.error();
  }
  const out = new Headers();
  for (const [k, v] of response.headers) if (security.RETURN_HEADERS.has(k.toLowerCase())) out.set(k, v);
  return new Response(response.body, { status: response.status, statusText: response.statusText, headers: out });
}

function serveApp() {
  protocol.handle(security.SCHEME, (request) => {
    const url = new URL(request.url);
    if (url.host !== security.HOST) return new Response("Not found", { status: 404 });
    if (url.pathname.startsWith("/api/")) return forwardToServer(request, url);
    if (url.pathname.startsWith("/_desktop/")) return serveFile(SETUP_DIR, url.pathname.slice("/_desktop".length));
    if (request.method !== "GET" && request.method !== "HEAD") return new Response(null, { status: 405 });
    return serveFile(BUNDLE_DIR(), url.pathname);
  });
}

// ---------------------------------------------------------------- the page's calls

function allowed(event, channel) {
  const frame = event.senderFrame;
  const top = frame && frame === event.sender.mainFrame;
  const ok = security.senderAllowed(channel, frame?.url ?? "", Boolean(top));
  if (!ok) console.warn(`Refused ${channel} from ${frame?.url ?? "an unknown page"}`);
  return ok;
}

/** `withSender`: the work also gets the calling page (for printing that page). */
function handle(channel, work, { withSender = false } = {}) {
  ipcMain.handle(channel, (event, ...args) => {
    if (!allowed(event, channel)) throw new Error("Not allowed.");
    return withSender ? work(event.sender, ...args) : work(...args);
  });
}

function checkKey(key) {
  if (typeof key !== "string" || !security.STORE_KEYS.has(key)) throw new Error("Unknown key.");
}

function info() {
  return {
    platform: "electron",
    version: app.getVersion(),
    serverOrigin: config?.origin ?? null,
    serverMode: config?.mode ?? null,
  };
}

async function connect(form) {
  if (!form || typeof form !== "object") return { problem: "Fill in the form." };
  const mode = form.mode === "local" ? "local" : form.mode === "cloud" ? "cloud" : null;
  if (!mode) return { problem: "Choose where this till connects." };
  const { origin, problem } = parseAddress(String(form.address ?? "").slice(0, 300), mode);
  if (problem) return { problem };
  const next = { mode, origin };
  if (mode === "local") {
    const pinned = normaliseFingerprint(String(form.fingerprint ?? "").slice(0, 200));
    if (!pinned) return { problem: "Type the 64 letters and digits of the fingerprint from the local server's setup page." };
    let pem;
    try {
      const response = await probeSession(null).fetch(authorityUrl(origin), { signal: AbortSignal.timeout(8000) });
      if (!response.ok) throw new Error(String(response.status));
      pem = (await response.text()).slice(0, 20000);
      if (fingerprintOf(pem) !== pinned) {
        return { problem: "The local server's certificate doesn't match that fingerprint. Check it on the server's setup page. Nothing was saved." };
      }
    } catch {
      return { problem: "Can't fetch the shop's certificate from the local server. Is it on, and on this network?" };
    }
    Object.assign(next, { authorityPem: pem, authorityFingerprint: pinned });
  }
  try {
    const health = await probeSession(next).fetch(`${origin}/healthz`, { signal: AbortSignal.timeout(8000) });
    if (!health.ok) return { problem: `The server answered, but not as expected (${health.status}).` };
  } catch {
    return {
      problem:
        mode === "local"
          ? "Can't reach the local server securely. Check the address; a certificate that isn't the shop's is refused."
          : "Can't reach that server. Check the address and the internet connection.",
    };
  }
  const changing = Boolean(config);
  saveConfig(DATA_DIR(), next);
  if (changing) {
    app.relaunch();
    app.exit(0);
  } else {
    config = loadConfig(DATA_DIR());
    mainWindow?.loadURL(`${security.APP_ORIGIN}/`);
  }
  return { ok: true };
}

async function changeServer() {
  const { response } = await dialog.showMessageBox(mainWindow, {
    type: "warning",
    buttons: ["Change server", "Cancel"],
    defaultId: 1,
    cancelId: 1,
    title: "Change server",
    message: "Connect this till to another server?",
    detail:
      "You'll sign in again. Sales not yet sent stay on this computer and are only sent to the server they belong to: send them first (Sync now).",
  });
  if (response !== 0) return false;
  await store.clear();
  mainWindow?.loadURL(`${security.APP_ORIGIN}${security.SETUP_PATH}`);
  return true;
}

/**
 * Step 9.4: the business has moved. Unlike Change server, the till keeps its identity (the
 * new server knows it) and its waiting sales are sent there. Only the sign-in is forgotten.
 */
async function switchServer(address) {
  const { origin, problem } = switchTarget(address, config?.origin);
  if (problem) return { ok: false, problem };
  const { response } = await dialog.showMessageBox(mainWindow, {
    type: "question",
    buttons: ["Switch server", "Not now"],
    defaultId: 1,
    cancelId: 1,
    title: "Switch server",
    message: `Connect this till to ${origin}?`,
    detail:
      "Switch only if you know your business has moved there. You'll sign in again. Sales not yet sent stay on this computer and are sent to the new server.",
  });
  if (response !== 0) return { ok: false };
  const next = { mode: "cloud", origin };
  try {
    const health = await probeSession(next).fetch(`${origin}/healthz`, { signal: AbortSignal.timeout(8000) });
    if (!health.ok) throw new Error(String(health.status));
  } catch {
    return { ok: false, problem: "Can't reach the new server. Check the internet connection and try again." };
  }
  await store.remove("session");
  saveConfig(DATA_DIR(), next);
  app.relaunch();
  app.exit(0);
  return { ok: true };
}

function registerCalls() {
  ipcMain.on("acpos:info", (event) => {
    event.returnValue = allowed(event, "acpos:info") ? info() : null;
  });
  handle("acpos:store:read", async (key) => {
    checkKey(key);
    return store.read(key);
  });
  handle("acpos:store:write", async (key, value) => {
    checkKey(key);
    const text = JSON.stringify(value ?? null);
    if (text.length > security.STORE_MAX_BYTES) throw new Error("Too large.");
    await store.write(key, JSON.parse(text));
  });
  handle("acpos:store:remove", async (key) => {
    checkKey(key);
    await store.remove(key);
  });
  handle("acpos:server:change", () => changeServer());
  handle("acpos:server:switch", (address) => switchServer(address));
  handle("acpos:setup:current", () => ({ mode: config?.mode ?? null, origin: config?.origin ?? "", first: !config }));
  handle("acpos:setup:connect", (form) => connect(form));
  handle("acpos:setup:cancel", () => {
    if (config) mainWindow?.loadURL(`${security.APP_ORIGIN}/`);
  });
  // Printers and the cash drawer (step 7.5): every argument is checked in hardware/bridge.js.
  handle("acpos:hw:settings", () => hardware.settings());
  handle("acpos:hw:save", (settings) => hardware.save(settings));
  handle("acpos:hw:printers", () => hardware.printers());
  handle("acpos:hw:print-page", (sender, size) => hardware.printPage(sender, size), { withSender: true });
  handle("acpos:hw:print-receipt", (doc) => hardware.printReceipt(doc));
  handle("acpos:hw:drawer", () => hardware.openDrawer());
  // The customer screen window (step 29.6): no arguments are read, so there is nothing to forge.
  handle("acpos:display:status", () => displayStatus());
  handle("acpos:display:open", () => openDisplay());
  handle("acpos:display:close", () => closeDisplay());
  // Updates (step 8.8): the page shows "Update ready"; restarting needs the person's yes.
  handle("acpos:update:status", () => updates.status());
  handle("acpos:update:restart", () => restartToUpdate());
}

// ---------------------------------------------------------------- the customer screen (29.6)

const DISPLAY_FILE = () => path.join(DATA_DIR(), "customer-display.json");

function rememberedDisplay() {
  try {
    return customerDisplay.parseRemembered(fs.readFileSync(DISPLAY_FILE(), "utf8"));
  } catch {
    return null;
  }
}

/** The display the customer screen would use now, or null (one display, or no till window). */
function targetDisplay() {
  if (!mainWindow) return null;
  const tillDisplay = screen.getDisplayMatching(mainWindow.getBounds());
  return customerDisplay.chooseDisplay(screen.getAllDisplays(), tillDisplay.id, rememberedDisplay());
}

function displayStatus() {
  return { available: Boolean(targetDisplay()), open: Boolean(displayWindow) };
}

function openDisplay() {
  if (displayWindow) return { ok: true, available: true, open: true };
  const target = targetDisplay();
  // With one display nothing opens and the till is unchanged.
  if (!target) return { ok: false, available: false, open: false, problem: "No second screen is connected." };
  try {
    fs.writeFileSync(DISPLAY_FILE(), JSON.stringify({ displayId: target.id }));
  } catch {
    /* not remembered: the first other display is chosen next time */
  }
  displayWindow = new BrowserWindow(customerDisplay.displayWindowOptions(target, { packaged: app.isPackaged }));
  displayWindow.setMenuBarVisibility(false);
  // This window may show the customer screen and nothing else.
  displayWindow.webContents.on("will-navigate", (event, url) => {
    if (!customerDisplay.isDisplayUrl(url)) event.preventDefault();
  });
  displayWindow.webContents.on("will-redirect", (event, url) => {
    if (!customerDisplay.isDisplayUrl(url)) event.preventDefault();
  });
  displayWindow.once("ready-to-show", () => displayWindow?.show());
  displayWindow.on("closed", () => {
    displayWindow = null;
  });
  displayWindow.loadURL(customerDisplay.DISPLAY_URL);
  return { ok: true, available: true, open: true };
}

function closeDisplay() {
  displayWindow?.close();
  displayWindow = null;
  return { ok: true, available: Boolean(targetDisplay()), open: false };
}

async function restartToUpdate() {
  if (updates.status().state !== "ready") return { problem: "No update is ready." };
  const { response } = await dialog.showMessageBox(mainWindow, {
    type: "question",
    buttons: ["Restart now", "Later"],
    defaultId: 1,
    cancelId: 1,
    title: "Update ready",
    message: "Restart the till to finish updating?",
    detail: "Finish the open sale first. Sales not yet sent stay on this computer and are sent after the restart.",
  });
  if (response !== 0) return { ok: false };
  return updates.restart();
}

// ---------------------------------------------------------------- locking down every page

app.on("web-contents-created", (_event, contents) => {
  contents.on("will-navigate", (event, url) => {
    if (!security.isAppUrl(url)) event.preventDefault();
  });
  contents.on("will-redirect", (event, url) => {
    if (!security.isAppUrl(url)) event.preventDefault();
  });
  contents.on("will-attach-webview", (event) => event.preventDefault());
  contents.setWindowOpenHandler(() => ({ action: "deny" }));
});

function lockDownSession(ses) {
  ses.setPermissionRequestHandler((contents, permission, callback, details) => {
    callback(security.ALLOWED_PERMISSIONS.has(permission) && security.isAppUrl(details.requestingUrl ?? ""));
  });
  ses.setPermissionCheckHandler((contents, permission, origin) =>
    security.ALLOWED_PERMISSIONS.has(permission) && security.isAppUrl(`${origin}/`),
  );
}

function buildMenu() {
  const template = [
    {
      label: "File",
      submenu: [
        { label: "Change server…", click: () => changeServer() },
        { type: "separator" },
        { role: "quit" },
      ],
    },
    {
      label: "View",
      submenu: [
        { role: "reload" },
        { role: "resetZoom" },
        { role: "zoomIn" },
        { role: "zoomOut" },
        { type: "separator" },
        { role: "togglefullscreen" },
        ...(app.isPackaged ? [] : [{ role: "toggleDevTools" }]),
      ],
    },
    {
      label: "Help",
      submenu: [{ label: `Alfa Calix POS ${app.getVersion()}`, enabled: false }],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function createWindow() {
  mainWindow = new BrowserWindow(
    security.windowOptions({ preload: path.join(__dirname, "preload.js"), packaged: app.isPackaged }),
  );
  mainWindow.once("ready-to-show", () => mainWindow.show());
  mainWindow.on("closed", () => {
    mainWindow = null;
    displayWindow?.close(); // the customer screen never outlives the till
  });
  const start = config ? "/" : security.SETUP_PATH;
  mainWindow.loadURL(`${security.APP_ORIGIN}${start}`);
}

app.on("second-instance", () => {
  if (mainWindow) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  }
});

app.whenReady().then(() => {
  if (!primary) return;
  config = loadConfig(DATA_DIR());
  store = createSecureStore({ dir: DATA_DIR(), crypto: electronCrypto(safeStorage) });
  hardware = createHardware({
    dir: DATA_DIR(),
    send: networkPrinter.send,
    listPrinters: () => (mainWindow ? mainWindow.webContents.getPrintersAsync() : Promise.resolve([])),
    printPage: electronPrintPage,
  });
  const ses = session.defaultSession;
  lockDownSession(ses);
  checkCertificates(ses, () => config);
  serveApp();
  updates = createUpdater({
    updater: autoUpdater,
    settings: loadSettings({
      readBuild: () => fs.readFileSync(path.join(__dirname, "update-feed.json"), "utf8"),
      readTill: () => fs.readFileSync(path.join(DATA_DIR(), "updates.json"), "utf8"),
    }),
    platform: process.platform,
    packaged: app.isPackaged,
    firstRun: process.argv.includes("--squirrel-firstrun"),
  });
  updates.start();
  registerCalls();
  buildMenu();
  createWindow();
  // A monitor taken away closes the customer screen instead of leaving it on the till's own.
  screen.on("display-removed", () => {
    if (displayWindow && !targetDisplay()) closeDisplay();
  });
});

app.on("window-all-closed", () => app.quit());

