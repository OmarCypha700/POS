# ADR-050: Sales name their seller; the server verifies the claim

**Status:** Approved by product owner (1 Dec 2026: "Fix credit first") · Implemented

## Problem
A sale made offline is sent later under whatever sign-in the device has at that moment. If cashier A signed out with unsent sales and B signed in on the same till, the server credited A's sales to B (found in step 2.5). Wrong attribution undermines cash reconciliation and staff accountability.

## Decision
- New event version **`sale.completed` v2** (`contracts/sync/sale.completed.v2.schema.json`): identical to v1 plus a required `payload.sale.seller_membership_id`, the member signed in when the sale was made. The app now always sends v2. v1 stays accepted for events already queued by older app versions (credited to the sender, as before).
- The server (`sales.services.resolve_seller`) credits the sale to the named seller only if **that member had signed in on this same device before the sale** (a device token was issued to them there, within the clock allowance). This stops a device crediting sales to someone who never used it.
- If the claim cannot be verified (never signed in on the device, sale dated before their first sign-in there, unknown or other-business member), the sale is **still recorded** (never refused, doc 06 §7). It is credited to the sender and flagged **`seller_unverified`** (high) for a manager.
- Permission checks, the sale's member, stock movements and the audit actor all use the verified seller. The audit record also notes `sent_by_membership_id` when someone else sent it.

## Alternatives considered
1. Block sign-out while sales are unsent: unworkable offline, and a dead phone could not be handed over.
2. Hold another member's queued sales until they sign in again: sales could wait indefinitely.
3. Trust the device's claim without verification: lets a device put sales on anyone.

## Consequences
- No database change: `Sale.membership` now means the seller; `InboxEvent.membership` stays the sender.
- Tests: `backend/tests/test_sale_attribution.py` (6), `record-sale.test.js` (seller in event; refusal without a sign-in).
- Verified in the browser: cashier sold offline and signed out; the manager signed in on the same till; the sale was credited to the cashier with no flag.
