// After `next build`: write the precache list into out/sw.js (ADR-048).
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { buildManifest, injectManifest } from "./sw-manifest.mjs";

const out = join(dirname(fileURLToPath(import.meta.url)), "..", "out");
const swPath = join(out, "sw.js");
const manifest = buildManifest(out);
writeFileSync(swPath, injectManifest(readFileSync(swPath, "utf8"), manifest));
const kb = manifest.entries.length;
console.log(`service worker: ${kb} files precached, version ${manifest.version}`);
