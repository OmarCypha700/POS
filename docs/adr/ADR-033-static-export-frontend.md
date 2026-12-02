# ADR-033: Next.js frontend as a client-rendered static export

**Status:** Proposed (30 Nov 2026) · **Validated by:** spike S1

## Existing decision
ADR-002 (Next.js, React, JavaScript) and ADR-008 (PWA first, Capacitor later). Spec §7.3 leaves the choice between static export and "another supported client rendering approach" open until mobile packaging.

## Problem
Capacitor serves files from the device and an offline Electron app has no Node server. Next.js server components that fetch data, route handlers, middleware and server actions need a running Next.js server. If the app is built around them, it has to be rewritten before Capacitor or Electron.

## Alternatives
1. **Static export SPA (`output: 'export'`)**: one bundle for PWA, Capacitor and Electron; Django is the only server. Loses SSR and SEO, which a logged-in POS does not need.
2. Server-rendered Next.js for web plus a separate static build for native. Two runtime models, two sets of bugs.
3. Electron bundles a Node Next.js server. Heavier, and still does not solve Capacitor.

## Recommendation
Option 1. Rules: all routes are client components for data; no `app/api`, middleware or server actions; dynamic routes use query parameters or `generateStaticParams`; the service worker is managed explicitly (Workbox or Serwist, chosen in S1). A marketing site, if needed, is a separate project.

## Impact
Phase 1 frontend scaffold follows these rules from the start. No migration cost because no code exists yet.

## Spike S1 outcome so far (M1, 30 Nov 2026)
- Next.js 16.4 with `output: 'export'` and `trailingSlash: true` builds every route to static HTML (`frontend/out/`). Served by a plain static file server, sign-up, sign-in and the setup screen work end to end against the Django API.
- `cacheComponents` and `partialPrefetching`, enabled by the scaffold, were removed. They are not needed for a client-rendered SPA.
- Finding: segment-prefetch requests (`/<route>/__next.<route>.__PAGE__.txt`) return 404 on a plain static server because the export writes `/<route>/__next.<route>/__PAGE__.txt`. Navigation still works because the router falls back to the full payload. **Handled for demo hosting** (1 Dec 2026): `backend/config/frontend.py` maps the requested name to the exported file. Other static hosts need an equivalent rewrite; recheck when Next.js is upgraded.
- **Not yet validated:** running the bundle inside Capacitor (Android/iOS) and Electron. That needs the native toolchains, so it stays open until Phase 2 (alongside S3).
