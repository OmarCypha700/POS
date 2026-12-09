# ADR-052: First payment provider — Paystack, in test mode first

**Status:** **Accepted** by the product owner on 6 Dec 2026. Proposed in step 6.0 from spike S9 ([spikes/S9-payment-providers.md](../spikes/S9-payment-providers.md))

## Problem
Doc 21 (Phase 6) needs one provider to build against first, so that a till can take mobile money and card payments the provider confirms. ADR-020 named Paystack as the first candidate and Hubtel for evaluation, "verify current terms and fees". S9 checked both against their official documentation on 6 December 2026.

## Decision
- **Paystack first**, in **test mode** until the questions below are answered.
- **At the till:**
  - a **mobile money prompt** (Create Charge with the customer's number and network; 180 seconds to approve);
  - **"pay on your phone"**: a QR code of Paystack's hosted checkout link, so cards and MoMo are paid on the customer's own phone and card details never reach us.
- **Confirmation:** a payment succeeds only when **Verify** says so. A signed webhook (`Paystack-Signature`, timestamped; the older `x-paystack-signature` accepted when that is all there is) speeds it up but never decides alone. Failures are found by Verify, because webhooks come only for successes. A local server uses Verify only.
- **The shop's own account:** its secret key and webhook signing secret are entered by the owner, encrypted, and never shown again. The shop pastes our webhook address into its own Paystack dashboard. Settlement goes to the shop's own bank or MoMo account; we hold nothing.
- **Refunds:** Paystack refunds, partial allowed, with our refund id as Paystack's reference, so retries are safe. "Needs attention" is shown to a manager.
- **Settlements:** matched through the Settlements API.
- **Fees:** the actual `fees` on each payment where given. Otherwise from the shop's own fee schedule with its source; we ship no rates.
- **Hubtel: not built now.** Revisit after Phase 8 hosting and Hubtel's answers (S9 §7).
- **Before live money:** Paystack's answers to S9 §7 questions 1 (keys in third-party software) and 2 (email for walk-in customers).

## Alternatives considered
1. **Hubtel first:** Ghana-native with a very good sandbox, but:
   - callbacks are unsigned;
   - every shop's account must allowlist our server's fixed IPv4 addresses, which rules out local servers on ordinary lines;
   - walk-in MoMo may need an OTP step;
   - refunds are whole-order only, within 45 days;
   - its pricing page needs a sign-in.
2. **Both at once:** twice the work and testing before either is proven at a counter.
3. **Neither, keep manual recording only:** the PRD asks for confirmed payments; manual recording stays anyway.

## Consequences
- New provider adapter `paystack` behind the provider interface (doc 05 §8), with a fake provider for tests and the demo.
- A QR code on the till screen needs a QR library: a small dependency decision in step 6.3.
- Test mode cannot make a Ghana MoMo payment fail, so failure paths are tested with the fake provider and recorded responses.
- The product owner creates the Paystack test account and keeps its keys in `backend/.env` (doc 21 §10).
