# Spike S13 — Signed offline licences and the grace period (ADR-057)

**Date:** 8 December 2026 · **Status:** Done (step 8.0). The prototype is in the session scratchpad, and the design is carried into step 8.4.

## Question

How can a local server or dedicated installation know its plan **without asking the control centre every time**? What should happen when a licence runs out, given that a shop must never be stopped from selling? And how do we stop a changed clock from extending a licence?

## What was tested

A prototype with the server's own library (`cryptography` 51.0.1, Python 3.12.7) on this PC:

| Check | Result |
|---|---|
| Sign a licence (Ed25519) over canonical JSON (sorted keys, no spaces, UTF-8) | Works. The whole file is **677 bytes** |
| Check it with only the public key, offline | **Valid**, and the body reads back unchanged |
| Change the plan from `business` to `enterprise` inside the body | **Refused** (`bad_signature`) |
| A licence signed with a key the app doesn't know | **Refused** (`unknown_key`) |
| Day 10 of a 45-day licence | `valid` |
| Day 50 (inside 30 days' grace) | `grace` |
| Day 80 (after grace) | `admin_paused` |
| Device clock set back to day 5, after the app had already seen day 80 | Still `admin_paused` |
| Cost of a check | About **0.16 ms**, small enough to check on every start-up and every hour |

## Design (for step 8.4)

**The file:**
```json
{"format": 1, "kid": "cc-2026-1", "body": "<base64url canonical JSON>", "sig": "<base64url Ed25519>"}
```

The body holds:
- `licence_id`, `installation_id` and `tenant_id`;
- `deployment` (`local` or `dedicated`);
- `plan` and `entitlements`, in the same names `subscriptions` uses today;
- `issued_at`, `valid_until` and `refresh_after`.

- **Signing:** done only by the control centre. The private key is kept in a file readable only by its service, never in a database and never in Git.
- **Key rotation:** each key has an id (`kid`). The app ships with the current public key and the next one, and a licence names the key that signed it. Rotation means:
  1. ship the next public key in a release;
  2. start signing with it;
  3. drop the old key two releases later.
- **Refresh:** the installation fetches its licence daily, after `refresh_after`, and keeps the last good one. Fetching is outbound only. A failure is just logged, and the next day it tries again.
- **Default lengths:** 45 days' validity, renewed daily while the customer is paying. Grace is 30 days (D8-8).
- **On expiry:**
  - valid until `valid_until`;
  - then **grace**, with a banner for owners and managers;
  - then **admin paused**: no new users, branches, tills or plan changes.
  - **Selling, refunds, shifts, reports and exports never stop**, so a business can always reach its own data.
- **Clock rule:** effective time = the latest of the device clock, the newest `issued_at` seen and the newest server `Date` header seen. That latest-seen time is stored in the database, so moving the clock back can't extend a licence.
- **Where it applies:**
  - local servers: it replaces the installer-set plan (doc 16 D-B3);
  - dedicated installations: the licence carries the plan.

  The shared cloud keeps reading plans from its own database. `subscriptions.require()` / `limit()` stay the only gate, and the licence just feeds them.
- **What the licence can't do:** stop a sale, delete data, or phone home with anything but its installation id.

## Limits

- Someone with full control of a local server can change the code itself. A licence keeps honest installations honest; it isn't DRM.
- If the control centre is down longer than the licence's validity minus grace (45 + 30 days), admin changes pause. Sales do not. Staff can also issue a longer licence by hand.
