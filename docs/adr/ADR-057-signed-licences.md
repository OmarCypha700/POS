# ADR-057: Signed offline licences

**Status:** **Accepted** by the product owner on 8 Dec 2026. Proposed in step 8.0, from spike S13 ([spikes/S13-licences.md](../spikes/S13-licences.md)). It details ADR-030 and ADR-040 and follows D8-8.

## Problem
Local servers and dedicated installations need to know their plan without depending on the control centre being reachable. Today a local server's plan is set by its installer (doc 16 D-B3). A shop must never be stopped from selling because of a licence.

## Decision
- **Format:** `{format, kid, body, sig}`. The body is canonical JSON and the signature is Ed25519, using the `cryptography` library already in use.
- **The body holds:**
  - the installation, tenant and deployment;
  - the plan and its entitlements, in `subscriptions` names;
  - `issued_at`, `valid_until` and `refresh_after`.
- **Keys:** only the control centre signs, with a key file outside any database. The app carries the current and next public keys, selected by `kid`.
- **Refresh:** daily and outbound only. The last good licence is kept. Each licence is valid for 45 days.
- **Expiry:**
  1. valid;
  2. **30 days of grace**, with a banner for owners and managers;
  3. **admin paused**: no new users, branches, tills or plan changes.

  **Sales, refunds, shifts, reports and exports never stop.**
- **Clock:** effective time is the latest of the device clock, the newest `issued_at` seen and the newest server `Date` seen. It is stored, so a clock moved back can't extend a licence.
- **Scope:**
  - local servers, where it replaces the installer-set plan;
  - dedicated installations.

  The shared cloud reads plans directly. `subscriptions.require()` and `limit()` remain the only gate.

## Alternatives considered
1. **An online check on every start-up:** breaks the offline promise.
2. **A licence that blocks selling after expiry:** puts a shop's trade and data at the mercy of a billing problem.
3. **JWT libraries:** a new dependency for a format we can sign and check in a few lines with a library we already use.

## Consequences
- A tampered or foreign licence is refused, and the last good one stays in force.
- This is not DRM. Someone controlling a local server can change the code. The licence keeps honest installations honest.

## Implementation status (step 8.4, 8 Dec 2026)

**Built:**
- **Control centre:** `cc/core/signing.py` and `cc/licensing`: signing, plan terms, the check-in endpoint and tokens.
- **POS:** `apps/subscriptions/licence.py` (checking, states, the clock rule) and `apps/migration/check_in.py` (the daily check-in).
- **Formats:** `contracts/control-centre/licence.v1` and `check-in.v1`. A shared test vector (`contracts/test-vectors/licence.v1.json`) is checked byte for byte by both projects.

**Differences from the decision above:**
- **The licence body has no `tenant_id`.** A local or dedicated installation holds exactly one business, and a local server's business id doesn't exist yet when its first licence is issued for set-up. The licence binds to the installation id and deployment instead.
- **Adding devices never pauses.** A cashier's replacement phone must always be possible, or selling could stop. Only new staff, branches and tills (registers) pause.
- **Licences are off until the app ships the control centre's public key.** That key is made on the control centre's server in step 8.5 and shipped in that release. Until then local servers keep the installer-set plan, so nothing changes for anyone today.
- **The check-in returns the licence**, so one outbound call a day does both the heartbeat and the licence refresh.

