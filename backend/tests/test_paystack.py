"""Step 6.2 (doc 21 §5, ADR-052): the Paystack adapter, test mode.

These tests never reach Paystack: `paystack._send` is replaced by a stand-in that answers in the
shapes Paystack's test mode returned on 6 Dec 2026 (see test_paystack_live.py for the opt-in
tests that call it). Keys here are made up.
"""

import json
import logging
import time
import uuid
from decimal import Decimal as D

import pytest
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.payments.models import PaymentAttempt, ProviderEvent
from apps.payments.providers import paystack
from apps.platform_core.context import tenant_context
from conftest import PASSWORD

pytestmark = pytest.mark.django_db

SECRET = "sk_test_MADEUPKEYFORTESTS0000000000001234"
WHSEC = "whsec_MADEUPSIGNINGSECRET0000005678"
EMAIL = "customer@example.com"


class FakePaystack:
    """Answers like Paystack's test mode: the test MTN number is approved at once, any other
    number is declined with HTTP 400."""

    TEST_NUMBER = "0551234987"

    def __init__(self):
        self.calls = []
        self.transactions = {}  # reference -> verify data
        self.next_charge = None  # (status, payload) to answer the next charge with
        self.next_initialize = None  # likewise for the next checkout page
        self.next_refund = None  # likewise for the next refund
        self.refunds = {}  # our refund reference -> Paystack's refund
        self.balance_status = 200
        self.settlement_pages = []
        self.settlement_items = {}

    def __call__(self, method, path, secret_key, *, body=None, params=None):
        self.calls.append(
            {"method": method, "path": path, "key": secret_key, "body": body, "params": params}
        )
        if path == "/balance":
            if self.balance_status == 401:
                return 401, {"status": False, "message": "Invalid key"}
            return 200, {"status": True, "data": [{"currency": "GHS", "balance": 0}]}
        if path == "/charge":
            return self._charge(body)
        if path == "/refund" and method == "POST":
            if self.next_refund is not None:
                answer, self.next_refund = self.next_refund, None
                return answer
            if body["reference"] in self.refunds:
                return 409, {
                    "status": False,
                    "message": f"A refund with reference {body['reference']} already exists",
                }
            self.refunds[body["reference"]] = {
                "id": 3018284 + len(self.refunds),
                "status": "pending",
                "reference": body["reference"],
                "amount": body["amount"],
                "currency": body["currency"],
            }
            return 200, {
                "status": True,
                "message": "Refund has been queued for processing",
                "data": self.refunds[body["reference"]],
            }
        if path == "/refund" and method == "GET":
            found = self.refunds.get(params["reference"])
            return 200, {
                "status": True,
                "message": "Refunds retrieved",
                "data": [found] if found else [],
            }
        if path == "/transaction/initialize":
            if self.next_initialize is not None:
                answer, self.next_initialize = self.next_initialize, None
                return answer
            code = f"ac{len(self.calls)}x"
            self.transactions[body["reference"]] = {
                "id": 7000000001,
                "status": "abandoned",  # opened, not paid yet
                "reference": body["reference"],
                "amount": int(body["amount"]),
                "currency": body["currency"],
                "fees": None,
                "gateway_response": "The transaction was not completed",
            }
            return 200, {
                "status": True,
                "message": "Authorization URL created",
                "data": {
                    "authorization_url": f"https://checkout.paystack.com/{code}",
                    "access_code": code,
                    "reference": body["reference"],
                },
            }
        if path.startswith("/transaction/verify/"):
            ref = path.rsplit("/", 1)[1]
            data = self.transactions.get(ref)
            if data is None:
                return 400, {
                    "status": False,
                    "message": "Transaction reference not found.",
                    "code": "transaction_not_found",
                }
            return 200, {"status": True, "message": "Verification successful", "data": data}
        if path == "/settlement":
            page = params["page"]
            found = self.settlement_pages[page - 1] if self.settlement_pages else []
            return 200, {
                "status": True,
                "data": found,
                "meta": {"page": page, "pageCount": len(self.settlement_pages)},
            }
        if path.startswith("/settlement/") and path.endswith("/transactions"):
            sid = path.split("/")[2]
            return 200, {
                "status": True,
                "data": self.settlement_items.get(sid, []),
                "meta": {"page": 1, "pageCount": 1},
            }
        raise AssertionError(f"unexpected call {method} {path}")

    def _charge(self, body):
        if self.next_charge is not None:
            answer, self.next_charge = self.next_charge, None
            return answer
        ref, amount = body["reference"], int(body["amount"])
        if body["mobile_money"]["phone"] == self.TEST_NUMBER:
            data = {
                "id": 6834567545,
                "status": "success",
                "reference": ref,
                "amount": amount,
                "currency": body["currency"],
                "fees": 3,
                "gateway_response": "Approved",
                "channel": "mobile_money",
            }
            self.transactions[ref] = data
            return 200, {"status": True, "message": "Charge attempted", "data": data}
        reason = (
            "Declined. Please use the test mobile money number since you are doing a "
            "test transaction."
        )
        self.transactions[ref] = {
            "id": 6834567595,
            "status": "failed",
            "reference": ref,
            "amount": amount,
            "currency": body["currency"],
            "fees": None,
            "gateway_response": reason,
        }
        return 400, {
            "status": False,
            "message": "Charge attempted",
            "code": "unprocessed_transaction",
            "data": {"reference": ref, "status": "failed", "message": reason},
        }


