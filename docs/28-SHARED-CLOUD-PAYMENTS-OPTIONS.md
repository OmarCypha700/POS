# 28. Taking real payments on a shared cloud: options

**Status:** Options for the product owner to decide. Written 15 Dec 2026. Since then (same day) the owner chose to bring back per-business keys, hardened (ADR-063), so a business on a shared cloud can take payments into its own account. The options below still matter for where the keys are held and for the risk of one `PAYMENTS_KEY` protecting every business on a shared server.

## The problem
For a few hours on 15 Dec 2026 the payment provider's secret key was a backend environment variable only. That is the safest place for it, but it means **one key per server**. On a dedicated or local server that is exactly right: one business, one Paystack account. On a **shared cloud** (ADR-060) several businesses use one server, so with one live key every business's customers would pay into **the same Paystack account**. That is wrong for money that belongs to different shops.

Test keys are fine on a shared server: no real money moves.

## What the PRD already says
- A **dedicated installation is the standard offering for Business POS** (ADR-055, ADR-060), and money goes to the business, never through us (PRD §7.7, decision D6-2).
- The shared cloud is where new clients start quickly (ADR-060).

So the real question is what a shop on the shared cloud can do about card and mobile-money payments, and how soon.

## Options

### A. No live provider payments on the shared cloud; live payments need a dedicated server (recommended now)
- On the shared cloud the payment account works in test mode only. Shops still take cash, and record mobile money and card as "recorded" tenders (starred on receipts, as today).
- A shop that wants verified provider payments moves to a dedicated server, which has its own key. The move tools (Phase 9) already carry the business across.
- **Safeguard to add:** the server refuses to start with a live key when `DEPLOYMENT_MODE` is `shared`. Today only the rule "do not do this" stops it.
- **Cost:** none to build beyond the safeguard. **Downside:** shared-cloud shops do not get verified provider payments until they move.
- **Money and liability:** unchanged. Each shop's own provider account on its own server.

### B. One platform account with a Paystack subaccount per business
- We hold one Paystack account and one key. Each business gets a Paystack **subaccount** (settling to its own bank or mobile-money wallet). Payments are made with that subaccount so Paystack settles to the shop.
- **Good:** real money works on the shared cloud with one key. The shop gets its own settlement.
- **Bad:** we become the **merchant of record** on the platform account. Chargebacks, fraud, Paystack's terms and any regulatory duty for handling other people's money fall on us. This conflicts with "no funds through us" (D6-2) and may mean extra approvals. We would also need the key to be safe on a server that holds many shops' data.
- **Needs:** Paystack's confirmation that subaccounts or split payments are allowed for a POS vendor, the fee model, and legal advice. **I have not verified what Paystack offers here.**
- **Build:** moderate. A subaccount code per business, set by the operator (never by a page), added to each charge; reconciliation changes because settlements arrive per subaccount.

### C. Each business's own key, held by the operator outside the database
- The business keeps its own Paystack account, but its key is entered by **you, the operator**, into a secret store or environment (not into the app), and the server looks it up per business.
- **Good:** merchant-owned settlement, as the PRD wants. Works on shared servers.
- **Bad:** you now hold every shop's secret key. A breach of the server or the secret store exposes all of them, and onboarding needs a careful manual step per shop. It is the case ADR-063 set out to avoid, just moved to your side.
- **Build:** moderate. A per-business key lookup, a rotation process, and strict access control around the store.
- Only reasonable with a proper secrets manager, restricted staff access and an audit trail on every read.

### D. A "connect" or OAuth-style link from the provider
- The shop authorises our platform through the provider, so we never see its secret key. We would hold a limited token that can take payments for that shop.
- **Good:** the safest model if it exists, and fits the PRD.
- **Unknown:** **I have not confirmed that Paystack offers this for third-party software.** Doc 21 and spike S9 already list this as a question for Paystack.
- **Build:** moderate to large, depending on what the provider gives.

### E. Another provider with a platform or connect model
- Same idea as D with a different provider (Hubtel was named in ADR-052). Worth asking only if Paystack answers no to D.

## Comparison

| | Money goes to | Who holds secrets | Works on shared cloud | Effort | Main risk |
| --- | --- | --- | --- | --- | --- |
| **A** Dedicated for live | Shop's own account | Each server | Test only | Small | Shared-cloud shops wait |
| **B** Subaccounts | Shop's bank, through our account | Us (one key) | Yes | Medium | We are merchant of record |
| **C** Operator-held keys | Shop's own account | Us (many keys) | Yes | Medium | One breach exposes every shop |
| **D** Provider connect | Shop's own account | Provider | Yes | Medium to large | May not exist |

## Recommendation
1. **Do A now.** Add the safeguard so a shared server refuses a live key, and say plainly in the product that verified provider payments need a dedicated server.
2. **Ask Paystack these questions, in writing, before choosing anything else:**
   - Do you offer a connect or OAuth model for software that takes payments for many merchants, so we never hold their secret keys?
   - If not, may a POS vendor use subaccounts or split payments, and do we then count as the merchant of record, with what duties?
   - What are the terms on a vendor holding or entering merchants' keys (the open question S9 §7 already lists)?
3. **If the answer is D, build D.** If it is only B, bring it back to you as a business decision, because it changes who is responsible for the money. **I would not choose C** except as a short-term step, with a secrets manager, for a small number of known shops.

## What would change in the code for each option
- **A:** a startup check in the production and shared settings; a line in the Payment account page for shared servers. About a day.
- **B and C:** a per-business payment destination or key on the server side, never settable from a page and never returned by the API; the provider adapters take it per call. Several days, plus the security work around it.
- **D:** depends on the provider's flow; the account record would hold a provider token and its mode, kept outside the database.

## Decision needed
Choose A for now, and say whether to start the written questions to Paystack. If you agree, I'll add the shared-server safeguard and record the decision as an ADR.
