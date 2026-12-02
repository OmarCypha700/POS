# ADR-048: Hand-written service worker with a build-time precache list

**Status:** Approved by product owner (1 Dec 2026, with doc 11) · Implemented in step 2.6

## Decision
`public/sw.js` is written by hand. A post-build script lists the files in `frontend/out/` to precache. No Workbox or Serwist dependency.

## Rationale
Settles the ADR-033 open point. Works with the static export and Turbopack without a bundler plugin; the logic needed (precache the app shell, network-first for API calls, never cache API responses) is small.

## Constraint
Service workers run only in secure contexts (HTTPS or localhost). A LAN demo over plain HTTP will not load offline (doc 11 §9).

## Implementation notes (step 2.6)
- Pages are precached under their directory URL (`/x/`), not `/x/index.html`: the server redirects the latter, and a cached redirected response cannot answer a navigation.
- The worker never intercepts `/api`, `/healthz` or `/readyz`; the outbox handles being offline.
- New versions wait for the user ("Reload to update"); there is no automatic `skipWaiting`.
- `sw.js` must be served with `Cache-Control: no-cache` (configured for demo hosting; any other host must do the same).