@pytest.fixture
def ps(monkeypatch):
    fake = FakePaystack()
    monkeypatch.setattr(paystack, "_send", fake)
    return fake


def connect(biz, **credentials):
    return biz.client.post(
        "/api/v1/payment-accounts",
        {
            "provider": "paystack",
            "mode": "test",
            "display_name": "Paystack test",
            "credentials": credentials or {"secret_key": SECRET},
            "password": PASSWORD,
        },
        format="json",
    )


@pytest.fixture
def shop(make_business, ps):
    biz = make_business()
    resp = connect(biz)
    assert resp.status_code == 201, resp.json()
    biz.extra["account"] = resp.json()
    biz.extra["cashier"] = biz.add_staff("cashier", "branch", [biz.branch_id])
    return biz


def ask(
    biz, phone=FakePaystack.TEST_NUMBER, email=EMAIL, network="mtn", amount="46.00", expect=201
):
    body = {
        "id": str(uuid.uuid4()),
        "register": str(biz.register_id),
        "amount": amount,
        "channel": "momo",
        "network": network,
        "phone": phone,
    }
    if email is not None:
        body["customer_email"] = email
    resp = biz.extra["cashier"].post("/api/v1/payment-attempts", body, format="json")
    assert resp.status_code == expect, resp.json()
    return resp.json()


def check(biz, attempt):
    resp = biz.client.post(f"/api/v1/payment-attempts/{attempt['id']}/check")
    assert resp.status_code == 200, resp.json()
    return resp.json()


def row(biz, attempt):
    with tenant_context(biz.tenant_id):
        return PaymentAttempt.objects.get(pk=attempt["id"])


# ---------------------------------------------------------------- keys


def test_only_a_test_secret_key_is_taken_in_test_mode(make_business, ps):
    biz = make_business()
    live_key = connect(biz, secret_key="sk_live_" + "x" * 30)
    assert live_key.status_code == 400 and live_key.json()["field"] == "secret_key"
    bad_whsec = connect(biz, secret_key=SECRET, webhook_secret="not-a-signing-secret")
    assert bad_whsec.json()["field"] == "webhook_secret"
    ok = connect(biz, secret_key=SECRET, webhook_secret=WHSEC)
    assert ok.status_code == 201, ok.json()
    assert ok.json()["credentials_hint"] == "sk_test_…1234"
    # Live mode stays off until Paystack answers S9 §7, whatever key is sent.
    live = biz.client.post(
        "/api/v1/payment-accounts",
        {
            "provider": "paystack",
            "mode": "live",
            "credentials": {"secret_key": "sk_live_x"},
            "password": PASSWORD,
        },
        format="json",
    )
    assert live.json()["code"] == "live_payments_off"


