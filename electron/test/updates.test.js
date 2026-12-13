"use strict";

/** Step 8.8: the till's update check (src/updates.js), with Squirrel's updater faked. */

const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const fs = require("node:fs");
const path = require("node:path");
const { describe, it } = require("node:test");

const updates = require("../src/updates");

const FEED = { feed: "https://updates.example.test/desktop", channel: "test" };

class FakeUpdater extends EventEmitter {
  constructor() {
    super();
    this.feedUrl = null;
    this.checks = 0;
    this.installed = 0;
  }
  setFeedURL({ url }) {
    this.feedUrl = url;
  }
  checkForUpdates() {
    this.checks += 1;
  }
  quitAndInstall() {
    this.installed += 1;
  }
}

function fakeTimers() {
  const timers = { timeouts: [], intervals: [] };
  timers.setTimeout = (fn, ms) => timers.timeouts.push({ fn, ms });
  timers.setInterval = (fn, ms) => timers.intervals.push({ fn, ms });
  return timers;
}

function started(overrides = {}) {
  const updater = new FakeUpdater();
  const timers = fakeTimers();
  const u = updates.createUpdater({
    updater,
    settings: FEED,
    platform: "win32",
    packaged: true,
    firstRun: false,
    timers,
    log: {},
    ...overrides,
  });
  u.start();
  return { u, updater, timers };
}

describe("the feed address", () => {
  it("is the channel's folder on our own HTTPS feed", () => {
    assert.equal(updates.feedSettings(FEED).url, "https://updates.example.test/desktop/win32/x64/test/");
    assert.equal(
      updates.feedSettings({ feed: "https://updates.example.test/desktop/", channel: "stable" }).url,
      "https://updates.example.test/desktop/win32/x64/stable/",
    );
  });

  for (const [settings, problem] of [
    [{}, /doesn't update itself/],
    [{ feed: "http://updates.example.test/desktop", channel: "test" }, /only over HTTPS/],
    [{ feed: "https://user:pw@updates.example.test/desktop", channel: "test" }, /plain HTTPS/],
    [{ feed: "https://updates.example.test/desktop?x=1", channel: "test" }, /plain HTTPS/],
    [{ feed: "not a url", channel: "test" }, /isn't valid/],
    [{ feed: FEED.feed, channel: "beta" }, /test, stable/],
  ]) {
    it(`refuses ${JSON.stringify(settings)}`, () => {
      assert.match(updates.feedSettings(settings).problem, problem);
    });
  }

  it("is fixed when the installer is built, and a wrong one stops the build", () => {
    assert.deepEqual(updates.buildSettings({}), {});
    assert.deepEqual(updates.buildSettings({ ACPOS_UPDATE_FEED: `${FEED.feed}/` }), { feed: FEED.feed });
    assert.throws(() => updates.buildSettings({ ACPOS_UPDATE_FEED: "http://x.example.test" }), /HTTPS/);
  });

  it("takes the feed from the build and the channel from the till: stable unless it says test", () => {
    const build = () => JSON.stringify({ feed: FEED.feed });
    const load = (readTill) => updates.loadSettings({ readBuild: build, readTill });
    const missing = () => {
      throw new Error("ENOENT");
    };
    assert.deepEqual(load(missing), { feed: FEED.feed, channel: "stable" });
    assert.deepEqual(load(() => '{"channel": "test"}'), FEED);
    assert.deepEqual(load(() => '{"channel": "nightly"}'), { feed: FEED.feed, channel: "stable" });
    assert.deepEqual(load(() => "{oops"), { feed: FEED.feed, channel: "stable" });
    assert.deepEqual(updates.loadSettings({ readBuild: missing, readTill: missing }), {
      feed: undefined,
      channel: "stable",
    });
  });
});

describe("checking", () => {
  it("checks soon after start-up and every 4 hours", () => {
    const { u, updater, timers } = started();
    assert.equal(updater.feedUrl, "https://updates.example.test/desktop/win32/x64/test/");
    assert.deepEqual(
      [timers.timeouts[0].ms, timers.intervals[0].ms],
      [updates.FIRST_CHECK_MS, 4 * 60 * 60 * 1000],
    );
    timers.timeouts[0].fn();
    assert.equal(updater.checks, 1);
    assert.equal(u.status().channel, "test");
  });

  it("waits on the first run after installing (Squirrel holds its lock)", () => {
    const { timers } = started({ firstRun: true });
    assert.equal(timers.timeouts[0].ms, updates.FIRST_RUN_CHECK_MS);
  });

  for (const [name, overrides] of [
    ["a development run", { packaged: false }],
    ["another system", { platform: "linux" }],
    ["a build without a feed", { settings: {} }],
  ]) {
    it(`does nothing in ${name}`, () => {
      const { u, updater, timers } = started(overrides);
      assert.equal(u.status().state, "off");
      assert.equal(updater.feedUrl, null);
      assert.equal(timers.timeouts.length + timers.intervals.length, 0);
      u.check();
      assert.equal(updater.checks, 0);
    });
  }
});

describe("an update", () => {
  it("downloads in the background and waits to be applied", () => {
    const { u, updater, timers } = started();
    updater.emit("checking-for-update");
    assert.equal(u.status().state, "checking");
    updater.emit("update-available");
    assert.equal(u.status().state, "downloading");
    timers.intervals[0].fn(); // no second check while downloading
    assert.equal(updater.checks, 0);
    updater.emit("update-downloaded", {}, "notes", "AlfaCalixPOS 0.8.0");
    assert.deepEqual([u.status().state, u.status().version], ["ready", "0.8.0"]);
    assert.equal(updater.installed, 0, "never restarts on its own");
  });

  it("is applied only when the person restarts", () => {
    const { u, updater } = started();
    assert.match(u.restart().problem, /No update is ready/);
    updater.emit("update-downloaded", {}, "", "0.8.0");
    assert.deepEqual(u.restart(), { ok: true });
    assert.equal(updater.installed, 1);
  });

  it("a failure is tried again later, and never loses an update that is ready", () => {
    const { u, updater, timers } = started();
    updater.emit("checking-for-update");
    updater.emit("error", new Error("offline"));
    assert.deepEqual([u.status().state, u.status().problem], ["idle", "Couldn't check for updates."]);
    timers.intervals[0].fn();
    assert.equal(updater.checks, 1);
    updater.emit("update-downloaded", {}, "", "0.8.0");
    updater.emit("error", new Error("offline"));
    assert.equal(u.status().state, "ready");
  });

  it("main.js passes Electron's updater and asks the person before restarting", () => {
    const main = fs.readFileSync(path.join(__dirname, "..", "src", "main.js"), "utf8");
    assert.match(main, /updater: autoUpdater/);
    assert.match(main, /firstRun: process\.argv\.includes\("--squirrel-firstrun"\)/);
    assert.match(main, /restartToUpdate[\s\S]*showMessageBox[\s\S]*if \(response !== 0\) return \{ ok: false \};/);
    assert.equal((main.match(/quitAndInstall/g) ?? []).length, 0, "only updates.js restarts");
  });
});
