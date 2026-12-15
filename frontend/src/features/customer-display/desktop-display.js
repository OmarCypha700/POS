/**
 * The customer screen in the desktop app (step 29.6): the app opens the window itself on the
 * second monitor, because it does not let pages open windows. In a browser none of this
 * exists and the button opens a window the cashier drags (till-display.jsx).
 */

/** The app's calls for it, or null in a browser (or an older app without them). */
export function desktopDisplay(target = globalThis.window) {
  return target?.acposDesktop?.display ?? null;
}

/** What the app says, made safe: { available, open } as booleans, whatever came back. */
export function cleanStatus(raw) {
  return { available: raw?.available === true, open: raw?.open === true };
}

/**
 * Should the till open the screen by itself now? Once per start of the app, when this till is
 * switched on, a second monitor is connected and the window is not open yet. After the cashier
 * closes it, it stays closed until they press the button.
 */
export function shouldAutoOpen({ status, tried }) {
  return !tried && status.available && !status.open;
}
