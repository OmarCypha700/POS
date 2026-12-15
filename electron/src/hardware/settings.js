"use strict";

/**
 * This computer's printer and drawer settings (step 7.5, doc 22 §5.7), in hardware.json in
 * the app's data folder. Saved on this computer only: another till has its own printers.
 *
 *   receipt.mode  "dialog"  — the print dialog, as in a browser (the default);
 *                 "driver"  — straight to a Windows printer, without the dialog;
 *                 "network" — ESC/POS over the network to a printer in the hardware list.
 *   drawer        opened through the network receipt printer's drawer port only (S10 §7.2).
 *
 * Pure Node; tested in test/hardware.test.js.
 */

const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");

const MODES = ["dialog", "driver", "network"];

const DEFAULTS = Object.freeze({
  version: 1,
  receipt: { mode: "dialog", printer: "", host: "", port: 9100, auto_print: false, print_logo: true },
  drawer: { enabled: false, on_cash_sale: true, pin: 0 },
});

/**
 * A printer on the shop's own network: a private or link-local IPv4 address, this computer,
 * or a local name ("pos-printer", "printer.local"). Never an internet address.
 */
function localHost(text) {
  const host = String(text ?? "").trim().toLowerCase();
  if (!host || host.length > 100) return null;
  if (net.isIPv4(host)) {
    const [a, b] = host.split(".").map(Number);
    const ok =
      a === 10 || a === 127 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) || (a === 169 && b === 254);
    return ok ? host : null;
  }
  if (net.isIP(host)) return null; // IPv6: not needed for shop printers
  if (!/^[a-z0-9](?:[a-z0-9-]{0,62})(?:\.[a-z0-9-]{1,63})*$/.test(host)) return null;
  return !host.includes(".") || host.endsWith(".local") || host.endsWith(".lan") ? host : null;
}

/** Settings from the page → { settings } or { problem }. */
function cleanSettings(input) {
  if (!input || typeof input !== "object") return { problem: "No settings." };
  const r = input.receipt ?? {};
  const d = input.drawer ?? {};
  const mode = r.mode ?? "dialog";
  if (!MODES.includes(mode)) return { problem: "Choose how receipts print." };
  // print_logo (step 29.6b): on unless turned off, for a printer that cannot take images.
  const receipt = { ...DEFAULTS.receipt, mode, auto_print: r.auto_print === true, print_logo: r.print_logo !== false };
  if (mode === "driver") {
    if (typeof r.printer !== "string" || !r.printer.trim() || r.printer.length > 200) {
      return { problem: "Choose the receipt printer." };
    }
    receipt.printer = r.printer;
  }
  if (mode === "network") {
    const host = localHost(r.host);
    if (!host) return { problem: "Type the printer's address on the shop's network, for example 192.168.1.50." };
    const port = r.port === undefined || r.port === "" ? 9100 : Number(r.port);
    if (!Number.isInteger(port) || port < 1 || port > 65535) return { problem: "The port is a number from 1 to 65535." };
    Object.assign(receipt, { host, port });
  }
  if (mode === "dialog") receipt.auto_print = false; // a dialog after every sale would get in the way
  const enabled = d.enabled === true;
  if (enabled && mode !== "network") {
    return { problem: "The app opens the drawer through a network receipt printer only." };
  }
  if (d.pin !== undefined && d.pin !== 0 && d.pin !== 1) return { problem: "The drawer pin is 2 or 5." };
  const drawer = { enabled, on_cash_sale: d.on_cash_sale !== false, pin: d.pin ?? 0 };
  return { settings: { version: 1, receipt, drawer } };
}

const file = (dir) => path.join(dir, "hardware.json");

function loadSettings(dir) {
  try {
    const { settings } = cleanSettings(JSON.parse(fs.readFileSync(file(dir), "utf8")));
    if (settings) return settings;
  } catch {
    // none yet, or not ours: the defaults
  }
  return structuredClone(DEFAULTS);
}

function saveSettings(dir, settings) {
  fs.mkdirSync(dir, { recursive: true });
  const temp = `${file(dir)}.tmp`;
  fs.writeFileSync(temp, JSON.stringify(settings, null, 2));
  fs.renameSync(temp, file(dir));
}

/** For the page: what it needs to show and decide, nothing more. */
function publicSettings(settings) {
  return structuredClone(settings);
}

module.exports = { DEFAULTS, MODES, localHost, cleanSettings, loadSettings, saveSettings, publicSettings };