def test_checking_the_account_asks_paystack_with_the_key(shop, ps):
    account = shop.extra["account"]["id"]
    resp = shop.client.post(f"/api/v1/payment-accounts/{account}/check")
    assert resp.json()["last_check_ok"] is True
    assert ps.calls[-1]["path"] == "/balance" and ps.calls[-1]["key"] == SECRET
    ps.balance_status = 401
    resp = shop.client.post(f"/api/v1/payment-accounts/{account}/check")
    assert resp.json()["last_check_ok"] is False
    assert resp.json()["last_check_message"] == "Paystack refused the secret key."


# ---------------------------------------------------------------- paying


def test_paystack_needs_the_customers_email_and_none_is_made_up(shop, ps):
    resp = ask(shop, email=None, expect=400)
    assert resp["code"] == "email_required" and resp["field"] == "customer_email"
    assert not [c for c in ps.calls if c["path"] == "/charge"]
    with tenant_context(shop.tenant_id):
        assert not PaymentAttempt.objects.exists()


def test_a_test_payment_succeeds_only_when_the_server_check_agrees(shop, ps):
    attempt = ask(shop, network="mtn")
    (charge,) = [c for c in ps.calls if c["path"] == "/charge"]
    assert charge["body"]["amount"] == "4600"  # pesewas
    assert charge["body"]["currency"] == "GHS"
    assert charge["body"]["reference"] == attempt["reference"]
    assert charge["body"]["mobile_money"] == {"phone": "0551234987", "provider": "mtn"}
    assert charge["body"]["email"] == EMAIL
    # Paystack said "success" to the charge, but only the server check decides.
    assert attempt["status"] == "pending"
    checked = check(shop, attempt)
    assert checked["status"] == "succeeded"
    stored = row(shop, attempt)
    assert stored.confirmed_amount == D("46") and stored.provider_fee == D("0.03")
    assert stored.provider_reference == "6834567545"
    assert stored.verification_source == "server_check"


def test_a_declined_test_payment_fails_with_paystacks_reason(shop, ps):
    attempt = ask(shop, phone="0241234500", network="telecel")
    (charge,) = [c for c in ps.calls if c["path"] == "/charge"]
    assert charge["body"]["mobile_money"]["provider"] == "vod"
    assert attempt["status"] == "failed"
    assert attempt["message"].startswith("Declined. Please use the test mobile money number")
    assert row(shop, attempt).provider_data["code"] == "unprocessed_transaction"


@pytest.mark.parametrize(
    ("network", "code"), [("mtn", "mtn"), ("telecel", "vod"), ("airteltigo", "atl")]
)
def test_networks_map_to_paystacks_codes(shop, ps, network, code):
    ask(shop, network=network)
    assert ps.calls[-1]["body"]["mobile_money"]["provider"] == code


def test_when_paystack_cannot_be_reached_the_check_decides_later(shop, ps):
    ps.next_charge = (502, None)
    attempt = ask(shop)
    assert attempt["status"] == "requested"
    assert "Could not reach Paystack" in attempt["message"]
    # Paystack did receive it after all, and the customer paid.
    ps.transactions[attempt["reference"]] = {
        "id": 1,
        "status": "success",
        "reference": attempt["reference"],
        "amount": 4600,
        "currency": "GHS",
        "fees": 90,
    }
    assert check(shop, attempt)["status"] == "succeeded"


