# Spike S9 — Payment providers: Paystack and Hubtel (ADR-020, ADR-052)

**Date:** 6 December 2026 · **Status:** Done, step 6.0 of doc 21. Recommendation in §6; your decision is in ADR-052.

## Question

Which provider should the till use first to take mobile money and card payments that the provider confirms? How does each one start a payment at a counter, confirm it, refund it and report settlements? What do they publish about fees? What in their terms affects software like ours, which connects to a shop's own account?

## How this was checked

Only official sources were used: the providers' developer documentation, pricing pages and terms, read on 6 December 2026. Every point names the page it came from. Nothing was tried against a live or test account; that needs accounts you create (doc 21 §10). Where a page was not readable, or the answer was not on it, this report says so, and the question goes to the provider (§7).

**Nothing here is legal or regulatory advice.** Where a point touches licensing, consumer law or scheme rules, it is marked for professional advice.

## 1. Paystack

| Topic | What the official pages say | Source |
|---|---|---|
| Channels in Ghana | **Mobile money**: MTN (`mtn`), AT Money and Airtel (`atl`), Telecel (`vod`). **Cards**: Visa and Mastercard, through Paystack's own checkout (sending raw card details by API needs the business's own PCI-DSS certification). **Pay with Transfer** (a temporary account number): Nigeria and Ghana. USSD is Nigeria only; QR is South Africa only | [Payment channels](https://paystack.com/docs/payments/payment-channels/) |
| Mobile money at a counter | `POST /charge` with the amount in pesewas, `currency: GHS`, an email, and `mobile_money {phone, provider}`. The answer is `pay_offline` with a text to show. The customer approves on their phone **within 180 seconds**, a limit set by the networks. A `charge.success` webhook follows. If none arrives after 180 seconds, call Verify; the reason is in `data.message` | Payment channels |
| Pay on the customer's own phone | `POST /transaction/initialize` returns a link (and `access_code`) to Paystack's hosted checkout. "Every transaction includes a link that can be used to complete payment." The customer can open it on their own phone and choose MoMo or card. Card details never pass through us | [Accept payments](https://paystack.com/docs/payments/accept-payments/) |
| Confirming | `GET /transaction/verify/:reference` with the secret key. Statuses: abandoned, failed, ongoing, pending, processing, queued, reversed, success. **Webhooks are sent only for successful payments**, so failures and timeouts are found by asking Verify | [Verify payments](https://paystack.com/docs/payments/verify-payments/) |
| Webhooks | The webhook URL is set **on the merchant's own dashboard**, one per mode. Answer 200 quickly. Live retries: every 3 minutes four times, then hourly for 72 hours; test mode: hourly for 10 hours. **Signed**: `Paystack-Signature: t=…,v1=<key id>:<HMAC-SHA512>` over `t + "." + raw body`, with a webhook signing secret (`whsec_…`). Events more than 300 seconds old are rejected, and secret rotation is supported. The older `x-paystack-signature` (HMAC-SHA512 of the raw body with the secret key) is still sent while the account has a secret key. Paystack also publishes the IP addresses it sends webhooks from | [Webhooks](https://paystack.com/docs/payments/webhooks/) |
| Refunds | `POST /refund` with the transaction and an optional amount (**partial refunds allowed**, never more than paid), and **our own reference** (8–64 characters). Reusing a reference returns 409, so a retry never refunds twice. Statuses: pending, processing, **needs-attention** (Paystack needs the customer's bank details), failed (the money is returned to the merchant), processed. A processed refund can take up to 10 business days to reach the customer. Each state has a webhook | [Refunds](https://paystack.com/docs/payments/refunds/) |
| Settlements | `GET /settlement`, filtered by status and dates. Each settlement shows amount, fees and date. `GET /settlement/:id/transactions` lists its payments, so matching is **by API, with no file upload** | [Settlements API](https://paystack.com/docs/api/settlement/) |
| Fees on each payment | Webhook and verify data carry `fees` (in pesewas) for the payment, so the actual fee can be used rather than an estimate | Payment channels (sample events) |
| Published Ghana pricing (reference only) | "For local transactions **1.95%**". International cards also 1.95%, charged and settled in cedis. No fixed fee or cap is shown. "Volume discounts available". Settlement automatic on the **next working day** to a bank account (minimum GHS 50) or a MoMo wallet (no minimum). Their calculator: the customer pays GHS 50.00, the merchant gets GHS 49.02 | [Ghana pricing](https://paystack.com/gh/pricing), read 6 Dec 2026 |
| Test mode | Test keys from the dashboard. A test MTN number that approves with no PIN. No documented way to make a Ghana MoMo test payment fail. **Seen in step 6.2 (6 Dec 2026):** any other number is declined at once (HTTP 400, `data.status` failed, "Please use the test mobile money number"), and Verify then says failed, so a real test-mode failure is possible | [Test payments](https://paystack.com/docs/payments/test-payments/) |
| Rate limits | Per account (each shop has its own), with live and test counted separately. Live: 600 requests a minute by default; Verify 3,000; Create Charge 1,200. Test: 100 a minute | [Rate limits](https://paystack.com/docs/api/rate-limits/) |
| Network | Outgoing calls to `api.paystack.co` from any address. **No IP allowlist needed**, so a local server can confirm payments by Verify without receiving webhooks | Webhooks, API pages (no allowlist mentioned for calls) |
| In-person devices | **Virtual Terminal**: a poster with a QR code for the shop; in Ghana, a USSD code. The customer chooses the amount, so the payment is not tied to a sale. **Terminal** (a card machine) takes payment requests pushed from a POS. Ghana availability is not stated | [Terminal](https://paystack.com/docs/terminal/), [Virtual Terminal](https://paystack.com/docs/terminal/virtual-terminal/), [Push payment requests](https://paystack.com/docs/terminal/push-payment-requests/) |
| Terms (Ghana) | The merchant gets live and test secret keys and is "responsible for securing your secret keys — do not publish or share them with any unauthorised persons". APIs may be used "solely as described in the Documentation". Merchants may "connect with other service providers … through the Dashboard". Card scheme rules forbid surcharges for paying by card. **The terms don't say whether a shop may enter its key in third-party POS software**, or whether Paystack has a partner model (§7) | [Paystack Ghana terms](https://paystack.com/gh/terms), Merchant Services Agreement |

**An email is required** by both Create Charge and Initialize Transaction. Walk-in customers often have none. We need Paystack's guidance on what to send (§7). We will not invent customer addresses without it.

## 2. Hubtel

| Topic | What the official pages say | Source |
|---|---|---|
| Channels | Mobile money: MTN (`mtn-gh`), Telecel (`vodafone-gh`), AirtelTigo (`tigo-gh`). Cards and MoMo through **Online Checkout**, Hubtel's hosted page | [Direct Receive Money](https://developers.hubtel.com/docs/api-documentation/payment-apis/direct-receive-money), [Docs](https://developers.hubtel.com/docs) |
| Mobile money at a counter | `POST https://rmp.hubtel.com/merchantaccount/merchants/{collection account}/receive/mobilemoney` with Basic auth (API ID and key). The body carries the number (`233…`), network, amount (2 decimals), a callback URL, a description and **our reference** (up to 36 characters, never reused). Code `0001` means pending, and the result follows by callback, usually within 30 seconds | Direct Receive Money |
| **Unsolicited prompts rule** | Hubtel requires one of two safeguards: only registered users can pay, and they can't change their number; or **we confirm an unregistered number (for example by OTP) before charging it**. At a counter this could mean an OTP step for walk-in customers, unless Hubtel accepts that a cashier with the customer present is enough (§7) | Direct Receive Money; [Go live](https://developers.hubtel.com/docs/get-started/go-live) |
| **IP allowlist** | Payments, status checks and refunds accept requests **only from server IPv4 addresses Hubtel has allowlisted**, at most 4 per service. The merchant's account manager adds them, and domain names are not accepted. Each shop's Hubtel account would have to allowlist our server addresses. **A local server on a home or shop line with a changing address cannot do this** | [IP allowlisting](https://developers.hubtel.com/docs/networking) |
| Confirming | Callbacks **are not signed**: "The published v1 contract does not define a callback signature you can verify." Protect the endpoint by allowing Hubtel's callback addresses and **always checking the status before acting**. The status check is **mandatory** when no result arrives after 5 minutes: `GET https://api-txnstatus.hubtel.com/transactions/{collection account}/status?clientReference=…` | [Webhooks and callbacks](https://developers.hubtel.com/docs/webhooks), Direct Receive Money |
| Refunds | `POST https://refund-api.hubtel.com/refund/{collection account}/order/{order id}` with a callback URL. It refunds **the whole order**; there is no amount field, so **no partial refunds are documented**. Only within **45 days** (older ones by email), and the order must be at least 1 cedi. A second request while one is in progress is refused (4515) | [Refund API](https://developers.hubtel.com/docs/api-documentation/complementary-apis/refund-api) |
| Fees on each payment | Responses and callbacks give `Charges`, `AmountAfterCharges` and `AmountCharged` | [Requests and responses](https://developers.hubtel.com/docs/conventions) |
| Published pricing | **Not confirmed.** Hubtel's "Get Paid" page needs a Hubtel sign-in, which I did not do. Search results quoting Hubtel pages mention 1.95% and a monthly fee, but older Hubtel material says otherwise. **Ask Hubtel for current merchant fees in writing** (§7) | [Get Paid](https://hubtel.com/get-paid/) (sign-in required) |
| Settlement | A Hubtel docs page seen in search results mentions hourly settlement for the Sales API. **I could not open it** (that site was refused in the browser), so this is unconfirmed | Search result only |
| Sandbox | A good sandbox. Test keys come from the Workbench. **Test numbers select each outcome**: approved, insufficient funds, declined, no response (expires in 5 minutes), success with the callback lost, duplicate callback, out-of-order callback, not a wallet. There is a virtual phone and test cards | [Test your integration](https://developers.hubtel.com/docs/testing) |
| Onboarding | A merchant account at business.hubtel.com with business registration documents; an account manager completes it. A business already on Hubtel can give an "API User" role | Go live; [Authentication and accounts](https://developers.hubtel.com/docs/get-started/keys) |

## 3. Side by side, for a till

| Need | Paystack | Hubtel |
|---|---|---|
| Shop uses its own account, money settles to it | Yes (keys from its dashboard; terms question in §7) | Yes (its merchant account; allowlist and terms questions in §7) |
| Start a MoMo payment from the till | Yes, by number and network; 180 seconds to approve | Yes, by number and network; may need an OTP for walk-in customers |
| Cards without card data reaching us | Hosted checkout link | Hosted Online Checkout |
| Webhook we can verify | **Yes**, signed and timestamped | **No**: unsigned, so a status check is always needed |
| Works from a local server on a shop line | **Yes**, by Verify, outgoing only | **No**, unless the line has a fixed address the shop's account allowlists |
| Works from our cloud | Yes | Yes, with fixed outgoing addresses allowlisted per shop |
| Partial refunds | **Yes**, retry-safe with our reference | Not documented; whole order, within 45 days |
| Settlement matching by API | **Yes** | Not confirmed |
| Actual fee per payment | Yes (`fees`) | Yes (`Charges`) |
| Sandbox failure cases | Success only for Ghana MoMo | **Full set** |
| Published pricing readable without signing in | Yes | No |

## 4. What this changes in doc 21's design

- **Two ways to pay at the till**, both with no card data on our side:
  - **(a) Mobile money prompt:** the cashier types the customer's number and network.
  - **(b) Pay on your phone:** the till shows a QR code of the provider's checkout link, and the customer pays by MoMo or card on their own phone.

  (b) needs a QR code on screen. The app has no QR library yet (ADR-051), so adding one is a small dependency decision for step 6.3.
- **Waiting time:** the 3-minute timeout (D6-7) fits the networks' 180-second limit. The till asks Verify when no webhook has arrived by then. **Failures are only known by asking**, because Paystack sends webhooks for successes only.
- **The shop enters two secrets:** its secret key and its webhook signing secret (`whsec_…`). It also pastes the webhook address we show into its own Paystack dashboard. Both signature headers are checked: the new one when present, the older one otherwise.
- Amounts go to Paystack in pesewas and are checked against the sale exactly.
- **Refunds:** our refund id is the Paystack refund reference, so a retry is safe. A "needs attention" refund is shown to a manager as "Paystack needs the customer's bank details; finish it in your Paystack dashboard". It is not marked done.
- **Settlements:** fetched by API, with no file upload.
- **Fees:** the actual fee on each payment is used where Paystack gives it. Fee schedules (§5.6) still cover estimates and planning.

## 5. Risks found

| Risk | Note |
|---|---|
| Paystack's terms on entering keys in third-party software | Unclear (§1). Ask before any live use (§7). Test mode is unaffected |
| Email required for walk-in customers | Ask Paystack (§7). Until answered, the till asks for an email only if the customer has one, and the plan does not invent addresses |
| Paystack test mode can't fail a Ghana MoMo payment | Resolved in 6.2: any number but the test one is declined in test mode. Other answers (abandoned, reversed, OTP steps) are tested with recorded responses |
| Hubtel's IP allowlist and unsigned callbacks | Make Hubtel a poor first fit for local servers and for a self-serve product. Revisit when hosted on fixed addresses (Phase 8) |
| Fees and terms change | Fee schedules carry their source and date (doc 21 §5.6); this report is dated |
| Regulatory questions (payment service rules in Ghana, data protection) | We hold no funds and are not an aggregator; anything beyond that is for professional advice. No claim of compliance is made |

## 6. Recommendation

**Paystack first** (ADR-052), in test mode, for:
1. a mobile money prompt from the till;
2. "pay on your phone" with the hosted checkout, by QR;
3. Verify and signed webhooks;
4. partial refunds;
5. settlements by API.

**Hubtel: not built now.** This evaluation is the roadmap's "Hubtel evaluation report". Revisit after Phase 8 hosting (fixed outgoing addresses) if shops ask for it, and once Hubtel answers the questions in §7. The provider interface keeps the door open.

**Before any live (real-money) use**, Paystack's answers to §7 questions 1 and 2 are needed. Test-mode work (6.2–6.4) can start as soon as you have a test account.

## 7. Questions to send to the providers (you send them; I don't contact anyone)

**Paystack** (support@paystack.com, or a relationship manager):
1. May a merchant enter its secret key and webhook signing secret into point-of-sale software it uses, run by a software company on its behalf? Is there a partner or integrator programme, or a restricted key, for this?
2. Create Charge and Initialize Transaction need an email. For walk-in customers paying by mobile money at a shop counter, what should be sent when the customer has no email?
3. Is there a way to make a Ghana mobile money payment fail or time out in test mode?
4. Is Paystack Terminal (the card machine) available to Ghanaian businesses, and can a POS push payment requests to it? (This is for Phase 7.)

**Hubtel** (the account manager, or support@hubtel.com), only if you want to keep Hubtel open:
1. For Direct Receive Money at a shop counter, with the cashier and customer together, does entering the customer's number count as confirming it, or is an OTP required?
2. For software used by many businesses, each with its own Hubtel account, must every business allowlist our server addresses, or is there a partner arrangement?
3. What are the current merchant fees for mobile money and card collections, in writing?
4. Is settlement hourly for Direct Receive Money, and is there a settlements API?
