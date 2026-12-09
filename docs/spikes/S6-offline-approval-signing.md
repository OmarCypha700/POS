# Spike S6 — Signing manager approvals offline (ADR-038)

**Date:** 2 December 2026 · **Status:** Built in step 4.5 (3 Dec 2026, doc 16 §10). Desktop Chromium and the server are verified. Phones are to be checked with doc 15: **Settings → This device → "Manager approvals without internet"**.

## Question

Can a till sign a manager's approval while offline, so that the server can later prove that this manager approved this exact action, and nothing else? Which browser features does that need, and what are the limits?

## What was tested

In the demo (`http://localhost:8100`, a secure address), in the Claude desktop browser pane (Chromium 156), and with the server's Python library (`cryptography` 51):

| Check | Result |
|---|---|
| Ed25519 key pair in WebCrypto | Works. 11.5 ms |
| Protect the private key with a PIN: PBKDF2-SHA256 (600,000 rounds) → AES-GCM key, then `wrapKey` | Works. Deriving the key took **269 ms** on this PC (phones will be slower; measured in the phone checks) |
| Unwrap with the right PIN, then sign | Works. The unwrapped key is **not extractable**. Signing took 0.1 ms |
| Unwrap with a wrong PIN | **Refused** (`OperationError`): no key, no signature |
| Keep a key in IndexedDB (the app's local store) | Works: browsers store `CryptoKey` objects directly |
| Server checks the browser's signature (Python `cryptography`) | **Valid** |
| Same signature, amount changed from 45.00 to 450.00 | **Invalid** |
| Same signature, checked against another manager's key | **Invalid** |
| `deviceChecks()` "Manager approvals without internet" | ✓ in this browser. Unit tests cover a browser without Ed25519 and an insecure address (no WebCrypto at all) |

## Design (refines ADR-038)

ADR-038 says the manager's *own* device holds the key. At the till, though, the manager types a PIN on the **cashier's** till, which may be offline. So the key has to be on that till. The refined design:

1. **Enrol, online.** A manager opens offline approvals on a till and enters their PIN. The till makes an Ed25519 key pair and wraps the private key with a key derived from the PIN (PBKDF2-SHA256, 600,000 rounds, random salt, AES-GCM). It keeps only the wrapped key. The server registers the public key as an **ApprovalDelegation**, containing:
   - manager, till (device), allowed actions and limits, created and expires (default 7 days);
   - **revoked** when the manager, the device or the membership is revoked.
2. **Approve, offline.** The manager enters their PIN. The till unwraps the key in memory (not extractable) and signs a canonical text that contains:
   - a format prefix, `acpos-approval-v1`;
   - tenant, delegation id, policy and action;
   - the event's idempotency key, the amount and currency;
   - the hash of the event payload without the approvals.

   The signature and delegation id go inside the event.
3. **Check, on sync.** The server rebuilds the same text from the event and checks:
   - the signature against the delegation's public key;
   - the delegation was valid when the till recorded the event, and is not revoked;
   - the action and amount are within the delegation's limits.

   It records an ApprovalDecision with channel `offline_signed`. Any failure leaves the sale **accepted and flagged**, as ADR-038 says. No sale is lost.
4. **Wrong PINs at the till.** After 5 wrong tries the app locks offline approval for 15 minutes (D13). A wrong PIN cannot produce a valid signature in any case.

## Limits (to state plainly)

- **A 4–6 digit PIN is short.** Someone who copies a till's storage could try every PIN on their own computer. With 600,000 rounds per guess that costs time, but it is feasible for a determined attacker. This is why each delegation:
  - expires (7 days by default);
  - is limited to the actions and amounts the policy allows offline;
  - is revoked with the device or the manager;
  - leaves every use audited and visible to the owner.

  A lost or stolen till must be revoked in **Devices**.
- **Signatures prove who approved, not that the approval was wise.** Policies decide which actions may be approved offline at all. My proposed defaults are:
  - voids and returns up to a limit;
  - discounts above the cashier's ceiling.

  Stock and purchasing stay online (D9).
- **The device clock is not trusted.** Validity is judged against the device's sync history and the server's receive time, as for sales (doc 06 §6).

## Fallback if a phone lacks Ed25519

- **No library is needed.** WebCrypto **ECDSA P-256** is supported far more widely and works the same way (WebCrypto signs, the server's `cryptography` verifies). The canonical text and delegation stay the same; the delegation records which algorithm it uses.
- **If a till cannot sign at all**, for example on an insecure address, offline approval is off on that till and approvals need a connection. The device check says so.
- **Decision:** I will add ECDSA P-256 in step 4.5 only if the phone checks show a target phone without Ed25519.

## Dependencies

- Server: `cryptography` (Python Cryptographic Authority; already a dependency of most Python stacks), added to `requirements.txt`.
- Browser: none (WebCrypto).

## Still to do

- Phones: the doc 15 checks now include this line.
- The PIN-key time on a low-cost phone is measured in step 4.5, which shows it when a manager enrols. If it takes more than about 2 seconds, I will propose fewer rounds for slow phones and record why.
- ~~Build it in step 4.5~~ Done (3 Dec 2026). The till shows how long setting up a key took (**Settings → Manager approvals without internet**, "set up in … s on this device"): 1.0 s in the desktop browser pane, including the call to the server.
