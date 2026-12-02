# Spike S2 — Browser storage (IndexedDB) for offline sales

**Date:** 1 December 2026 · **Status:** Partly done: desktop Chromium verified; phones still to test with the checklist in doc 15 (`docs/15-PHONE-BROWSER-CHECKS.md`). Results go in a "Phones" section here.

## Question

Can browser storage hold unsent sales safely: atomic writes across stores, enough space, and survival across reloads and restarts?

## What was tested, and where

| Check | Result | Where |
|---|---|---|
| A transaction writing to `sales` and `outbox`, then aborted, leaves **nothing** in either store; a committed one keeps both | **Pass** | Raw IndexedDB in the app's Chromium 156 browser (Windows), plus the repository contract tests (fake IndexedDB) |
| Recording a sale is all-or-nothing (sale, outbox event, sequence number, stock), including when the event fails validation | **Pass** | `record-sale.test.js` |
| Unsent sales survive a page reload with the server down, and are sent once the server returns | **Pass** | Demo walkthrough, step 2.6 |
| Unsent sales survive a local database schema upgrade | **Pass** | `db-upgrade.test.js` |
| Storage quota available | ~1.5 GB (usage ~4 MB including cached app files) | Chromium 156, Windows |
| `navigator.storage.persist()` granted | **No** (also after an explicit request) | Chromium 156, site not installed |

## Findings

1. Atomicity holds in a real browser, which is what "a sale never exists without its outbox event" relies on.
2. Space is not a concern: a sale record plus its event is a few KB, so even 100,000 unsent sales would be far below the quota.
3. **Persistence is not granted to an ordinary website.** Chromium grants it mainly to installed apps or sites with high engagement. Without it, data can be evicted under storage pressure, oldest-used sites first. Mitigations in place: the 24-hour "unsent sales" warning, the request on every start, and installing the app (manifest from step 2.6), which raises the chance it is granted.

## Not yet tested (needs real devices)

| Browser | What to check |
|---|---|
| Android Chrome (installed and not installed) | `persist()` result, quota, eviction after days unused, offline reload |
| iOS / iPadOS Safari, home-screen app | Safari can remove script-written storage for sites not used for 7 days unless installed; confirm behaviour for the installed app |
| Desktop Firefox and Safari | `persist()` prompt behaviour; offline reload |

Until iOS is tested, iOS stays "supported with caveats" (doc 00 Q4). The procedure is the walkthrough in doc 12 §3 plus this console snippet:

```js
await navigator.storage.persist(); await navigator.storage.persisted(); await navigator.storage.estimate();
```

## Recommendation

Keep IndexedDB/Dexie as the browser store (ADR-034 stands). Tell shops to **install the app** on the device they sell from. Run the device checks above before a public launch, and decide then whether iOS shops should use the Capacitor app (spike S3) instead of Safari.
