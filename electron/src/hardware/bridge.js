"use strict";

/**
 * The hardware bridge (step 7.5, doc 22 §5.7): what the page may ask of the printers and the
 * drawer, every argument checked here. Electron's printing and the network are passed in, so
 * the rules are tested without them (test/hardware.test.js).
 *
 * Every call answers { ok: true, ... } or { ok: false, problem } and never throws for a
 * printer problem: a printer that is off must never stop a sale.
 */

const escpos = require("./escpos");
const { cleanSettings, loadSettings, publicSettings, saveSettings } = require("./settings");

const WIDTHS_MM = new Set([58, 80]);

function createHardware({ dir, send, listPrinters, printPage, log = console.warn }) {
  let settings = loadSettings(dir);
  const fail = (problem) => ({ ok: false, problem });

  async function printers() {
    try {
      const list = await listPrinters();
      return {
        ok: true,
        printers: list.map((p) => ({ name: p.name, label: p.displayName || p.name, default: Boolean(p.isDefault) })),
      };
    } catch {
      return fail("Windows didn't list the printers.");
    }
  }

  async function sendBytes(bytes) {
    const { host, port } = settings.receipt;
    try {
      await send({ host, port, bytes });
      return { ok: true };
    } catch (error) {
      log(`Receipt printer at ${host}:${port}: ${error.message}`);
      return fail(error.message);
    }
  }

  return {
    settings: () => publicSettings(settings),

    save(input) {
      const { settings: next, problem } = cleanSettings(input);
      if (problem) return fail(problem);
      saveSettings(dir, next);
      settings = next;
      return { ok: true, settings: publicSettings(settings) };
    },

    printers,

    /** The page's receipt, as laid out for paper, straight to the Windows printer. */
    async printPage(sender, size) {
      if (settings.receipt.mode !== "driver") return fail("Receipts aren't set to print straight to a printer.");
      const width = Number(size?.width_mm);
      const length = Number(size?.length_mm);
      if (!WIDTHS_MM.has(width) || !Number.isFinite(length) || length < 20 || length > 3000) {
        return fail("The receipt's size isn't valid.");
      }
      const listed = await printers();
      const printer = settings.receipt.printer;
      if (!listed.ok || !listed.printers.some((p) => p.name === printer)) {
        return fail(`The receipt printer "${printer}" isn't connected to this computer.`);
      }
      try {
        await printPage(sender, { deviceName: printer, widthMicrons: width * 1000, heightMicrons: Math.ceil(length) * 1000 });
        return { ok: true };
      } catch (error) {
        log(`Printing to ${printer}: ${error.message}`);
        return fail(`The receipt didn't print: ${error.message}`);
      }
    },

    /** A receipt as lines, built into ESC/POS here and sent to the network printer. */
    async printReceipt(input) {
      if (settings.receipt.mode !== "network") return fail("Receipts aren't set to print to a network printer.");
      const { doc, problem } = escpos.checkDocument(input);
      if (problem) return fail(problem);
      if (doc.drawer && !settings.drawer.enabled) doc.drawer = false;
      // A printer that cannot take images prints the receipt without the logo (step 29.6b).
      if (settings.receipt.print_logo === false) doc.lines = doc.lines.filter((line) => !line.image);
      const result = await sendBytes(escpos.buildReceipt(doc, { drawerPin: settings.drawer.pin }));
      return { ...result, drawer_opened: result.ok && doc.drawer };
    },

    /** Only the drawer pulse. The page records the opening (who, why) as a till event. */
    async openDrawer() {
      if (!settings.drawer.enabled || settings.receipt.mode !== "network") {
        return fail("No cash drawer is set up on this computer.");
      }
      return sendBytes(escpos.buildDrawerPulse({ drawerPin: settings.drawer.pin }));
    },
  };
}

/** Electron's silent print of a page, as a promise. */
function electronPrintPage(webContents, { deviceName, widthMicrons, heightMicrons }) {
  return new Promise((resolve, reject) => {
    webContents.print(
      {
        silent: true,
        deviceName,
        printBackground: true,
        color: false,
        margins: { marginType: "none" },
        pageSize: { width: widthMicrons, height: heightMicrons },
      },
      (success, failureReason) => (success ? resolve() : reject(new Error(failureReason || "unknown reason"))),
    );
  });
}

module.exports = { createHardware, electronPrintPage };
