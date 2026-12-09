/**
 * Light / dark appearance, chosen per device.
 *
 * Light is the default. A saved "dark" or "system" (match the device) lives in localStorage.
 * THEME_SCRIPT runs inline in <head> before the first paint: it resolves the choice to
 * data-theme="light" | "dark" on <html> and, for "system", keeps following the device.
 */

export const THEME_KEY = "pos-theme";
export const THEME_CHOICES = ["light", "dark", "system"];
const CHANGE_EVENT = "pos-theme-change";

export const THEME_SCRIPT = `(function(){var d=document.documentElement,m=window.matchMedia("(prefers-color-scheme: dark)");function a(){var t=null;try{t=localStorage.getItem("${THEME_KEY}")}catch(e){}d.setAttribute("data-theme",t==="dark"||(t==="system"&&m.matches)?"dark":"light")}a();m.addEventListener("change",a);window.__posApplyTheme=a})()`;

export function getThemeChoice() {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    return saved === "dark" || saved === "system" ? saved : "light";
  } catch {
    return "light";
  }
}

export function setThemeChoice(choice) {
  try {
    if (choice === "dark" || choice === "system") localStorage.setItem(THEME_KEY, choice);
    else localStorage.removeItem(THEME_KEY);
  } catch {
    // Storage blocked: the choice still applies until the page reloads.
  }
  if (typeof window.__posApplyTheme === "function") window.__posApplyTheme();
  else document.documentElement.setAttribute("data-theme", resolve(choice));
  window.dispatchEvent(new Event(CHANGE_EVENT));
}

function resolve(choice) {
  if (choice !== "system") return choice === "dark" ? "dark" : "light";
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

/** For useSyncExternalStore: re-read on a change here or in another tab. */
export function subscribeTheme(onChange) {
  const onStorage = (event) => {
    if (event.key === THEME_KEY) {
      window.__posApplyTheme?.();
      onChange();
    }
  };
  window.addEventListener(CHANGE_EVENT, onChange);
  window.addEventListener("storage", onStorage);
  return () => {
    window.removeEventListener(CHANGE_EVENT, onChange);
    window.removeEventListener("storage", onStorage);
  };
}
