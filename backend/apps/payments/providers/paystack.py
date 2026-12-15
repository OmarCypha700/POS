"""Paystack (step 6.2, ADR-052, S9 §1). Mobile money in Ghana through the Charge API.

Read from Paystack's own documentation (6 Dec 2026):
- Create Charge `POST /charge` with email, amount in pesewas, currency, our reference and
  `mobile_money: {phone, provider}`; providers mtn, atl (AT Money, Airtel), vod (Telecel). A
  MoMo charge answers `pay_offline` with `display_text`; the customer approves on their phone
  within 180 seconds.
- Initialize Transaction `POST /transaction/initialize` (step 6.3) with email, amount in
  pesewas, currency, our reference and `channels`; answers `authorization_url`, Paystack's
  checkout page, which the till shows as a QR code. Verify's `channel` says how it was paid.
- Verify `GET /transaction/verify/:reference` is the only thing that confirms a payment. Amounts
  and fees are in pesewas.
- Webhooks are sent for successes. `Paystack-Signature: t=…,v1=<key id>:<hex>` is an
  HMAC-SHA512 of `t + "." + raw body` with the webhook signing secret (whsec_…), rejected when
  `t` is more than 300 seconds away. The older `x-paystack-signature` is an HMAC-SHA512 of the
  raw body with the secret key; it is accepted only when no signing secret was entered.
- Refunds (step 6.4) `POST /refund` with the transaction (our payment reference), the amount
  in pesewas (partial allowed, never more than was paid) and our own refund reference: a
  reference used before is answered 409 and creates nothing, so a retried send refunds once.
  `GET /refund?reference=` finds it. Statuses pending, processing, needs-attention (Paystack
  needs the customer's bank account), processed, failed. Webhooks `refund.*` carry
  `transaction_reference`.
- Settlements `GET /settlement` (total_processed, total_fees, effective_amount) and
  `GET /settlement/:id/transactions`, paged by `meta.pageCount`.

Keys never appear in logs, messages or anything returned. Live mode stays refused by
services.py (PAYMENTS_LIVE_ALLOWED) until Paystack answers S9 §7.
"""

import hashlib
import hmac
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC
from decimal import Decimal

from django.conf import settings
from django.utils.dateparse import parse_datetime

from apps.platform_core.money import minor_units

from . import (
    BadCredentials,
    CheckResult,
    InitiateResult,
    PaymentProvider,
    ProviderUnavailable,
    RefundResult,
    SettlementData,
    SettlementItemData,
    SignatureResult,
    WebhookData,
)

CODE = "paystack"
BASE_URL = "https://api.paystack.co"
TIMEOUT_SECONDS = 20
SIGNATURE_TOLERANCE = 300
NEW_HEADER = "Paystack-Signature"
OLD_HEADER = "X-Paystack-Signature"
NETWORK_CODES = {"mtn": "mtn", "telecel": "vod", "airteltigo": "atl"}
# Checkout-page channels we offer, and Verify's `channel` in our names.
LINK_CHANNELS = {"momo": "mobile_money", "card": "card"}
PAID_WITH = {"mobile_money": "momo", "card": "card"}
KEY_PREFIX = {"test": "sk_test_", "live": "sk_live_"}
# Paystack's transaction statuses (S9): success confirms; failed and reversed do not; the rest
# are still open, so the scheduled checks keep asking until the 24-hour window ends.
FAILED = ("failed", "reversed")
MAX_PAGES = 50


