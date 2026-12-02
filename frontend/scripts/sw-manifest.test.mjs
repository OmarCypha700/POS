import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { buildManifest, injectManifest, PLACEHOLDER } from "./sw-manifest.mjs";

function fakeExport(files) {
  const dir = mkdtempSync(join(tmpdir(), "acpos-out-"));
  for (const [path, content] of Object.entries(files)) {
    const full = join(dir, path);
    mkdirSync(join(full, ".."), { recursive: true });
    writeFileSync(full, content);
  }
  return dir;
}

describe("service worker precache manifest", () => {
  const dir = fakeExport({
    "index.html": "<html>home</html>",
    "checkout/index.html": "<html>till</html>",
    "checkout/__next.checkout/__PAGE__.txt": "rsc",
    "_next/static/chunks/a1.js": "js",
    "sw.js": PLACEHOLDER,
  });

  it("lists every exported file except the worker, pages by their directory URL", () => {
    const urls = buildManifest(dir).entries.map((e) => e.url);
    expect(urls).toEqual([
      "/",
      "/_next/static/chunks/a1.js",
      "/checkout/",
      "/checkout/__next.checkout/__PAGE__.txt",
    ]);
  });

  it("changes the version when any file changes, and only then", () => {
    const before = buildManifest(dir).version;
    expect(buildManifest(dir).version).toBe(before);
    writeFileSync(join(dir, "checkout", "index.html"), "<html>till v2</html>");
    expect(buildManifest(dir).version).not.toBe(before);
  });

  it("injects the manifest into the worker and refuses a worker without the placeholder", () => {
    const manifest = buildManifest(dir);
    const out = injectManifest(`const M = ${PLACEHOLDER};`, manifest);
    expect(out).toContain(`"version":"${manifest.version}"`);
    expect(() => injectManifest("const M = {};", manifest)).toThrow(/placeholder|does not contain/);
  });
});
