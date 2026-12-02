# ADR-038: Signed offline approvals

**Status:** Proposed · **Validated by:** spike S6

## Problem
Approval workflows (ADR-025) assume the server is reachable. Shops that are offline still need a manager override for refunds and discounts.

## Recommendation
While online, a manager's device generates an Ed25519 key pair (WebCrypto, with a fallback library if needed). The server registers the public key as a time-limited delegation (default 7 days) listing the permitted actions and limits. Offline, the manager enters their PIN, and the device signs a hash of the event and the action. The server verifies the signature and delegation and records an ApprovalDecision with `channel=offline_signed`. Policies decide which actions allow offline override (`allow_offline_override`). An invalid signature makes the event `accepted_with_conflict`; a completed sale is never rejected.

## Impact
Phase 4. Needs a WebCrypto Ed25519 support check on target browsers (S6).
