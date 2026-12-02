/*
 * Alfa Calix POS service worker (ADR-048). Hand-written on purpose: small and auditable.
 *
 * What it does
 * - Precaches the whole static app (the list is injected by scripts/build-sw.mjs), so the
 *   app opens and navigates with no connection.
 * - Answers app files from that cache first, ignoring query strings (Next adds ?_rsc=…).
 * - Never touches API calls: sales and sync always go to the network, and the app's own
 *   outbox handles being offline (doc 06 §4). Nothing from /api is ever cached.
 * - A new version installs in the background and waits; the page offers "Reload to update"
 *   (it sends SKIP_WAITING). Old caches are removed when the new version takes over.
 */

const MANIFEST = self.__ACPOS_PRECACHE__;
const CACHE = `acpos-shell-${MANIFEST.version}`;
const PRECACHED = new Set(MANIFEST.entries.map((entry) => entry.url));
const NETWORK_ONLY = [/^\/api\//, /^\/healthz$/, /^\/readyz$/, /^\/sw\.js$/];
const OFFLINE_PAGE = "/404.html";

/**
 * Decide how to answer a request path. Pure, so it can be tested (sw.test.mjs).
 * @returns {{ strategy: "network" | "cache-first" | "navigate-fallback", key?: string }}
 */
function route(pathname, mode) {
  if (NETWORK_ONLY.some((rule) => rule.test(pathname))) return { strategy: "network" };
  let key = null;
  if (PRECACHED.has(pathname)) key = pathname;
  else if (pathname.endsWith("/index.html") && PRECACHED.has(pathname.slice(0, -10))) {
    key = pathname.slice(0, -10);
  } else if (!pathname.endsWith("/") && PRECACHED.has(`${pathname}/`)) {
    key = `${pathname}/`;
  } else {
    // Segment prefetch: the router asks for "/r/__next.a.b.txt"; the export wrote
    // "/r/__next.a/b.txt" (ADR-033 note).
    const match = pathname.match(/^(.*\/)?__next\.(.+)\.txt$/);
    if (match) {
      const candidate = `${match[1] ?? "/"}__next.${match[2].split(".").join("/")}.txt`;
      if (PRECACHED.has(candidate)) key = candidate;
    }
  }
  if (key) return { strategy: "cache-first", key };
  if (mode === "navigate") return { strategy: "navigate-fallback" };
  return { strategy: "network" };
}
self.acposRoute = route; // exposed for tests

/** A cached response that followed a redirect cannot answer a page load; rebuild it. */
async function clean(response) {
  if (!response || !response.redirected) return response;
  const body = await response.blob();
  return new Response(body, { status: response.status, statusText: response.statusText, headers: response.headers });
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) =>
        cache.addAll(MANIFEST.entries.map((entry) => new Request(entry.url, { cache: "reload" }))),
      ),
  );
});

self.addEventListener("message", (event) => {
  if (event.data === "SKIP_WAITING") self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys.filter((key) => key.startsWith("acpos-shell-") && key !== CACHE).map((key) => caches.delete(key)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  const decision = route(url.pathname, request.mode);
  if (decision.strategy === "cache-first") {
    event.respondWith(
      caches
        .open(CACHE)
        .then((cache) => cache.match(decision.key))
        .then((hit) => (hit ? clean(hit) : fetch(request))),
    );
  } else if (decision.strategy === "navigate-fallback") {
    event.respondWith(
      fetch(request).catch(() =>
        caches
          .open(CACHE)
          .then((cache) => cache.match(OFFLINE_PAGE))
          .then((page) => clean(page) || Response.error()),
      ),
    );
  }
  // "network": not intercepted; the browser handles it normally.
});
