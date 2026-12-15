"""Step 6.2, done when: a test payment succeeds and fails in Paystack's TEST mode, confirmed by
its webhook and by the server check (doc 21 §6).

These call Paystack. They run only when asked for, with a test key in backend/.env:

    ACPOS_PAYSTACK_LIVE=1 pytest -m paystack tests/test_paystack_live.py

Test mode moves no money. Paystack approves its test MTN number at once and declines any other
number. Paystack cannot send webhooks to this PC (it is not reachable from the internet), so the
webhook here is built and signed the way Paystack's documentation says, then the server check
asks the real Paystack.
"""

import hashlib
import hmac
import json
import os
import uuid

import pytest
from rest_framework.test import APIClient

from apps.payments.models import PaymentAttempt, ProviderEvent
from apps.platform_core.context import tenant_context
from conftest import PASSWORD

KEY = os.environ.get("PAYSTACK_TEST_SECRET_KEY", "")

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.paystack,
    pytest.mark.skipif(
        os.environ.get("ACPOS_PAYSTACK_LIVE") != "1" or not KEY.startswith("sk_test_"),
        reason="Calls Paystack test mode: set ACPOS_PAYSTACK_LIVE=1 and a test key in .env",
    ),
]

TEST_NUMBER = "0551234987"  # Paystack's Ghana MTN test number (Test Payments page)
TEST_EMAIL = "payments-test@example.com"  # test mode only; never sent for a real customer


@pytest.fixture
def shop(make_business):
    biz = make_business()
    resp = biz.client.post(
        "/api/v1/payment-accounts",
        {
            "provider": "paystack",
            "mode": "test",
            "credentials": {"secret_key": KEY},
            "password": PASSWORD,
        },
        format="json",
    )
    assert resp.status_code == 201, resp.json().get("code")
    biz.extra["account"] = resp.json()
    biz.extra["cashier"] = biz.add_staff("cashier", "branch", [biz.branch_id])
    return biz


def ask(biz, phone, amount="1.50"):
    resp = biz.extra["cashier"].post(
        "/api/v1/payment-attempts",
        {
            "id": str(uuid.uuid4()),
            "register": str(biz.register_id),
            "amount": amount,
            "channel": "momo",
            "network": "mtn",
            "phone": phone,
            "customer_email": TEST_EMAIL,
        },
        format="json",
    )
    assert resp.status_code == 201, resp.json()
    return resp.json()


def row(biz, attempt):
    with tenant_context(biz.tenant_id):
        return PaymentAttempt.objects.get(pk=attempt["id"])


def test_paystack_accepts_the_test_key(shop):
    resp = shop.client.post(f"/api/v1/payment-accounts/{shop.extra['account']['id']}/check")
    assert resp.json()["last_check_ok"] is True, resp.json()["last_check_message"]


def test_a_test_payment_succeeds_confirmed_by_webhook_and_server_check(shop):
    attempt = ask(shop, TEST_NUMBER)
    assert attempt["status"] == "pending", attempt["message"]
    # The webhook Paystack would send, signed as its documentation says (x-paystack-signature:
    # HMAC-SHA512 of the raw body with the secret key, used while no signing secret is set).
    body = json.dumps(
        {
            "event": "charge.success",
            "data": {"reference": attempt["reference"], "status": "success", "amount": 150},
        }
    ).encode()
    signature = hmac.new(KEY.encode(), body, hashlib.sha512).hexdigest()
    resp = APIClient().post(
        shop.extra["account"]["webhook_path"],
        body,
        content_type="application/json",
        HTTP_X_PAYSTACK_SIGNATURE=signature,
    )
    assert resp.status_code == 200
    stored = row(shop, attempt)
    # Paid only because the server's own check with Paystack agreed, for the amount asked.
    assert stored.status == "succeeded", stored.message
    assert stored.verification_source == "signed_webhook"
    assert str(stored.confirmed_amount) == "1.5000" and stored.confirmed_currency == "GHS"
    assert stored.provider_fee is not None  # as Paystack reported it; we assume no rate
    with tenant_context(shop.tenant_id):
        (event,) = ProviderEvent.objects.all()
    assert event.outcome == "processed"


def test_a_test_payment_fails_and_the_server_check_agrees(shop):
    attempt = ask(shop, "0241234500")  # any number but the test one is declined
    assert attempt["status"] == "failed"
    assert attempt["message"]
    check = shop.client.post(f"/api/v1/payment-attempts/{attempt['id']}/check").json()
    assert check["status"] == "failed"
    # What Paystack itself says about it.
    from apps.payments.providers.paystack import PaystackProvider

    result = PaystackProvider().verify(row(shop, attempt), {"secret_key": KEY})
    assert result.status == "failed"


def test_a_webhook_for_a_payment_paystack_does_not_confirm_changes_nothing(shop):
    attempt = ask(shop, "0241234500")
    body = json.dumps(
        {"event": "charge.success", "data": {"reference": attempt["reference"]}}
    ).encode()
    signature = hmac.new(KEY.encode(), body, hashlib.sha512).hexdigest()
    APIClient().post(
        shop.extra["account"]["webhook_path"],
        body,
        content_type="application/json",
        HTTP_X_PAYSTACK_SIGNATURE=signature,
    )
    assert row(shop, attempt).status == "failed"


def test_settlements_can_be_fetched_from_test_mode(shop):
    resp = shop.client.post(
        "/api/v1/payment-settlements/fetch",
        {"date_from": "2026-11-01", "date_to": "2026-12-06"},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    assert resp.json()["errors"] == []


def test_a_checkout_page_for_the_qr_code_is_made_and_waits_unpaid(shop):
    """Step 6.3: the QR code's page. Paying on it needs a phone, so only making it and the
    server check of an unpaid page are tried here."""
    resp = shop.extra["cashier"].post(
        "/api/v1/payment-attempts",
        {
            "id": str(uuid.uuid4()),
            "register": str(shop.register_id),
            "amount": "1.50",
            "channel": "link",
            "customer_email": TEST_EMAIL,
        },
        format="json",
    )
    assert resp.status_code == 201, resp.json()
    attempt = resp.json()
    assert attempt["status"] == "pending", attempt["message"]
    assert attempt["checkout_url"].startswith("https://checkout.paystack.com/")
    check = shop.client.post(f"/api/v1/payment-attempts/{attempt['id']}/check").json()
    assert check["status"] == "pending"


def test_a_test_payment_is_refunded_through_paystack(shop, django_capture_on_commit_callbacks):
    """Step 6.4: a confirmed test payment on no sale is refunded by the owner. Paystack's
    test mode decides how far it gets; whatever it says is what we show, never more."""
    attempt = ask(shop, TEST_NUMBER)
    checked = shop.client.post(f"/api/v1/payment-attempts/{attempt['id']}/check").json()
    assert checked["status"] == "succeeded", checked["message"]
    with django_capture_on_commit_callbacks(execute=True):
        resp = shop.client.post(
            f"/api/v1/payment-attempts/{attempt['id']}/refund",
            {"amount": "1.00", "reason": "Test refund"},
            format="json",
        )
    assert resp.status_code == 201, resp.json()
    refund = shop.client.get(f"/api/v1/payment-refunds/{resp.json()['id']}").json()
    print("Paystack test-mode refund:", refund["status"], "-", refund["message"])
    assert refund["status"] in ("pending", "processed", "needs_attention", "failed")
    if refund["status"] != "failed":
        assert refund["provider_refund_id"]