@pytest.mark.parametrize(
    ("data", "status"),
    [
        ({"status": "success", "amount": 4500, "currency": "GHS"}, "mismatch"),
        ({"status": "success", "amount": 4600, "currency": "NGN"}, "mismatch"),
        ({"status": "abandoned"}, "pending"),  # still open: checked again until it expires
        ({"status": "ongoing"}, "pending"),
        ({"status": "failed", "gateway_response": "Not authorised"}, "failed"),
        ({"status": "reversed"}, "failed"),
    ],
)
def test_the_server_check_reads_paystacks_answer(shop, ps, data, status):
    ps.next_charge = (
        200,
        {
            "status": True,
            "data": {"status": "pay_offline", "display_text": "Approve on your phone"},
        },
    )
    attempt = ask(shop)
    assert attempt["status"] == "pending" and attempt["message"] == "Approve on your phone"
    ps.transactions[attempt["reference"]] = {"id": 7, "reference": attempt["reference"], **data}
    assert check(shop, attempt)["status"] == status


def test_a_step_the_till_cannot_do_yet_is_not_left_waiting(shop, ps):
    ps.next_charge = (200, {"status": True, "data": {"status": "send_otp"}})
    attempt = ask(shop)
    assert attempt["status"] == "failed" and "send_otp" in attempt["message"]


# ---------------------------------------------------------------- webhooks


def post_webhook(biz, body, **headers):
    return APIClient().post(
        biz.extra["account"]["webhook_path"], body, content_type="application/json", **headers
    )


def charge_success(attempt, transaction_id=6834567545):
    return json.dumps(
        {
            "event": "charge.success",
            "data": {
                "id": transaction_id,
                "status": "success",
                "reference": attempt["reference"],
                "amount": 4600,
                "currency": "GHS",
            },
        }
    ).encode()


@pytest.fixture
def signed_shop(make_business, ps):
    biz = make_business()
    resp = connect(biz, secret_key=SECRET, webhook_secret=WHSEC)
    assert resp.status_code == 201, resp.json()
    biz.extra["account"] = resp.json()
    biz.extra["cashier"] = biz.add_staff("cashier", "branch", [biz.branch_id])
    return biz


def events(biz):
    with tenant_context(biz.tenant_id):
        return list(ProviderEvent.objects.order_by("received_at"))


def test_a_signed_webhook_confirms_after_the_server_check(signed_shop, ps):
    attempt = ask(signed_shop)
    body = charge_success(attempt)
    sig = paystack.sign_new(body, WHSEC, int(time.time()))
    resp = post_webhook(signed_shop, body, HTTP_PAYSTACK_SIGNATURE=sig)
    assert resp.status_code == 200, resp.json()
    stored = row(signed_shop, attempt)
    assert stored.status == "succeeded" and stored.verification_source == "signed_webhook"
    (event,) = events(signed_shop)
    assert event.outcome == "processed" and event.signature_header == sig


def test_a_resent_webhook_is_a_duplicate(signed_shop, ps):
    attempt = ask(signed_shop)
    body = charge_success(attempt)
    now = int(time.time())
    for stamp in (now - 10, now):  # Paystack signs a resend again with a new time
        sig = paystack.sign_new(body, WHSEC, stamp)
        assert post_webhook(signed_shop, body, HTTP_PAYSTACK_SIGNATURE=sig).status_code == 200
    assert [e.outcome for e in events(signed_shop)] == ["processed", "duplicate"]


@pytest.mark.parametrize(
    "make_header",
    [
        lambda body: paystack.sign_new(body, "whsec_SOMEONEELSE", int(time.time())),
        lambda body: paystack.sign_new(body, WHSEC, int(time.time()) - 301),  # too old
        lambda body: paystack.sign_new(body, WHSEC, int(time.time()) + 301),
        lambda body: "t=abc,v1=whk_x:00",
        lambda body: "",
    ],
)
def test_a_webhook_without_a_good_signature_changes_nothing(signed_shop, ps, make_header):
    attempt = ask(signed_shop)
    body = charge_success(attempt)
    resp = post_webhook(signed_shop, body, HTTP_PAYSTACK_SIGNATURE=make_header(body))
    assert resp.status_code == 401
    assert row(signed_shop, attempt).status == "pending"
    assert [e.outcome for e in events(signed_shop)] == ["bad_signature"]


