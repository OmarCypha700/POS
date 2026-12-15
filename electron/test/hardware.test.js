"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");
const { describe, it } = require("node:test");

const { createHardware } = require("../src/hardware/bridge");
const { send } = require("../src/hardware/network-printer");
const { cleanSettings, DEFAULTS, localHost } = require("../src/hardware/settings");

const tempDir = () => fs.mkdtempSync(path.join(os.tmpdir(), "acpos-hw-test-"));
const NETWORK = { receipt: { mode: "network", host: "192.168.1.50", port: 9100 }, drawer: { enabled: true } };

function fakeHardware({ printers = [{ name: "XP-80", displayName: "XP-80", isDefault: true }], sendFails = false } = {}) {
  const sent = [];
  const printed = [];
  const hw = createHardware({
    dir: tempDir(),
    send: async ({ host, port, bytes }) => {
      if (sendFails) throw new Error("Can't reach the printer. Is it on, and on this network?");
      sent.push({ host, port, hex: bytes.toString("hex") });
    },
    listPrinters: async () => printers,
    printPage: async (sender, options) => printed.push({ sender, options }),
    log: () => {},
  });
  return { hw, sent, printed };
}

describe("printer settings", () => {
  it("start as the print dialog, with no drawer", () => {
    assert.equal(fakeHardware().hw.settings().receipt.mode, "dialog");
    assert.equal(fakeHardware().hw.settings().drawer.enabled, false);
    assert.equal(DEFAULTS.receipt.port, 9100);
  });

  it("accept printers on the shop's network only", () => {
    for (const good of ["192.168.1.50", "10.0.0.7", "172.20.1.1", "169.254.3.4", "127.0.0.1", "pos-printer", "printer.local"]) {
      assert.equal(localHost(good), good, good);
    }
    for (const bad of ["8.8.8.8", "printer.example.com", "172.32.0.1", "::1", "", "a b", "http://192.168.1.5"]) {
      assert.equal(localHost(bad), null, bad);
    }
  });

  it("check every field", () => {
    assert.ok(cleanSettings({ receipt: { mode: "fax" } }).problem);
    assert.ok(cleanSettings({ receipt: { mode: "driver", printer: "" } }).problem);
    assert.ok(cleanSettings({ receipt: { mode: "network", host: "8.8.8.8" } }).problem);
    assert.ok(cleanSettings({ receipt: { mode: "network", host: "192.168.1.5", port: 70000 } }).problem);
    assert.ok(cleanSettings({ receipt: { mode: "driver", printer: "XP" }, drawer: { enabled: true } }).problem, "drawer needs network");
    assert.ok(cleanSettings({ ...NETWORK, drawer: { enabled: true, pin: 3 } }).problem);
    const { settings } = cleanSettings({ receipt: { mode: "dialog", auto_print: true } });
    assert.equal(settings.receipt.auto_print, false, "no dialog after every sale");
  });

  it("are saved on this computer and survive a restart", () => {
    const dir = tempDir();
    const options = { dir, send: async () => {}, listPrinters: async () => [], printPage: async () => {} };
    const hw = createHardware(options);
    assert.equal(hw.save({ ...NETWORK, receipt: { ...NETWORK.receipt, auto_print: true } }).ok, true);
    const again = createHardware(options);
    assert.deepEqual(again.settings().receipt, { mode: "network", printer: "", host: "192.168.1.50", port: 9100, auto_print: true, print_logo: true });
    fs.writeFileSync(path.join(dir, "hardware.json"), '{"receipt":{"mode":"network","host":"8.8.8.8"}}');
    assert.equal(createHardware(options).settings().receipt.mode, "dialog", "a bad file means the defaults");
  });
});

