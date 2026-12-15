# ADR-063: Each business's payment-provider keys, hardened

**Status:** **Accepted** by the product owner on 15 Dec 2026. It amends ADR-052 and doc 21 §5.2.

## How we got here
1. Doc 21 let the owner type the provider's secret key into the app, kept encrypted per business. That is what lets many businesses share one server and each be paid into its own provider account.
2. On 15 Dec 2026 the owner asked for the key to be removed from the app and held only as a server environment variable, because this is real money.
3. That works for one business per server but not for the shared cloud (all businesses would pay into one account; see doc 28). The owner then asked for **the per-business design back, with every weakness found in it closed**. This ADR records that design. The environment-variable path is kept only for servers that hold one business.

## The decision
Each business keeps its own provider keys, entered by its owner. The ways that went wrong are closed:

| Weakness | What closes it |
|---|---|
| A manager (or a custom role) could be given the power to enter keys | `payments.account.manage` is held by the owner role only and **cannot be added to any other role** (`owner_only_permission`). |
| Anyone at an unlocked owner screen could enter or swap the keys | The **owner's password is asked again** to connect an account or replace its keys. A wrong password is counted like a wrong sign-in: ten in a row pause the account. The check commits outside the request transaction, so a failed attempt is still counted. |
| Guessing the password through this door | The create and replace calls are **rate limited** (`payment_account`, 10 an hour). |
| The keys decrypted with the server's general secret | A hosted server **refuses to start without its own `PAYMENTS_KEY`** (at least 32 characters, different from `SECRET_KEY` and `MFA_KEY`). Only a development or local server may fall back to a derived key. |
| A swapped key went unnoticed | Every connect, replace, turn-on or turn-off is in the audit log (never with the key), and **every owner sees a notice for a week** with who did it. Read from the audit log, so a change made with a stolen session still reaches the real owner. |
| A live key from a stolen password | Live mode stays off until `PAYMENTS_LIVE_ALLOWED`, and a live key is taken **only from an owner with two-step sign-in on**. That rule switches on by itself when two-step (paused on 6 Dec 2026) is turned back on. |
| Keys readable after saving | Unchanged: encrypted, **write-only**, never returned, logged, exported or sent to a till. The API shows only a hint such as `…a1b2`. |
| The key leaking through where it is typed | The field is a password input with autocomplete off. The page tells the owner to use a **restricted key** where the provider offers one, and not to send it by message or screenshot. |

## The server's own key, where there is only one business
On a **dedicated or local** server (`DEPLOYMENT_MODE` other than `shared`) the owner may tick "Use this server's own key" instead of typing one. The key is `PAYSTACK_SECRET_KEY` (and optionally `PAYSTACK_WEBHOOK_SECRET`) in the server's environment; the mode follows its prefix. The password is still asked. Nothing is stored, and the account is marked `key_source = server`.

- A **shared server never uses it** (`server_key_not_allowed`). An account that used it and is moved to a shared server stops (`provider_not_configured`).
- An account recorded as test never uses a live server key, or the reverse (`provider_mode_changed`).
- The account's keys cannot be typed over while it uses the server's key (`server_key_in_use`).
- A moved account arrives switched off with no keys, as before; the new system decides how it gets its keys.

## What this does not do (stated plainly)
- **Alert by email and SMS: added by ADR-065** (15 Dec 2026). A change to the payment account is emailed, and texted where there is a number, to everyone who manages it, when the server has a Brevo key. The in-app notice (one week, every owner) stays.
- **A key typed into a page is still a secret in a browser.** The controls above make it much harder to steal or swap, not impossible. The strongest option remains a key the app never sees: a dedicated server's own key, or a provider connect flow if Paystack offers one (doc 28).
- **One `PAYMENTS_KEY` protects every business on a shared server.** A compromise of the server and that key reaches all of them. This is the reason to give businesses that take real money a dedicated stack (doc 28, ADR-055).
- **Rotating `PAYMENTS_KEY`** means owners enter their keys again; there is no re-encryption tool yet.

## Where the keys and settings go
- Hosted servers: `PAYMENTS_KEY` in the server environment (the hosting bundle already generates one per customer). Never in the repository.
- A dedicated or local server's own provider key: `PAYSTACK_SECRET_KEY` in the same place. See `backend/.env.example`.
- If a key is ever exposed, roll it in the provider's dashboard at once, then replace it here.
