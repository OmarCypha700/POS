/**
 * Whether THIS till uses a customer screen (doc 29 §4.7, ADR-064). Two things must be true:
 * the business has the "Customer screen" module on (Settings → Features), and this device has
 * been switched on, which is kept on the device, so a business with several tills chooses
 * which of them have a second screen. Both default to off.
 */
export const SWITCH_KEY = "pos.customer-display.on.v1";
export const SWITCH_EVENT = "acpos-customer-display-switch";

/** The business module is on unless the till's cached details list it as off. */
export function moduleOn(context) {
  return Boolean(context) && !(context.modules_off ?? []).includes("customer_display");
}

export function readSwitch(storage = globalThis.localStorage) {
  try {
    return storage?.getItem(SWITCH_KEY) === "1";
  } catch {
    return false;
  }
}

export function writeSwitch(on, storage = globalThis.localStorage, target = globalThis.window) {
  try {
    storage?.setItem(SWITCH_KEY, on ? "1" : "0");
  } catch {
    /* storage blocked: the switch stays off */
  }
  target?.dispatchEvent?.(new Event(SWITCH_EVENT)); // `storage` events reach other windows only
}

/** True when this till should show the button and feed the screen. */
export function displayEnabled(context, storage = globalThis.localStorage) {
  return moduleOn(context) && readSwitch(storage);
}

/** The address of the customer screen page, resolved against the current page. */
export const DISPLAY_PATH = "/customer-display/";
export const WINDOW_NAME = "acpos-customer-display";