def _send(method, path, secret_key, *, body=None, params=None):
    """(HTTP status, parsed JSON or None). Raises ProviderUnavailable when Paystack cannot be
    reached. Tests replace this function with recorded answers."""
    url = BASE_URL + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(  # noqa: S310  (BASE_URL is a fixed https address)
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {secret_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "acpos-payments/1",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as err:
        status, raw = err.code, err.read()
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise ProviderUnavailable(
            f"Paystack could not be reached ({type(err).__name__})."
        ) from None
    try:
        parsed = json.loads(raw or b"null")
    except ValueError:
        parsed = None
    return status, parsed


def _message(payload, fallback):
    if isinstance(payload, dict) and payload.get("message"):
        return str(payload["message"])[:200]
    return fallback


def _money(value, currency):
    """Pesewas (an integer from Paystack) as a Decimal amount."""
    if value is None:
        return None
    return Decimal(int(value)).scaleb(-minor_units(currency))


def _minor(amount, currency):
    return int(amount.scaleb(minor_units(currency)))


REFUND_STATES = {
    "pending": "pending",
    "processing": "pending",
    "needs-attention": "needs_attention",
    "processed": "processed",
    "failed": "failed",
}


def _refund_result(data, fallback):
    state = str(data.get("status") or "")
    return RefundResult(
        status=REFUND_STATES.get(state, "pending"),
        provider_refund_id=str(data.get("id") or ""),
        message=str(data.get("reason") or fallback or state)[:200],
        data={"refund_status": state, "expected_at": str(data.get("expected_at") or "")},
    )


def _header(headers, name):
    getter = getattr(headers, "get", None)
    value = getter(name) if getter else None
    if value is None:  # a plain dict in tests: look the name up without case
        lowered = {str(k).lower(): v for k, v in dict(headers).items()}
        value = lowered.get(name.lower())
    return value or ""


class PaystackProvider(PaymentProvider):
    code = CODE
    name = "Paystack"
    modes = ("test", "live")
    channels = {"momo": tuple(NETWORK_CODES)}
    signature_header = NEW_HEADER
    needs_email = True  # Create Charge requires one (S9 §1); we never invent it
    link_methods = tuple(LINK_CHANNELS)
    key_fields = (
        {
            "name": "secret_key",
            "label": "Secret key",
            "required": True,
            "help": "Paystack dashboard, Settings, API Keys & Webhooks. Test keys start with "
            "sk_test_, live keys with sk_live_.",
        },
        {
            "name": "webhook_secret",
            "label": "Webhook signing secret",
            "required": False,
            "help": "Optional. Starts with whsec_. Without it, webhooks are checked with the "
            "secret key (Paystack's older signature).",
        },
    )

    # ------------------------------------------------------------ keys

    def clean_credentials(self, credentials, mode):
        if not isinstance(credentials, dict):
            raise BadCredentials("Send the keys as an object.")
        secret = credentials.get("secret_key")
        prefix = KEY_PREFIX.get(mode, "sk_")
        if not isinstance(secret, str) or not secret.strip().startswith(prefix):
            raise BadCredentials(
                f"Enter the {mode} secret key from your Paystack dashboard; it starts with "
                f"{prefix}.",
                extra={"field": "secret_key"},
            )
        clean = {"secret_key": secret.strip()}
        webhook_secret = credentials.get("webhook_secret") or ""
        if webhook_secret:
            if not isinstance(webhook_secret, str) or not webhook_secret.strip().startswith(
                "whsec_"
            ):
                raise BadCredentials(
                    "The webhook signing secret starts with whsec_ (Paystack dashboard, "
                    "Developers, API configuration). Leave it empty if you have none yet.",
                    extra={"field": "webhook_secret"},
                )
            clean["webhook_secret"] = webhook_secret.strip()
        return clean, f"{prefix}…{clean['secret_key'][-4:]}"

    def server_credentials(self):
        """PAYSTACK_SECRET_KEY (and optionally PAYSTACK_WEBHOOK_SECRET) from the environment.
        The mode is read from the key's prefix."""
        secret = (getattr(settings, "PAYSTACK_SECRET_KEY", "") or "").strip()
        mode = next((m for m, prefix in KEY_PREFIX.items() if secret.startswith(prefix)), None)
        if mode is None:
            return None
        creds = {"secret_key": secret}
        webhook_secret = (getattr(settings, "PAYSTACK_WEBHOOK_SECRET", "") or "").strip()
        if webhook_secret.startswith("whsec_"):
            creds["webhook_secret"] = webhook_secret
        return creds, mode

    def check_account(self, credentials, mode):
        status, payload = _send("GET", "/balance", credentials["secret_key"])
        if status == 200 and isinstance(payload, dict) and payload.get("status") is True:
            return True, "Paystack accepted the secret key."
        if status == 401:
            return False, "Paystack refused the secret key."
        if status >= 500:
            raise ProviderUnavailable(f"Paystack answered {status}.")
        return False, _message(payload, f"Paystack answered {status}.")

    # ------------------------------------------------------------ paying

    def initiate(self, attempt, credentials, *, phone, network, email=""):
        body = {
            "email": email,
            "amount": str(_minor(attempt.amount, attempt.currency)),
            "currency": attempt.currency,
            "reference": attempt.reference,
            "mobile_money": {"phone": phone, "provider": NETWORK_CODES[network]},
            "metadata": {"payment_attempt": str(attempt.pk)},
        }
        status, payload = _send("POST", "/charge", credentials["secret_key"], body=body)
        if status >= 500 or status == 429:
            # It may or may not have reached Paystack: the server check finds out.
            raise ProviderUnavailable(f"Paystack answered {status}.")
        data = (payload or {}).get("data") or {} if isinstance(payload, dict) else {}
        if status != 200 or not isinstance(payload, dict) or payload.get("status") is not True:
            # A decline comes back as 400 with the reason in data.message (seen in test mode:
            # any number but Paystack's test number is declined).
            reason = data.get("message") or data.get("gateway_response")
            return InitiateResult(
                status="failed",
                message=str(reason or _message(payload, "Paystack refused the payment."))[:200],
                data={
                    "charge_status": str(data.get("status", "")),
                    "code": str(
                        (payload or {}).get("code", "") if isinstance(payload, dict) else ""
                    ),
                },
            )
        charge_status = str(data.get("status", ""))
        kept = {"charge_status": charge_status}
        if charge_status in ("pay_offline", "pending", "success", "processing", "ongoing"):
            return InitiateResult(
                status="pending",
                message=str(
                    data.get("display_text")
                    or "Waiting for the customer to approve on their phone."
                )[:200],
                data=kept,
            )
        if charge_status == "failed":
            return InitiateResult(
                status="failed",
                message=str(
                    data.get("message") or data.get("gateway_response") or "Paystack declined."
                )[:200],
                data=kept,
            )
        # send_otp and other steps need the customer to type something at the till, which
        # step 6.3's screens do not offer yet. The charge then times out at Paystack.
        return InitiateResult(
            status="failed",
            message=f"Paystack asked for a step the till does not support yet ({charge_status}).",
            data=kept,
        )

    def create_link(self, attempt, credentials, *, email=""):
        body = {
            "email": email,
            "amount": str(_minor(attempt.amount, attempt.currency)),
            "currency": attempt.currency,
            "reference": attempt.reference,
            "channels": list(LINK_CHANNELS.values()),
            "metadata": json.dumps({"payment_attempt": str(attempt.pk)}),
        }
        status, payload = _send(
            "POST", "/transaction/initialize", credentials["secret_key"], body=body
        )
        if status >= 500 or status == 429:
            raise ProviderUnavailable(f"Paystack answered {status}.")
        data = (payload or {}).get("data") or {} if isinstance(payload, dict) else {}
        url = str(data.get("authorization_url") or "")
        ok = status == 200 and isinstance(payload, dict) and payload.get("status") is True
        if not ok or not url.startswith("https://"):
            return InitiateResult(
                status="failed",
                message=_message(payload, "Paystack did not make a checkout page."),
            )
        return InitiateResult(
            status="pending",
            message="Waiting for the customer to pay on their phone.",
            data={"checkout_url": url},
        )

    def verify(self, attempt, credentials):
        reference = urllib.parse.quote(attempt.reference, safe="")
        status, payload = _send(
            "GET", f"/transaction/verify/{reference}", credentials["secret_key"]
        )
        if status in (400, 404) and isinstance(payload, dict) and payload.get("status") is False:
            return CheckResult(
                status="not_found", message=_message(payload, "Paystack has no such payment.")
            )
        if status != 200 or not isinstance(payload, dict) or payload.get("status") is not True:
            raise ProviderUnavailable(f"Paystack answered {status}.")
        data = payload.get("data") or {}
        state = str(data.get("status", ""))
        message = str(data.get("gateway_response") or data.get("message") or state)[:200]
        if state == "success":
            currency = str(data.get("currency") or "")
            return CheckResult(
                status="succeeded",
                amount=_money(data.get("amount"), currency or attempt.currency),
                currency=currency,
                fee=_money(data.get("fees"), currency or attempt.currency),
                provider_reference=str(data.get("id") or ""),
                message=message,
                method=PAID_WITH.get(str(data.get("channel") or ""), ""),
            )
        if state in FAILED:
            return CheckResult(
                status="failed",
                provider_reference=str(data.get("id") or ""),
                message=str(data.get("message") or data.get("gateway_response") or state)[:200],
            )
        return CheckResult(status="pending", message=message)

    # ------------------------------------------------------------ refunds (step 6.4)

    def refund(self, refund, attempt, credentials):
        body = {
            "transaction": attempt.reference,
            "amount": _minor(refund.amount, refund.currency),
            "currency": refund.currency,
            "reference": refund.reference,
            "merchant_note": refund.reason[:200],
        }
        status, payload = _send("POST", "/refund", credentials["secret_key"], body=body)
        if status == 409:
            # Already sent with this reference (a retry after a lost answer): ask where it is.
            return self.check_refund(refund, credentials)
        if status >= 500 or status == 429:
            raise ProviderUnavailable(f"Paystack answered {status}.")
        if status == 200 and isinstance(payload, dict) and payload.get("status") is True:
            return _refund_result(payload.get("data") or {}, "Paystack accepted the refund.")
        return RefundResult(
            status="failed",
            message=_message(payload, f"Paystack refused the refund ({status})."),
        )

    def check_refund(self, refund, credentials):
        status, payload = _send(
            "GET", "/refund", credentials["secret_key"], params={"reference": refund.reference}
        )
        if status != 200 or not isinstance(payload, dict) or payload.get("status") is not True:
            raise ProviderUnavailable(f"Paystack answered {status}.")
        found = payload.get("data") or []
        if isinstance(found, dict):
            found = [found]
        if not found:
            return RefundResult(status="not_found", message="Paystack has no such refund yet.")
        return _refund_result(found[0], "")

    # ------------------------------------------------------------ webhooks

    def signature_value(self, headers):
        return _header(headers, NEW_HEADER) or _header(headers, OLD_HEADER)

    def verify_signature(self, body, headers, credentials, *, now=None):
        new = _header(headers, NEW_HEADER)
        webhook_secret = credentials.get("webhook_secret")
        if webhook_secret:
            if not new:
                return SignatureResult(False, "No Paystack-Signature header.")
            return _check_new(body, new, webhook_secret, now or time.time())
        old = _header(headers, OLD_HEADER)
        if not old:
            return SignatureResult(False, "No signature.")
        expected = hmac.new(credentials["secret_key"].encode(), body, hashlib.sha512).hexdigest()
        if hmac.compare_digest(old.strip().lower(), expected):
            return SignatureResult(True, "x-paystack-signature matches the secret key.")
        return SignatureResult(False, "The signature does not match.")

    def parse_webhook(self, body):
        data = json.loads(body)
        event = str(data["event"])
        inner = data.get("data") or {}
        if event.startswith("refund."):
            # A refund changed (step 6.4): only prompts the server to check our refunds of
            # that payment. Sent again with the same state, it is a duplicate.
            return WebhookData(
                event_id=(
                    f"{event}:{inner.get('transaction_reference', '')}:"
                    f"{inner.get('refund_reference') or ''}:{inner.get('status', '')}"
                ),
                event_type=event,
                reference=str(inner.get("transaction_reference") or ""),
                says="refund",
                kind="refund",
            )
        says = {"charge.success": "succeeded"}.get(event, "other")
        # Paystack events carry no id of their own: the event and the transaction make one, so
        # a resent event is stored as a duplicate.
        return WebhookData(
            event_id=f"{event}:{inner.get('id', '')}:{inner.get('reference', '')}",
            event_type=event,
            reference=str(inner.get("reference", "")),
            says=says,
        )

    # ------------------------------------------------------------ settlements

    def settlements(self, account, credentials, *, since, until):
        key = credentials["secret_key"]
        params = {
            "from": f"{since.isoformat()}T00:00:00.000Z",
            "to": f"{until.isoformat()}T23:59:59.000Z",
            "perPage": 100,
        }
        result = []
        for found in _pages(key, "/settlement", params):
            currency = str(found.get("currency") or "GHS")
            settled_at = parse_datetime(str(found.get("settlement_date") or ""))
            if settled_at is not None and settled_at.tzinfo is None:
                settled_at = settled_at.replace(tzinfo=UTC)
            fees = found.get("total_fees")
            result.append(
                SettlementData(
                    settlement_id=str(found["id"]),
                    status=str(found.get("status") or ""),
                    currency=currency,
                    gross_amount=_money(found.get("total_processed") or 0, currency),
                    fees=_money(fees, currency),
                    net_amount=_money(
                        found.get("effective_amount", found.get("total_amount")) or 0, currency
                    ),
                    settled_at=settled_at,
                    items=[
                        SettlementItemData(
                            amount=_money(t.get("amount") or 0, currency),
                            reference=str(t.get("reference") or ""),
                            provider_reference=str(t.get("id") or ""),
                            fee=_money(t.get("fees"), currency),
                        )
                        for t in _pages(
                            key, f"/settlement/{found['id']}/transactions", {"perPage": 100}
                        )
                    ],
                )
            )
        return result


def _pages(secret_key, path, params):
    page, count = 1, 1
    while page <= count and page <= MAX_PAGES:
        status, payload = _send("GET", path, secret_key, params={**params, "page": page})
        if status != 200 or not isinstance(payload, dict) or payload.get("status") is not True:
            raise ProviderUnavailable(_message(payload, f"Paystack answered {status}."))
        yield from payload.get("data") or []
        count = int((payload.get("meta") or {}).get("pageCount") or 1)
        page += 1


def _check_new(body, header, secret, now):
    stamp, signatures = None, []
    for part in header.split(","):
        name, _, value = part.strip().partition("=")
        if name == "t":
            if stamp is not None or not value.isdigit():
                return SignatureResult(False, "The signature header is malformed.")
            stamp = int(value)
        elif name == "v1":
            _, _, hex_value = value.partition(":")
            signatures.append(hex_value.strip().lower())
    if stamp is None or not signatures:
        return SignatureResult(False, "The signature header is malformed.")
    if abs(now - stamp) > SIGNATURE_TOLERANCE:
        return SignatureResult(False, "The signature is more than 5 minutes old or ahead.")
    expected = hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha512).hexdigest()
    if any(hmac.compare_digest(s, expected) for s in signatures):
        return SignatureResult(True, "Paystack-Signature matches the webhook signing secret.")
    return SignatureResult(False, "The signature does not match.")


def sign_new(body: bytes, secret: str, stamp: int, key_id="whk_test") -> str:
    """A Paystack-Signature header value, for tests."""
    digest = hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha512).hexdigest()
    return f"t={stamp},v1={key_id}:{digest}"
