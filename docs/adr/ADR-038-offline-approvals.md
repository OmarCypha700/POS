# ADR-038: Signed offline approvals

**Status:** Proposed · **Validated by:** spike S6

## Problem
Approval workflows (ADR-025) assume the server is reachable. Shops that are offline still need a manager override for refunds and discounts.

## Recommendation
While online, a manager's device generates an Ed25519 key pair (WebCrypto, with a fallback library if needed). The server registers the public key as a time-limited delegation (default 7 days) listing the permitted actions and limits. Offline, the manager enters their PIN, and the device signs a hash of the event and the action. The server verifies the signature and delegation and records an ApprovalDecision with `channel=offline_signed`. Policies decide which actions allow offline override (`allow_offline_override`). An invalid signature makes the event `accepted_with_conflict`; a completed sale is never rejected.

## Impact
Phase 4. Needs a WebCrypto Ed25519 support check on target browsers (S6).

## Spike S6 result (2 Dec 2026)
Validated on desktop Chromium and with the server's `cryptography` library; phones are checked with doc 15. Refinement: the key pair is made **on the till** where the manager approves (enrolled online with the manager's PIN). The private key is kept only wrapped with a PIN-derived key (PBKDF2-SHA256, 600,000 rounds, AES-GCM). The delegation is per manager and till. Fallback for browsers without Ed25519: WebCrypto ECDSA P-256, no extra library. Details and limits: `docs/spikes/S6-offline-approval-signing.md`.

## Built in step 4.5 (3 Dec 2026)
As refined by S6, with these details:
- A manager's key on a till is set up when they approve there with their PIN while online; no separate step. It lasts 7 days and is renewed when under 2 days are left.
- The till signs a fixed text (`contracts/test-vectors/offline-approval.json`): the key, the action, the record's id, the sale, the amount and percent as the till wrote them, who asked, and when. The server checks the signature first, then compares the signed amount and percent with its own figures.
- Keys are revoked when the manager changes their PIN, when a newer key replaces them, or when removed on the till or the Approvals page. A key removed before a record arrives does not count for it.
- Every failure is recorded and flagged with its reason; the record is never refused (`accepted_with_conflict`).
- Events: `sale.completed` v7, `sale.voided` v2, `sale.returned` v2. ECDSA P-256 is not built (only if the phone checks need it).
