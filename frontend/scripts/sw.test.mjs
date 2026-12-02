import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

import { describe, expect, it } from "vitest";

import { injectManifest } from "./sw-manifest.mjs";

/** Load public/sw.js in a sandbox with a sample manifest and return its routing function. */
function loadWorker(urls) {
  const source = readFileSync(fileURLToPath(new URL("../public/sw.js", import.meta.url)), "utf8");
  const manifest = { version: "test", entries: urls.map((url) => ({ url, revision: "r" })) };
  const self = { addEventListener: () => {}, location: { origin: "http://x" } };
  vm.runInNewContext(injectManifest(source, manifest), { self, URL, Request: class {}, Response: class {} });
  return self.acposRoute;
}

const route = loadWorker([
  "/",
  "/checkout/",
  "/checkout/__next.checkout/__PAGE__.txt",
  "/checkout/index.txt",
  "/_next/static/chunks/a1.js",
  "/404.html",
]);

describe("service worker routing", () => {
  it("never intercepts API or health calls", () => {
    for (const path of ["/api/v1/sync/push", "/api/v1/auth/me", "/healthz", "/readyz", "/sw.js"]) {
      expect(route(path, "cors").strategy).toBe("network");
      expect(route(path, "navigate").strategy).toBe("network");
    }
  });

  it("serves app files from the cache", () => {
    expect(route("/_next/static/chunks/a1.js", "no-cors")).toEqual({ strategy: "cache-first", key: "/_next/static/chunks/a1.js" });
    expect(route("/checkout/index.txt", "cors").key).toBe("/checkout/index.txt");
  });

  it("answers page loads with or without the trailing slash or index.html", () => {
    for (const path of ["/checkout/", "/checkout", "/checkout/index.html"]) {
      expect(route(path, "navigate")).toEqual({ strategy: "cache-first", key: "/checkout/" });
    }
    expect(route("/", "navigate").key).toBe("/");
  });

  it("maps segment prefetch names to the exported files", () => {
    expect(route("/checkout/__next.checkout.__PAGE__.txt", "cors").key).toBe(
      "/checkout/__next.checkout/__PAGE__.txt",
    );
  });

  it("falls back to the offline page for unknown pages, and leaves other files alone", () => {
    expect(route("/nowhere/", "navigate").strategy).toBe("navigate-fallback");
    expect(route("/favicon-unknown.png", "no-cors").strategy).toBe("network");
  });
});
