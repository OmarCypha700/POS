# ADR-035: Device-bound opaque tokens

**Status:** Proposed

## Problem
The authentication model is unspecified. Clients run on different origins (web, `capacitor://localhost`, Electron `app://`), must keep working offline between syncs, and devices must be revocable.

## Alternatives
1. **Opaque random tokens stored hashed server-side, bound to a Device and Membership.** Access token 15 min; refresh token rotating with reuse detection.
2. JWT access tokens + refresh (e.g. simplejwt). Stateless, but revocation needs a denylist anyway.
3. Cookie sessions. Awkward across Capacitor and Electron origins, and needs CSRF handling.

## Recommendation
Option 1, built in the `accounts` app with a DRF authentication class. Refresh-token reuse revokes the whole token family and flags the device. Device revocation blocks refresh and sync immediately. Offline, the device keeps working with the cached session for checkout; sync requires a valid refresh.

## Impact
Phase 1. Small custom code, but fully revocable and auditable.
