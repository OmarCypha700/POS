// Builds the service worker's precache list from the static export (ADR-048).
// Pure functions, tested in sw-manifest.test.mjs; used by build-sw.mjs after `next build`.
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";

// Files the worker must never precache.
const EXCLUDE = new Set(["sw.js"]);

/** All files under `dir`, as URL paths ("/checkout/index.html"). */
export function listFiles(dir) {
  const out = [];
  const walk = (current) => {
    for (const name of readdirSync(current)) {
      const full = join(current, name);
      if (statSync(full).isDirectory()) walk(full);
      else out.push("/" + relative(dir, full).split(sep).join("/"));
    }
  };
  walk(dir);
  return out.sort();
}

/**
 * Precache entries with a content hash each. Pages ("x/index.html") are listed by their
 * directory URL ("/x/"): the server redirects "/x/index.html" to "/x/", and browsers refuse
 * a cached redirected response for a page load.
 * @returns {{ version: string, entries: {url: string, revision: string}[] }}
 */
export function buildManifest(dir) {
  const entries = [];
  for (const file of listFiles(dir)) {
    if (EXCLUDE.has(file.slice(1))) continue;
    const revision = createHash("sha256").update(readFileSync(join(dir, file))).digest("hex").slice(0, 16);
    const url = file.endsWith("/index.html") ? file.slice(0, -"index.html".length) : file;
    entries.push({ url, revision });
  }
  entries.sort((a, b) => a.url.localeCompare(b.url));
  const version = createHash("sha256")
    .update(entries.map((e) => `${e.url}:${e.revision}`).join("\n"))
    .digest("hex")
    .slice(0, 12);
  return { version, entries };
}

export const PLACEHOLDER = "self.__ACPOS_PRECACHE__";

/** Replace the placeholder in sw.js with the manifest. Throws if it is missing. */
export function injectManifest(swSource, manifest) {
  if (!swSource.includes(PLACEHOLDER)) {
    throw new Error(`sw.js does not contain ${PLACEHOLDER}`);
  }
  return swSource.replace(PLACEHOLDER, JSON.stringify(manifest));
}
