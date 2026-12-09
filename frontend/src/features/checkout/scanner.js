import { useEffect, useRef } from "react";

/**
 * Keyboard-wedge barcode scanners (step 4.8). A scanner "types" the code very fast and ends
 * with Enter. People type much more slowly, so a run of at least `minLength` characters, each
 * within `maxGap` ms of the one before, followed quickly by Enter, is taken as a scan.
 *
 * `press` returns "start" for the first character of a new run, "continue" for the next ones,
 * `{ code }` when Enter completes a scan, and null otherwise.
 */
export function createScanDetector({ minLength = 4, maxGap = 50 } = {}) {
  let buffer = "";
  let last = -Infinity;
  const reset = () => {
    buffer = "";
    last = -Infinity;
  };
  return {
    press(key, time) {
      if (key === "Enter") {
        const scanned = buffer.length >= minLength && time - last <= maxGap;
        const code = buffer;
        reset();
        return scanned ? { code } : null;
      }
      if (key.length !== 1) {
        if (key !== "Shift") reset(); // scanners send Shift for capital letters
        return null;
      }
      const fresh = time - last > maxGap;
      buffer = fresh ? key : buffer + key;
      last = time;
      return fresh ? "start" : "continue";
    },
    reset,
  };
}

const TEXT_FIELDS = new Set(["INPUT", "TEXTAREA"]);

/** Put a field back to what it held before the scan, in a way React notices. */
function restoreValue(element, value) {
  if (!element || !TEXT_FIELDS.has(element.tagName) || value === null) return;
  const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(element), "value")?.set;
  if (!setter) return;
  setter.call(element, value);
  element.dispatchEvent(new Event("input", { bubbles: true }));
}

/**
 * Listen for scans anywhere on the page while `enabled`. Whichever field had the focus, the
 * scanned characters are taken back out of it and `onScan(code)` is called instead; the
 * Enter does not reach the page (so it cannot submit a form). PIN and password fields are
 * left alone.
 */
export function useBarcodeScanner(onScan, { enabled = true } = {}) {
  const handler = useRef(onScan);
  useEffect(() => {
    handler.current = onScan;
  }, [onScan]);

  useEffect(() => {
    if (!enabled) return undefined;
    const detector = createScanDetector();
    let start = { target: null, value: null };
    function onKeyDown(event) {
      const target = event.target;
      if (event.isComposing || event.repeat || event.ctrlKey || event.altKey || event.metaKey) {
        detector.reset();
        return;
      }
      if (target?.type === "password" || target?.autocomplete === "one-time-code") return;
      const result = detector.press(event.key, event.timeStamp);
      if (result === "start") {
        start = { target, value: TEXT_FIELDS.has(target?.tagName) ? target.value : null };
      } else if (result && typeof result === "object") {
        event.preventDefault();
        event.stopPropagation();
        if (start.target === target) restoreValue(target, start.value);
        handler.current(result.code);
      }
    }
    document.addEventListener("keydown", onKeyDown, true);
    return () => document.removeEventListener("keydown", onKeyDown, true);
  }, [enabled]);
}
