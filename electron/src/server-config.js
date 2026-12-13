"use strict";

/**
 * Where the desktop app connects (step 7.4, doc 22 §5.6), chosen at first start:
 *   - "cloud": the business's online address (https; Windows checks the certificate);
 *   - "local": the shop's local server (https, trusted only through the shop's certificate
 *     authority, pinned by its fingerprint).
 * Kept in server.json in the app's data folder. Nothing secret is in it.
 */

const fs = require("node:fs");
const path = require("node:path");

const LOOPBACK = new Set(["localhost", "127.0.0.1", "[::1]"]);

/**
 * An address as typed → its origin ("https://pos.example.com"), or the problem with it.
 * Plain http only to this computer itself (a server running on the till).
 */
function parseAddress(text, mode) {
  let raw = String(text ?? "").trim();
  if (!raw) return { problem: "Type the server's address." };
  if (!/^[a-z]+:\/\//i.test(raw)) raw = `https://${raw}`;
  let url;
  try {
    url = new URL(raw);
  } catch {
    return { problem: "That address isn't valid." };
  }
  if (url.username || url.password) return { problem: "Leave the user name and password out of the address." };
  if ((url.pathname && url.pathname !== "/") || url.search || url.hash) {
    return { problem: "Type only the address, without a page after it (for example https://pos.example.com)." };
  }
  if (url.protocol === "http:") {
    if (mode === "local") return { problem: "The shop's local server is reached with https." };
    if (!LOOPBACK.has(url.hostname)) return { problem: "Use https. Plain http is only for a server on this computer." };
  } else if (url.protocol !== "https:") {
    return { problem: "Use an https address." };
  }
  return { origin: url.origin };
}

/**
 * "Switch server" after a business has moved (step 9.4): the address the old server gave. The
 * new home is always a cloud address, so no shop certificate is carried over.
 */
function switchTarget(address, currentOrigin) {
  const { origin, problem } = parseAddress(String(address ?? "").slice(0, 300), "cloud");
  if (problem) return { problem };
  if (origin === currentOrigin) return { problem: "This till already uses that server." };
  return { origin };
}

function configPath(dir) {
  return path.join(dir, "server.json");
}

/** The saved choice, or null (first start, or a file that isn't ours). */
function loadConfig(dir) {
  try {
    const data = JSON.parse(fs.readFileSync(configPath(dir), "utf8"));
    if (data?.version !== 1 || !["cloud", "local"].includes(data.mode)) return null;
    if (parseAddress(data.origin, data.mode).origin !== data.origin) return null;
    if (data.mode === "local" && !data.authorityPem) return null;
    return data;
  } catch {
    return null;
  }
}

function saveConfig(dir, config) {
  fs.mkdirSync(dir, { recursive: true });
  const file = configPath(dir);
  const temp = `${file}.tmp`;
  fs.writeFileSync(temp, JSON.stringify({ version: 1, ...config, savedAt: new Date().toISOString() }, null, 2));
  fs.renameSync(temp, file);
}

/** The local server's setup address for its certificate (plain http, checked by fingerprint). */
function authorityUrl(origin) {
  const u = new URL(origin);
  return `http://${u.host.replace(/:\d+$/, "")}/connect/shop-ca.crt`;
}

module.exports = { parseAddress, switchTarget, loadConfig, saveConfig, configPath, authorityUrl };
