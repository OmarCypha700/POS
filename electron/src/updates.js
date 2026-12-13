"use strict";

/**
 * Updates for the installed till (step 8.8, ADR-059, doc 24 §5.9).
 *
 * - Squirrel.Windows reads our own static feed: <feed>/win32/x64/<channel>/RELEASES and the
 *   .nupkg files beside it. The feed's address is fixed when the installer is built
 *   (forge.config.mjs writes update-feed.json); a build without one never updates itself.
 * - The channel belongs to the till, not the build, so a release tested on "test" can be
 *   promoted to "stable" unchanged. Every till follows "stable" unless the file updates.json
 *   in its data folder says {"channel": "test"} (our own tills, set by our staff).
 * - It checks shortly after start-up and every 4 hours, downloads in the background, and
 *   the new version starts with the next start of the app. It never restarts on its own:
 *   the till shows "Update ready" and the person restarts when no sale is open.
 * - The first run after installing doesn't check soon: Squirrel still holds its lock then.
 *
 * Pure Node: Electron's autoUpdater is passed in, so test/updates.test.js drives it.
 */

const CHANNELS = ["test", "stable"];
const CHECK_EVERY_MS = 4 * 60 * 60 * 1000;
const FIRST_CHECK_MS = 15 * 1000;
const FIRST_RUN_CHECK_MS = 10 * 60 * 1000;

/**
 * The checked feed settings, or { problem }. `feed` is the base address ("…/desktop"):
 * HTTPS only, no user name, password, query or fragment.
 */
function feedSettings({ feed, channel }) {
  if (!feed) return { problem: "This build doesn't update itself." };
  let url;
  try {
    url = new URL(feed);
  } catch {
    return { problem: "The update feed address isn't valid." };
  }
  if (url.protocol !== "https:") return { problem: "Updates come only over HTTPS." };
  if (url.username || url.password || url.search || url.hash) {
    return { problem: "The update feed address must be a plain HTTPS address." };
  }
  if (!CHANNELS.includes(channel)) return { problem: `The update channel must be one of: ${CHANNELS.join(", ")}.` };
  const base = url.toString().replace(/\/+$/, "");
  return { feed: base, channel, url: `${base}/win32/x64/${channel}/` };
}

/** update-feed.json for a build, from the build's environment ({} = no updates). */
function buildSettings(env) {
  const feed = (env.ACPOS_UPDATE_FEED ?? "").trim();
  if (!feed) return {};
  const settings = feedSettings({ feed, channel: "stable" });
  if (settings.problem) throw new Error(`ACPOS_UPDATE_FEED: ${settings.problem}`);
  return { feed: settings.feed };
}

function readJson(read) {
  try {
    const value = JSON.parse(read());
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  } catch {
    return {};
  }
}

/**
 * The feed from the build's update-feed.json and the channel from the till's updates.json
 * ("stable" when the file is missing, broken or names anything else).
 */
function loadSettings({ readBuild, readTill }) {
  const { feed } = readJson(readBuild);
  const { channel } = readJson(readTill);
  return { feed: typeof feed === "string" ? feed : undefined, channel: CHANNELS.includes(channel) ? channel : "stable" };
}

/**
 * `updater`: Electron's autoUpdater (an EventEmitter with setFeedURL, checkForUpdates and
 * quitAndInstall). `timers`: { setTimeout, setInterval } (tests pass fakes).
 */
function createUpdater({ updater, settings, platform, packaged, firstRun, timers = globalThis, log = console }) {
  const state = { state: "off", version: null, checkedAt: null, problem: null, channel: null };
  const set = (changes) => Object.assign(state, changes);

  function check() {
    if (state.state === "downloading" || state.state === "ready" || state.state === "off") return;
    try {
      updater.checkForUpdates();
    } catch (error) {
      log.warn?.(`Update check failed: ${error.message}`);
      set({ state: "idle", problem: "Couldn't check for updates." });
    }
  }

  function start() {
    if (platform !== "win32" || !packaged) {
      set({ problem: "Updates apply only to the installed Windows app." });
      return status();
    }
    const feed = feedSettings(settings ?? {});
    if (feed.problem) {
      set({ problem: feed.problem });
      return status();
    }
    updater.on("checking-for-update", () => set({ state: "checking", problem: null }));
    updater.on("update-available", () => set({ state: "downloading", problem: null }));
    updater.on("update-not-available", () => set({ state: "idle", checkedAt: new Date().toISOString() }));
    updater.on("update-downloaded", (_event, _notes, name) => {
      set({ state: "ready", version: versionFrom(name), checkedAt: new Date().toISOString(), problem: null });
    });
    updater.on("error", (error) => {
      log.warn?.(`Update failed: ${error?.message ?? error}`);
      // A download that is ready stays ready; anything else tries again at the next check.
      if (state.state !== "ready") set({ state: "idle", problem: "Couldn't check for updates." });
    });
    updater.setFeedURL({ url: feed.url });
    set({ state: "idle", channel: feed.channel, problem: null });
    timers.setTimeout(check, firstRun ? FIRST_RUN_CHECK_MS : FIRST_CHECK_MS);
    timers.setInterval(check, CHECK_EVERY_MS);
    return status();
  }

  function status() {
    return { ...state };
  }

  /** Restart into the new version: only when one is ready, and only when the person asks. */
  function restart() {
    if (state.state !== "ready") return { problem: "No update is ready." };
    updater.quitAndInstall();
    return { ok: true };
  }

  return { start, check, status, restart };
}

/** Squirrel names the release "AlfaCalixPOS 1.2.3" or gives just the version. */
function versionFrom(name) {
  const match = /(\d+\.\d+\.\d+)/.exec(String(name ?? ""));
  return match ? match[1] : null;
}

module.exports = {
  CHANNELS,
  CHECK_EVERY_MS,
  FIRST_CHECK_MS,
  FIRST_RUN_CHECK_MS,
  buildSettings,
  createUpdater,
  feedSettings,
  loadSettings,
};
