"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { describe, it } = require("node:test");

const display = require("../src/display");
const security = require("../src/security");

const read = (name) => fs.readFileSync(path.join(__dirname, "..", "src", name), "utf8");

describe("which display shows the customer screen", () => {
  const one = [{ id: 1 }];
  const two = [{ id: 1 }, { id: 2 }];
  const three = [{ id: 1 }, { id: 2 }, { id: 3 }];

  it("opens nothing with only one display", () => {
    assert.equal(display.chooseDisplay(one, 1, null), null);
    assert.equal(display.chooseDisplay([], 1, null), null);
    assert.equal(display.chooseDisplay(undefined, 1, null), null);
  });

  it("never uses the display the till is on", () => {
    assert.equal(display.chooseDisplay(two, 1, 1).id, 2, "even if it was remembered");
    assert.equal(display.chooseDisplay(two, 2, null).id, 1);
  });

  it("uses the remembered display while it is connected, else the first other one", () => {
    assert.equal(display.chooseDisplay(three, 1, 3).id, 3);
    assert.equal(display.chooseDisplay(three, 1, 99).id, 2);
  });

  it("reads the remembered choice defensively", () => {
    assert.equal(display.parseRemembered('{"displayId":7}'), 7);
    for (const bad of ["", "nope", "{}", '{"displayId":"7"}', '{"displayId":1.5}', "null"]) {
      assert.equal(display.parseRemembered(bad), null, bad);
    }
  });
});

describe("the customer screen window is locked down", () => {
  const options = display.displayWindowOptions({ id: 2, bounds: { x: 1920, y: 0, width: 1920, height: 1080 } }, { packaged: true });
  const w = options.webPreferences;

  it("has less power than the till window: no preload, no dev tools", () => {
    assert.equal("preload" in w, false);
    assert.equal(w.devTools, false);
    assert.equal(w.contextIsolation, true);
    assert.equal(w.sandbox, true);
    assert.equal(w.nodeIntegration, false);
    assert.equal(w.webSecurity, true);
    assert.equal(w.webviewTag, false);
  });

  it("covers the chosen display, full screen, with no frame", () => {
    assert.equal(options.x, 1920);
    assert.equal(options.width, 1920);
    assert.equal(options.fullscreen, true);
    assert.equal(options.frame, false);
  });

  it("may load the customer screen and nothing else", () => {
    assert.equal(display.isDisplayUrl("app://acpos/customer-display/"), true);
    assert.equal(display.isDisplayUrl("app://acpos/customer-display"), true);
    for (const url of [
      "app://acpos/",
      "app://acpos/checkout/",
      "app://acpos/customer-display/../checkout/",
      "app://other/customer-display/",
      "https://acpos/customer-display/",
      "https://evil.example/",
      "file:///C:/x.html",
      "not a url",
    ]) {
      assert.equal(display.isDisplayUrl(url), false, url);
    }
    assert.ok(security.isAppUrl(display.DISPLAY_URL));
  });
});

describe("the calls for it", () => {
  const main = read("main.js");

  it("are listed, and only the till (an app page with the preload) can make them", () => {
    for (const channel of ["status", "open", "close"]) {
      assert.equal(security.IPC[`acpos:display:${channel}`], "app");
      assert.equal(security.senderAllowed(`acpos:display:${channel}`, "app://acpos/checkout/", true), true);
      assert.equal(security.senderAllowed(`acpos:display:${channel}`, "https://evil.example/", true), false);
      assert.equal(security.senderAllowed(`acpos:display:${channel}`, "app://acpos/checkout/", false), false);
    }
  });

  it("take no arguments from the page", () => {
    assert.match(main, /handle\("acpos:display:open", \(\) => openDisplay\(\)\)/);
    assert.match(main, /handle\("acpos:display:close", \(\) => closeDisplay\(\)\)/);
    assert.match(main, /handle\("acpos:display:status", \(\) => displayStatus\(\)\)/);
  });

  it("lock the window's navigation and close it with the till", () => {
    assert.match(main, /will-navigate", \(event, url\) => \{\s*if \(!customerDisplay\.isDisplayUrl\(url\)\) event\.preventDefault/);
    assert.match(main, /displayWindow\?\.close\(\); \/\/ the customer screen never outlives the till/);
  });
});
