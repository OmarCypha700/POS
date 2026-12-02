# ADR-040: Plan entitlements from Phase 1; signed offline licences in Phase 8

**Status:** Proposed

## Problem
ADR-030 licensing and the control centre arrive in Phase 8, but plan limits are needed in Phases 1 and 3.

## Recommendation
The `subscriptions` app stores Plan, Entitlement and TenantSubscription and exposes `require()` / `limit()`. It is the single source for feature gating. In Phase 8, local and dedicated installations additionally receive a signed licence file (Ed25519, with an expiry and grace period, cached locally) that sets the TenantSubscription. Validating it never requires a call per transaction.

## Impact
No duplicate gating logic later.