def test_the_older_signature_counts_only_without_a_signing_secret(shop, signed_shop, ps):
    import hashlib
    import hmac

    for biz, expected in ((shop, 200), (signed_shop, 401)):
        attempt = ask(biz)
        body = charge_success(attempt)
        old = hmac.new(SECRET.encode(), body, hashlib.sha512).hexdigest()
        resp = post_webhook(biz, body, HTTP_X_PAYSTACK_SIGNATURE=old)
        assert resp.status_code == expected


def test_any_of_several_signatures_may_match_while_a_secret_is_rotated(signed_shop, ps):
    attempt = ask(signed_shop)
    body = charge_success(attempt)
    stamp = int(time.time())
    good = paystack.sign_new(body, WHSEC, stamp).split(",")[1]
    header = f"t={stamp},v1=whk_old:{'0' * 128},{good}"
    assert post_webhook(signed_shop, body, HTTP_PAYSTACK_SIGNATURE=header).status_code == 200


# ---------------------------------------------------------------- settlements


def test_settlements_are_read_page_by_page_in_pesewas(shop, ps):
    paid = ask(shop)
    check(shop, paid)
    ps.settlement_pages = [
        [
            {
                "id": 3090024,
                "status": "success",
                "currency": "GHS",
                "total_processed": 4600,
                "total_fees": 90,
                "effective_amount": 4510,
                "total_amount": 4510,
                "settlement_date": "2026-12-07T00:00:00.000Z",
            }
        ],
        [
            {
                "id": 3090025,
                "status": "pending",
                "currency": "GHS",
                "total_processed": 0,
                "total_fees": 0,
                "effective_amount": 0,
                "settlement_date": "2026-12-08T00:00:00.000Z",
            }
        ],
    ]
    ps.settlement_items = {
        "3090024": [{"id": 6834567545, "reference": paid["reference"], "amount": 4600, "fees": 90}]
    }
    resp = shop.client.post(
        "/api/v1/payment-settlements/fetch",
        {"date_from": "2026-12-06", "date_to": "2026-12-08"},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    listing = [c for c in ps.calls if c["path"] == "/settlement"]
    assert [c["params"]["page"] for c in listing] == [1, 2]
    assert listing[0]["params"]["from"] == "2026-12-06T00:00:00.000Z"
    assert listing[0]["params"]["to"] == "2026-12-08T23:59:59.000Z"
    with tenant_context(shop.tenant_id):
        from apps.payments.models import ProviderSettlement

        first = ProviderSettlement.objects.get(settlement_id="3090024")
        amounts = (first.gross_amount, first.fees, first.net_amount)
        assert amounts == (D("46"), D("0.90"), D("45.10"))
        (item,) = first.items.all()
        assert item.reference == paid["reference"]
        assert (item.amount, item.fee) == (D("46"), D("0.90"))


# ---------------------------------------------------------------- keys stay secret


def test_the_key_never_reaches_responses_the_audit_log_or_the_logs(signed_shop, ps, caplog):
    caplog.set_level(logging.DEBUG)
    attempt = ask(signed_shop)
    check(signed_shop, attempt)
    ps.next_charge = (502, None)
    ask(signed_shop)
    seen = json.dumps(
        [
            signed_shop.client.get("/api/v1/payment-accounts").json(),
            signed_shop.client.get(f"/api/v1/payment-attempts/{attempt['id']}").json(),
        ]
    )
    with tenant_context(signed_shop.tenant_id):
        seen += json.dumps(list(AuditEvent.objects.values("before", "after")), default=str)
        seen += json.dumps(list(PaymentAttempt.objects.values("provider_data", "message")))
    seen += caplog.text
    for secret in (SECRET, WHSEC, SECRET[8:]):
        assert secret not in seen


# ---------------------------------------------------------------- QR checkout page (step 6.3)


def ask_link(biz, email=EMAIL, amount="46.00", expect=201):
    body = {"id": str(uuid.uuid4()), "register": str(biz.register_id), "amount": amount}
    body["channel"] = "link"
    if email is not None:
        body["customer_email"] = email
    resp = biz.extra["cashier"].post("/api/v1/payment-attempts", body, format="json")
    assert resp.status_code == expect, resp.json()
    return resp.json()


def test_a_checkout_page_is_made_for_the_qr_code(shop, ps):
    attempt = ask_link(shop)
    (call,) = [c for c in ps.calls if c["path"] == "/transaction/initialize"]
    assert call["body"]["amount"] == "4600"
    assert call["body"]["currency"] == "GHS"
    assert call["body"]["reference"] == attempt["reference"]
    assert call["body"]["channels"] == ["mobile_money", "card"]
    assert call["body"]["email"] == EMAIL
    assert attempt["status"] == "pending"
    assert attempt["checkout_url"].startswith("https://checkout.paystack.com/")
    assert attempt["customer_phone"] == "" and attempt["network"] == ""
    # Opened but not paid: still waiting.
    assert check(shop, attempt)["status"] == "pending"


def test_a_qr_payment_takes_the_way_the_customer_paid(shop, ps):
    attempt = ask_link(shop)
    ps.transactions[attempt["reference"]].update(
        status="success", fees=69, channel="card", gateway_response="Approved"
    )
    checked = check(shop, attempt)
    assert checked["status"] == "succeeded"
    assert checked["paid_method"] == "card"
    assert row(shop, attempt).provider_fee == D("0.69")


def test_a_qr_payment_also_needs_the_customers_email(shop, ps):
    body = ask_link(shop, email=None, expect=400)
    assert body["code"] == "email_required"
    assert not [c for c in ps.calls if c["path"] == "/transaction/initialize"]


def test_when_paystack_makes_no_checkout_page_the_payment_fails(shop, ps):
    ps.next_initialize = (401, {"status": False, "message": "Invalid key"})
    attempt = ask_link(shop)
    assert attempt["status"] == "failed"
    assert attempt["message"] == "Invalid key"
    assert attempt["checkout_url"] == ""


# ---------------------------------------------------------------- refunds (step 6.4)


def refund_payment(biz, attempt, capture, amount="46.00"):
    """The owner refunds a confirmed payment that is on no sale."""
    with capture(execute=True):
        resp = biz.client.post(
            f"/api/v1/payment-attempts/{attempt['id']}/refund",
            {"amount": amount, "reason": "Paid twice"},
            format="json",
        )
    assert resp.status_code == 201, resp.json()
    return resp.json()


def paid(shop, ps):
    attempt = ask(shop)
    assert check(shop, attempt)["status"] == "succeeded"
    return attempt


def test_a_refund_is_sent_in_pesewas_with_our_reference(
    shop, ps, django_capture_on_commit_callbacks
):
    attempt = paid(shop, ps)
    refund = refund_payment(shop, attempt, django_capture_on_commit_callbacks, amount="20.50")
    (call,) = [c for c in ps.calls if c["path"] == "/refund" and c["method"] == "POST"]
    assert call["body"]["transaction"] == attempt["reference"]
    assert call["body"]["amount"] == 2050
    assert call["body"]["currency"] == "GHS"
    assert call["body"]["reference"] == refund["reference"]
    assert 8 <= len(refund["reference"]) <= 64
    stored = shop.client.get(f"/api/v1/payment-refunds/{refund['id']}").json()
    assert stored["status"] == "pending" and stored["provider_refund_id"] == "3018284"
    # Paystack processes it: the server check sees it.
    ps.refunds[refund["reference"]]["status"] = "processed"
    from apps.payments import services

    with tenant_context(shop.tenant_id):
        assert services.advance_refund(refund["id"], force=True).status == "processed"


def test_a_resent_refund_is_found_not_sent_twice(shop, ps, django_capture_on_commit_callbacks):
    """Paystack answers 409 to a reference it has seen: the refund it has is used."""
    attempt = paid(shop, ps)
    from apps.payments import services
    from apps.payments.models import ProviderRefund

    refund = refund_payment(shop, attempt, django_capture_on_commit_callbacks)
    with tenant_context(shop.tenant_id):
        row_ = ProviderRefund.objects.get(pk=refund["id"])
        row_.status = "to_send"  # as if the first answer was lost
        row_.save()
        after = services.advance_refund(row_.pk, force=True)
    assert after.status == "pending"
    posts = [c for c in ps.calls if c["path"] == "/refund" and c["method"] == "POST"]
    assert len(posts) == 2 and len(ps.refunds) == 1


@pytest.mark.parametrize(
    "answer, status",
    [
        ((400, {"status": False, "message": "Transaction has been fully reversed"}), "failed"),
        (
            (200, {"status": True, "data": {"id": 9, "status": "needs-attention"}}),
            "needs_attention",
        ),
        ((200, {"status": True, "data": {"id": 9, "status": "processed"}}), "processed"),
    ],
)
def test_paystacks_refund_answers(shop, ps, django_capture_on_commit_callbacks, answer, status):
    attempt = paid(shop, ps)
    ps.next_refund = answer
    refund = refund_payment(shop, attempt, django_capture_on_commit_callbacks)
    from apps.payments.models import ProviderRefund

    with tenant_context(shop.tenant_id):
        stored = ProviderRefund.objects.get(pk=refund["id"])
    assert stored.status == status
    if status == "failed":
        assert stored.message == "Transaction has been fully reversed"
    if status == "needs_attention":
        assert "bank account" in stored.message


def test_when_paystack_is_down_the_refund_waits_to_be_sent(
    shop, ps, django_capture_on_commit_callbacks
):
    attempt = paid(shop, ps)
    ps.next_refund = (503, None)
    refund = refund_payment(shop, attempt, django_capture_on_commit_callbacks)
    from apps.payments.models import ProviderRefund

    with tenant_context(shop.tenant_id):
        assert ProviderRefund.objects.get(pk=refund["id"]).status == "to_send"


def test_a_refund_webhook_makes_the_server_check_the_refund(
    signed_shop, ps, django_capture_on_commit_callbacks
):
    attempt = ask(signed_shop)
    check(signed_shop, attempt)
    refund = refund_payment(signed_shop, attempt, django_capture_on_commit_callbacks)
    ps.refunds[refund["reference"]]["status"] = "processed"
    body = json.dumps(
        {
            "event": "refund.processed",
            "data": {
                "status": "processed",
                "transaction_reference": attempt["reference"],
                "refund_reference": refund["reference"],
                "amount": "4600",
                "currency": "GHS",
            },
        }
    ).encode()
    sig = paystack.sign_new(body, WHSEC, int(time.time()))
    resp = post_webhook(signed_shop, body, HTTP_PAYSTACK_SIGNATURE=sig)
    assert resp.status_code == 200, resp.json()
    from apps.payments.models import ProviderRefund

    with tenant_context(signed_shop.tenant_id):
        assert ProviderRefund.objects.get(pk=refund["id"]).status == "processed"
    event = events(signed_shop)[-1]
    assert event.outcome == "processed", event.outcome_detail
    # The same event again is a duplicate and changes nothing.
    assert post_webhook(signed_shop, body, HTTP_PAYSTACK_SIGNATURE=sig).status_code == 200
    assert events(signed_shop)[-1].outcome == "duplicate"


def test_after_a_smaller_plan_old_payments_are_still_checked_and_refunded(
    shop, ps, django_capture_on_commit_callbacks
):
    """Step 9.5: going down stops new requests for payment, never the money already taken."""
    attempt = paid(shop, ps)
    shop.set_plan("free_mobile")
    ask(shop, expect=403)
    assert check(shop, attempt)["status"] == "succeeded"
    refund = refund_payment(shop, attempt, django_capture_on_commit_callbacks, amount="10.00")
    assert refund["id"]