describe("printing", () => {
  it("prints the page silently only to a connected Windows printer", async () => {
    const { hw, printed } = fakeHardware();
    assert.equal((await hw.printPage("page", { width_mm: 80, length_mm: 90 })).ok, false, "dialog mode");
    hw.save({ receipt: { mode: "driver", printer: "XP-80" } });
    assert.deepEqual(await hw.printPage("page", { width_mm: 80, length_mm: 90.2 }), { ok: true });
    assert.deepEqual(printed[0], { sender: "page", options: { deviceName: "XP-80", widthMicrons: 80000, heightMicrons: 91000 } });
    for (const size of [{ width_mm: 100, length_mm: 90 }, { width_mm: 80, length_mm: 5 }, { width_mm: 80, length_mm: "x" }, null]) {
      assert.equal((await hw.printPage("page", size)).ok, false, JSON.stringify(size));
    }
    hw.save({ receipt: { mode: "driver", printer: "Unplugged printer" } });
    assert.match((await hw.printPage("page", { width_mm: 80, length_mm: 90 })).problem, /isn't connected/);
  });

  it("sends ESC/POS to the network printer, with the pulse only when a drawer is set up", async () => {
    const { hw, sent } = fakeHardware();
    hw.save({ receipt: NETWORK.receipt });
    const doc = { paper: "80mm", lines: [{ text: "Hi" }], drawer: true };
    assert.deepEqual(await hw.printReceipt(doc), { ok: true, drawer_opened: false });
    assert.ok(!sent[0].hex.includes("1b7000"), "no drawer set up: no pulse");
    hw.save(NETWORK);
    assert.deepEqual(await hw.printReceipt(doc), { ok: true, drawer_opened: true });
    assert.ok(sent[1].hex.startsWith("1b401b700019fa"));
    assert.equal(sent[1].host, "192.168.1.50");
    assert.equal((await hw.printReceipt({ paper: "80mm", lines: [] })).ok, false);
  });

  it("opens the drawer only when one is set up", async () => {
    const { hw, sent } = fakeHardware();
    assert.equal((await hw.openDrawer()).ok, false);
    hw.save(NETWORK);
    assert.deepEqual(await hw.openDrawer(), { ok: true });
    assert.equal(sent.at(-1).hex, "1b401b700019fa");
  });

  it("reports a printer that is off, never throws", async () => {
    const { hw } = fakeHardware({ sendFails: true });
    hw.save(NETWORK);
    const result = await hw.printReceipt({ paper: "80mm", lines: [{ text: "x" }] });
    assert.deepEqual(result, { ok: false, problem: "Can't reach the printer. Is it on, and on this network?", drawer_opened: false });
    assert.equal((await hw.openDrawer()).ok, false);
  });
});

describe("the network connection", () => {
  it("delivers every byte to the printer's port", async () => {
    const received = [];
    const server = net.createServer((socket) => socket.on("data", (d) => received.push(d)));
    await new Promise((r) => server.listen(0, "127.0.0.1", r));
    const { port } = server.address();
    await send({ host: "127.0.0.1", port, bytes: Buffer.from([0x1b, 0x40, 0x41, 0x0a]) });
    await new Promise((r) => setTimeout(r, 50));
    server.close();
    assert.equal(Buffer.concat(received).toString("hex"), "1b40410a");
  });

  it("says so when nothing is listening", async () => {
    const probe = net.createServer();
    await new Promise((r) => probe.listen(0, "127.0.0.1", r));
    const { port } = probe.address();
    await new Promise((r) => probe.close(r));
    await assert.rejects(send({ host: "127.0.0.1", port, bytes: Buffer.from([0x0a]) }), /refused|reach/);
  });

  it("gives up on a printer that never answers", async () => {
    const server = net.createServer(() => {}); // accepts, then never reads to the end
    await new Promise((r) => server.listen(0, "127.0.0.1", r));
    const { port } = server.address();
    const silent = { connect: () => new net.Socket() }; // never connects
    await assert.rejects(send({ host: "127.0.0.1", port, bytes: Buffer.from([0x0a]), timeoutMs: 100, ...silent }), /in time/);
    server.close();
  });
});

describe("the logo setting (step 29.6b)", () => {
  const image = { width: 8, height: 1, data: Buffer.from([0xaa]).toString("base64") };
  const doc = { paper: "80mm", lines: [{ image }, { text: "Shop" }] };
  const run = async (printLogo) => {
    const { hw, sent } = fakeHardware();
    assert.equal(hw.save({ ...NETWORK, receipt: { ...NETWORK.receipt, print_logo: printLogo } }).ok, true);
    assert.equal((await hw.printReceipt(doc)).ok, true);
    return sent[0].hex;
  };

  it("is on unless turned off, and a settings file from before has it on", () => {
    assert.equal(cleanSettings({ receipt: { mode: "dialog" } }).settings.receipt.print_logo, true);
    assert.equal(cleanSettings({ receipt: { mode: "dialog", print_logo: false } }).settings.receipt.print_logo, false);
  });

  it("prints the image when on, and leaves it out when off", async () => {
    assert.match(await run(true), /1d763000/);
    assert.doesNotMatch(await run(false), /1d763000/);
    assert.match(await run(false), /53686f70/, "the text still prints");
  });
});
