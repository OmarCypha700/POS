# ADR-051: Two-step sign-in with an authenticator app

**Status:** Proposed in doc 19 §5.6 and accepted with the Phase 5 plan (5 Dec 2026; numbered ADR-050 there, renumbered because ADR-050 was already taken) · Implemented in step 5.5 (6 Dec 2026) · **Paused** the same day by the product owner, to be revisited with a more practical approach: switched off (`ENABLED` in `backend/apps/accounts/two_step.py`, `FEATURE_TWO_STEP` in the frontend), code and tests kept

## Problem
A password alone protects every account, including those that can manage staff, change roles and approval rules, export the business's data or change business settings. A guessed, shared or reused password gives all of that away.

## Decision
- **Method (D-P6):** an authenticator app (TOTP, RFC 6238: HMAC-SHA1, 6 digits, 30 seconds, one step of clock drift either side), with **10 one-time recovery codes**. No SMS or email codes: works on a local server without internet, costs nothing, and SIM swaps cannot defeat it.
- **Our own code (D-P8):** `apps/accounts/totp.py`, about 40 lines on the standard library, tested against the RFC's published vectors. No new package.
- **Stored safely:** the secret is encrypted (Fernet, from the `cryptography` package already used) with a key from `MFA_KEY` or, when unset, derived from `SECRET_KEY` (on a local server, `backend/.local_secret_key`, which the nightly backup does not hold: doc 17 §5). Recovery codes are stored as SHA-256 hashes. A code is never accepted twice (the last step used is kept). A changed key means people set two-step up again; nothing else is lost.
- **Sign-in:** after the right password, an account with two-step gets a one-time challenge valid for 5 minutes, not a session; nothing is registered for the device yet. `POST /auth/login/two-step` with the challenge and a code (from the app, or a recovery code) finishes it. Five wrong codes end the challenge.
- **Requiring it (D-P7):** off by default, on every plan. The owner chooses it in Settings (`access_control.two_step.require`, owner only by default); it applies to everyone holding any of the listed permissions (default: manage staff, edit roles, change approval rules, export data, edit business settings). Someone required who has not set it up gets a session that can only set it up (`DeviceToken.setup_only`, enforced in the policy check for every endpoint); it becomes an ordinary session when they finish.
- **Tills stay signed in:** it is asked only at sign-in. Sessions that exist when the requirement is turned on keep working, offline and when they renew; it applies at the person's next sign-in.
- **Lost phone (D-P11):** recovery codes; an owner or general manager can turn it off for someone from Staff (`access_control.member.two_step_reset`; not their own, an owner's only by an owner, not for an account also used for another business); for the last owner, `localserver.py manage reset_two_step <email or phone>` on the server PC (or our support in the cloud).
- **Audited (D-P10):** turned on, turned off, reset (by whom, or on the server), new recovery codes, a sign-in with a recovery code, and changes to the requirement.

## Alternatives considered
1. SMS or email codes: need a provider and internet, cost money, and are weaker.
2. A third-party TOTP package: easy, but one more dependency for 40 lines of well-specified code.
3. Asking for the code at the till for sensitive actions: slows selling and fails offline; manager PINs already protect till approvals.

## Consequences
- New tables: `accounts.TwoStep`, `accounts.RecoveryCode`, `accounts.SignInChallenge`; `DeviceToken.setup_only`; `Organisation.two_step_for` (migration package format 1.3). Two-step itself never moves to another server: people set it up again there.
- No QR code yet (no QR library in the app): the set-up screen shows the key to type, in groups of four, and an `otpauth://` link that opens the app on a phone that has it.
- The account-wide pause after many wrong passwords or codes (D-P9) is a separate step (5.6); until then wrong codes are limited per challenge.
- Tests: `backend/tests/test_two_step.py` (18), `two-step-logic.test.js`, `auth.test.js`.
