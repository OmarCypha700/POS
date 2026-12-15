# ADR-065: Email and SMS through Brevo

**Status:** **Accepted** on 15 Dec 2026 for the channel; the proposed defaults below are the product owner's to change.
**Supersedes in part:** doc 13 D6 ("No SMS"), doc 16 and ADR-051 (no email or SMS codes) and ADR-063 ("No SMS or email alert"): the platform now has a message channel. Sign-in codes and password resets are still not sent by it; that is a separate decision.
**Builds on:** ADR-063 (provider keys), ADR-064 (shared receipts, see also doc 13 D6, now PDF).

## Decision
- **One provider: Brevo's transactional API** (email: `POST /v3/smtp/email`; SMS: `POST /v3/transactionalSMS/send`; checked against developers.brevo.com on 15 Dec 2026). Plain text only.
- **The key is the server's, from the environment** (`BREVO_API_KEY`), like `PAYMENTS_KEY`. Never in the database, the audit log, errors, or `/me`. Also `BREVO_SENDER_EMAIL` (a sender verified in Brevo), `BREVO_SENDER_NAME`, `BREVO_SMS_SENDER` (letters and digits, 11 at most), `MESSAGING_SMS_DAILY_CAP` (30 a day per business). With no key a channel is off and nothing is queued.
- **An outbox, never inline.** `messaging.OutboundMessage` is written in the transaction of the change it tells about; `manage.py send_messages` (a scheduler every minute, or `--every 60`) sends it. A slow, unreachable or refusing Brevo cannot hold up a sale or a request. A message is tried five times (1, 5, 30, 120, 360 minutes), then marked failed; a refusal (a bad address, no credit) fails at once.
- **Once per person per event:** a unique key per business, so asking twice queues once.
- **Not in a business's export:** the outbox is operational, and a moved business must not send its messages again.
- **First event:** a change to the payment account (connected, keys replaced, other change) goes by email, and by SMS to anyone with a phone, to everyone holding `payments.account.manage`. The in-app notice stays.

## Consequences and limits
- On a local server with no internet, messages wait and go when it is back (up to the five tries).
- SMS costs money per message. It is capped per business per day, and goes only to a number the person signed up with.
- The free PythonAnywhere plan may not reach api.brevo.com; the demo stays without a key.
- **Proposed defaults, the owner's to confirm** (they apply until changed): which events send (only the payment-account change), who gets them (everyone who manages the payment account), SMS on whenever a number exists (a per-business switch is not built), the sender names, the daily cap of 30.
- Not built: a per-business choice of events and channels, a delivery-status webhook from Brevo, a screen listing messages sent, templates in Brevo.
