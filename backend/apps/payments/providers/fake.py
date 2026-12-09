"""The fake provider: for tests and the demo, never in production settings (step 6.1).

No money moves. What happens depends on the last digit of the customer's number:

| Last digit | What the fake provider does |
|---|---|
| 0 | Declines at once ("The customer declined.") |
| 8 | Confirms a different amount (1.00 less), to show a mismatch |
| 9 | Never answers: the payment stays waiting until it expires |
| any other | Approved PAYMENTS_FAKE_APPROVE_SECONDS after the request (5 in the demo, 0 in tests) |

Checkout links (step 6.3, the till's QR code) point at a page that does not exist: no money
moves. They are approved after the same delay, paid by MoMo, or by card when the amount's last
digit is 7 (to show a card payment).

Refunds (step 6.4): refused at once when the customer's number ends in 3; otherwise processed
PAYMENTS_FAKE_APPROVE_SECONDS after they are sent (pending until then).

Settlements: every payment the fake provider took (confirmed, or confirmed for a different
amount) is "paid out" the next day at 09:00 UTC, one settlement per day, with no fees reported.

Webhooks are signed with HMAC-SHA512 of the raw body, keyed with the account's webhook
secret, in the `X-Fake-Signature` header (like Paystack's older scheme).
"""

import hashlib
import hmac
import json
import secrets
from datetime import UTC, timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import (
    BadCredentials,
    CheckResult,
    InitiateResult,
    PaymentProvider,
    RefundResult,
    SettlementData,
    SettlementItemData,
    SignatureResult,
    WebhookData,
)

OUTCOMES = {"0": "decline", "8": "mismatch", "9": "no_answer"}
HEADER = "X-Fake-Signature"
CODE = "fake"


def sign(body: bytes, webhook_secret: str) -> str:
    return hmac.new(webhook_secret.encode(), body, hashlib.sha512).hexdigest()


