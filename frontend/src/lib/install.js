/**
 * "Install app" (the web app onto a phone's home screen or a computer's apps). Chromium
 * browsers offer it once, early, so the offer is caught when this file is first loaded and
 * kept for the menu. Others, iPhones among them, have no offer: the person is told how.
 */

let offer = null;
let installedNow = false;
const listeners = new Set();
const changed = () => listeners.forEach((listener) => listener());

export function watchInstall(target) {
  target.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    offer = event;
    changed();
  });
  target.addEventListener("appinstalled", () => {
    offer = null;
    installedNow = true;
    changed();
  });
}

export function subscribeInstall(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** "installed" (nothing to offer), "ready" (the browser can do it) or "manual". */
export function installState(win = globalThis.window) {
  const running =
    win?.acposDesktop ||
    win?.matchMedia?.("(display-mode: standalone)")?.matches ||
    win?.navigator?.standalone === true;
  if (running || installedNow) return "installed";
  return offer ? "ready" : "manual";
}

/** Show the browser's own install question. It can be asked once for each offer. */
export async function promptInstall() {
  const event = offer;
  if (!event) return;
  offer = null;
  await event.prompt();
  await event.userChoice;
  changed();
}

/** What to say where the browser has no offer. */
export function installSteps(userAgent = "") {
  if (/iPhone|iPad|iPod/.test(userAgent)) {
    return "In Safari, tap Share, then Add to Home Screen.";
  }
  return "Open your browser's menu and choose Install app or Add to Home screen. Already installed? Open it from your apps.";
}

if (typeof window !== "undefined") watchInstall(window);
