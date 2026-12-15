"use strict";

/**
 * The customer screen window (step 29.6, doc 29 §4.4, ADR-064). Pure helpers, no Electron
 * here, so test/display.test.js checks exactly what main.js uses.
 *
 * The window shows app://acpos/customer-display/ and nothing else. It has no preload, so the
 * page in it has no door to the desktop app at all: it only receives what the till sends
 * through the same-origin channel and the shop profile in the app's storage.
 */

const { APP_ORIGIN, windowOptions } = require("./security");

const DISPLAY_PATH = "/customer-display/";
const DISPLAY_URL = `${APP_ORIGIN}${DISPLAY_PATH}`;

/** True only for the customer screen page itself (the display window may not go anywhere else). */
function isDisplayUrl(url) {
  try {
    const u = new URL(url);
    return u.protocol === "app:" && u.host === "acpos" && u.pathname.replace(/\/*$/, "/") === DISPLAY_PATH;
  } catch {
    return false;
  }
}

/**
 * Which connected display shows the customer screen: never the one the till window is on.
 * The remembered one if it is still connected, else the first other one; null with only one
 * display (the till is then unchanged).
 * @param {Array<{id: number}>} displays
 * @param {number} tillDisplayId
 * @param {number|null} rememberedId
 */
function chooseDisplay(displays, tillDisplayId, rememberedId) {
  const others = (Array.isArray(displays) ? displays : []).filter((d) => d && d.id !== tillDisplayId);
  if (!others.length) return null;
  return others.find((d) => d.id === rememberedId) ?? others[0];
}

/** The saved choice from its file's text; anything unexpected is "nothing remembered". */
function parseRemembered(text) {
  try {
    const id = JSON.parse(text)?.displayId;
    return Number.isSafeInteger(id) ? id : null;
  } catch {
    return null;
  }
}

/**
 * The window's settings: the till window's security settings without the preload, placed over
 * the chosen display, full screen, with no menu and nothing that can open another window.
 */
function displayWindowOptions(display, { packaged }) {
  const base = windowOptions({ preload: undefined, packaged });
  const { preload: _none, ...webPreferences } = base.webPreferences;
  return {
    ...base,
    ...display.bounds,
    minWidth: undefined,
    minHeight: undefined,
    fullscreen: true,
    frame: false,
    skipTaskbar: true,
    title: "Customer screen",
    backgroundColor: "#ffffff",
    webPreferences: { ...webPreferences, devTools: false },
  };
}

module.exports = { DISPLAY_PATH, DISPLAY_URL, chooseDisplay, displayWindowOptions, isDisplayUrl, parseRemembered };