class FakeProvider(PaymentProvider):
    code = CODE
    name = "Fake provider (no real money)"
    modes = ("test",)
    signature_header = HEADER
    link_methods = ("momo", "card")
    key_fields = (
        {
            "name": "secret_key",
            "label": "Secret key",
            "required": True,
            "help": "Any 8 characters.",
        },
        {
            "name": "webhook_secret",
            "label": "Webhook secret",
            "required": True,
            "help": "Any 8 characters.",
        },
    )

    def clean_credentials(self, credentials, mode):
        if not isinstance(credentials, dict):
            raise BadCredentials("Send the keys as an object.")
        clean = {}
        for name in ("secret_key", "webhook_secret"):
            value = credentials.get(name)
            if not isinstance(value, str) or len(value.strip()) < 8:
                raise BadCredentials(
                    f"{name} must be at least 8 characters.", extra={"field": name}
                )
            clean[name] = value.strip()
        return clean, "…" + clean["secret_key"][-4:]

    def check_account(self, credentials, mode):
        return True, "The fake provider accepted the keys."

    def initiate(self, attempt, credentials, *, phone, network, email=""):
        outcome = OUTCOMES.get(phone[-1:], "approve")
        if outcome == "decline":
            return InitiateResult(status="failed", message="The customer declined.")
        approve_at = timezone.now() + timedelta(seconds=settings.PAYMENTS_FAKE_APPROVE_SECONDS)
        return InitiateResult(
            status="pending",
            provider_reference="fake_" + secrets.token_hex(8),
            message="Waiting for the customer to approve on their phone.",
            data={"outcome": outcome, "approve_at": approve_at.isoformat()},
        )

    def create_link(self, attempt, credentials, *, email=""):
        approve_at = timezone.now() + timedelta(seconds=settings.PAYMENTS_FAKE_APPROVE_SECONDS)
        method = "card" if str(attempt.amount).rstrip("0").rstrip(".")[-1:] == "7" else "momo"
        return InitiateResult(
            status="pending",
            provider_reference="fake_" + secrets.token_hex(8),
            message="Waiting for the customer to pay on their phone.",
            data={
                "outcome": "approve",
                "approve_at": approve_at.isoformat(),
                "paid_with": method,
                "checkout_url": f"https://fake-checkout.invalid/pay/{attempt.reference}",
            },
        )

    def verify(self, attempt, credentials):
        data = attempt.provider_data or {}
        outcome = data.get("outcome")
        if outcome is None:
            return CheckResult(status="not_found", message="The fake provider has no record.")
        if outcome == "no_answer":
            return CheckResult(status="pending", message="The customer has not approved yet.")
        approve_at = parse_datetime(data.get("approve_at", ""))
        if approve_at and timezone.now() < approve_at:
            return CheckResult(status="pending", message="The customer has not approved yet.")
        amount = attempt.amount
        if outcome == "mismatch":
            amount = amount - Decimal("1.00")
        return CheckResult(
            status="succeeded",
            amount=amount,
            currency=attempt.currency,
            provider_reference=attempt.provider_reference,
            message="Paid (fake provider: no real money).",
            method=data.get("paid_with") or attempt.channel,
        )

    def refund(self, refund, attempt, credentials):
        if attempt.customer_phone_masked.endswith("3"):
            return RefundResult(status="failed", message="The fake provider refused the refund.")
        done_at = timezone.now() + timedelta(seconds=settings.PAYMENTS_FAKE_APPROVE_SECONDS)
        return RefundResult(
            status="pending",
            provider_refund_id="fake_r_" + secrets.token_hex(6),
            message="Refund accepted (fake provider: no real money).",
            data={"processed_at": done_at.isoformat()},
        )

    def check_refund(self, refund, credentials):
        done_at = parse_datetime((refund.provider_data or {}).get("processed_at", ""))
        if done_at is None:
            return RefundResult(status="not_found", message="The fake provider has no record.")
        if timezone.now() < done_at:
            return RefundResult(status="pending", message="Refund being processed.")
        return RefundResult(status="processed", message="Refunded (fake provider: no money).")

    def verify_signature(self, body, headers, credentials):
        given = headers.get(HEADER, "")
        if not given:
            return SignatureResult(False, "No signature.")
        if hmac.compare_digest(given, sign(body, credentials["webhook_secret"])):
            return SignatureResult(True, "Signature matches the webhook secret.")
        return SignatureResult(False, "The signature does not match.")

    def parse_webhook(self, body):
        data = json.loads(body)
        event = str(data.get("event", ""))
        says = {"charge.success": "succeeded", "charge.failed": "failed"}.get(event, "other")
        return WebhookData(
            event_id=str(data["id"]),
            event_type=event,
            reference=str((data.get("data") or {}).get("reference", "")),
            says=says,
        )

    def settlements(self, account, credentials, *, since, until):
        from collections import defaultdict
        from datetime import datetime, time

        from ..models import PaymentAttempt

        taken = PaymentAttempt.objects.filter(
            account=account,
            status__in=[PaymentAttempt.Status.SUCCEEDED, PaymentAttempt.Status.MISMATCH],
            confirmed_amount__isnull=False,
        ).order_by("requested_at")
        by_day = defaultdict(list)
        for attempt in taken:
            taken_at = attempt.verified_at or attempt.last_checked_at or attempt.requested_at
            paid_on = taken_at.date()
            settled = datetime.combine(paid_on + timedelta(days=1), time(9), UTC)
            if since <= settled.date() <= until:
                by_day[settled].append(attempt)
        result = []
        for settled, attempts in sorted(by_day.items()):
            gross = sum((a.confirmed_amount for a in attempts), Decimal(0))
            result.append(
                SettlementData(
                    settlement_id=f"fake_stl_{settled:%Y%m%d}",
                    status="success",
                    currency=attempts[0].currency,
                    gross_amount=gross,
                    net_amount=gross,
                    settled_at=settled,
                    items=[
                        SettlementItemData(
                            amount=a.confirmed_amount,
                            reference=a.reference,
                            provider_reference=a.provider_reference,
                        )
                        for a in attempts
                    ],
                )
            )
        return result
