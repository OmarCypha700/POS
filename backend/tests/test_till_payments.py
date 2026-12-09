"""Step 6.3 (doc 21 §5.3): the till asks the customer to pay through the provider.

Done when a sale paid this way completes with a verified tender, and a dropped connection or a
timed-out payment never loses or blocks a sale: a tender whose payment the server cannot match
is kept as recorded and flagged `payment_unverified` for a manager.
"""

import uuid

import pytest

from apps.payments.models import PaymentAttempt
from apps.platform_core.context import tenant_context
from apps.sync.models import ConflictRecord

from .sync_helpers import Till, product
from .test_payments import DECLINES, MISMATCH, NO_ANSWER, PAYS, ask, connect, status_of

pytestmark = pytest.mark.django_db


@pytest.fixture
def shop(make_business):
    biz = make_business()
    resp = connect(biz)
    assert resp.status_code == 201, resp.json()
    biz.extra["account"] = resp.json()
    biz.extra["milo"] = product(biz.client, "Milo 400g", "46.00", stock=20, branch=biz.branch_id)
    biz.extra["till"] = Till(biz.client, biz.register_id)
    return biz


def paid(biz, phone=PAYS, amount="46.00"):
    attempt = ask(biz.client, biz, phone=phone, amount=amount)
    return status_of(biz.client, attempt)


def sale_with(biz, tenders, *, sale_id=None):
    """A v8 sale.completed: tenders are (method, amount, attempt or None)."""
    till = biz.extra["till"]
    event = till.sale(
        [(biz.extra["milo"], 1)],
        tenders=[(m, a, x["reference"]) if x else (m, a) for m, a, x in tenders],
        sale_id=sale_id,
    )
    for tender, (_m, _a, attempt) in zip(event["payload"]["sale"]["tenders"], tenders, strict=True):
        if attempt:
            tender["payment_attempt_id"] = attempt["id"]
    event["schema"] = 8
    return event


def push(biz, event):
    result = biz.extra["till"].push_one(event)
    assert result["status"] in ("accepted", "accepted_with_conflict"), result
    return biz.client.get(f"/api/v1/sales/{result['sale_id']}").json()


def flags(biz):
    with tenant_context(biz.tenant_id):
        return list(ConflictRecord.objects.values_list("type", flat=True))


def row(biz, attempt):
    with tenant_context(biz.tenant_id):
        return PaymentAttempt.objects.get(pk=attempt["id"])


def test_the_till_is_told_it_may_request_payment(shop):
    me = shop.client.get("/api/v1/auth/me").json()
    gateway = me["payment_gateway"]
    assert gateway["provider"] == "fake"
    assert gateway["till_timeout_seconds"] == 180
    assert gateway["channels"]["momo"] == ["mtn", "telecel", "airteltigo"]
    assert "credentials" not in str(gateway) and "secret" not in str(gateway)


def test_no_gateway_without_an_account_or_the_permission(make_business, shop):
    plain = make_business()
    assert plain.client.get("/api/v1/auth/me").json()["payment_gateway"] is None
    # A role without payments.gateway.use: the stock clerk.
    clerk = shop.add_staff("stock_clerk", "branch", [shop.branch_id])
    assert clerk.get("/api/v1/auth/me").json()["payment_gateway"] is None


def test_no_gateway_when_the_account_is_turned_off(shop):
    shop.client.patch(
        f"/api/v1/payment-accounts/{shop.extra['account']['id']}",
        {"status": "disabled"},
        format="json",
    )
    assert shop.client.get("/api/v1/auth/me").json()["payment_gateway"] is None


def test_a_sale_paid_through_the_provider_has_a_verified_tender(shop):
    attempt = paid(shop)
    assert attempt["status"] == "succeeded"
    sale = push(shop, sale_with(shop, [("momo", "46.00", attempt)]))
    (tender,) = sale["tenders"]
    assert tender["verification"] == "verified"
    assert tender["reference"] == attempt["reference"]
    assert flags(shop) == []
    stored = row(shop, attempt)
    assert str(stored.used_sale_id) == sale["id"]
    assert stored.used_at is not None


def test_split_with_cash(shop):
    attempt = paid(shop, amount="30.00")
    sale = push(shop, sale_with(shop, [("momo", "30.00", attempt), ("cash", "20.00", None)]))
    by_method = {t["method"]: t for t in sale["tenders"]}
    assert by_method["momo"]["verification"] == "verified"
    assert by_method["cash"]["verification"] == "not_required"
    assert by_method["cash"]["change"] == "4.0000"
    assert flags(shop) == []


@pytest.mark.parametrize("phone", [DECLINES, NO_ANSWER])
def test_a_payment_not_confirmed_keeps_the_sale_and_flags_it(shop, phone):
    attempt = paid(shop, phone=phone)
    assert attempt["status"] != "succeeded"
    sale = push(shop, sale_with(shop, [("momo", "46.00", attempt)]))
    (tender,) = sale["tenders"]
    assert tender["verification"] == "recorded"
    assert flags(shop) == ["payment_unverified"]
    assert row(shop, attempt).used_sale_id is None


def test_a_different_amount_is_not_verified(shop):
    attempt = paid(shop, phone=MISMATCH)  # the provider confirms 1.00 less
    sale = push(shop, sale_with(shop, [("momo", "46.00", attempt)]))
    assert sale["tenders"][0]["verification"] == "recorded"
    assert flags(shop) == ["payment_unverified"]


def test_a_payment_for_less_than_the_tender_is_not_verified(shop):
    attempt = paid(shop, amount="20.00")
    sale = push(shop, sale_with(shop, [("momo", "46.00", attempt)]))
    assert sale["tenders"][0]["verification"] == "recorded"
    assert flags(shop) == ["payment_unverified"]


def test_one_payment_cannot_pay_for_two_sales(shop):
    attempt = paid(shop)
    first = push(shop, sale_with(shop, [("momo", "46.00", attempt)]))
    second = push(shop, sale_with(shop, [("momo", "46.00", attempt)]))
    assert first["tenders"][0]["verification"] == "verified"
    assert second["tenders"][0]["verification"] == "recorded"
    assert flags(shop) == ["payment_unverified"]
    assert str(row(shop, attempt).used_sale_id) == first["id"]


def test_an_unknown_payment_id_keeps_the_sale(shop):
    fake = {"id": str(uuid.uuid4()), "reference": "acp_nothing"}
    sale = push(shop, sale_with(shop, [("momo", "46.00", fake)]))
    assert sale["tenders"][0]["verification"] == "recorded"
    assert flags(shop) == ["payment_unverified"]


def test_another_business_payment_cannot_be_used(shop, make_business):
    other = make_business()
    assert connect(other).status_code == 201
    theirs = paid(other)
    sale = push(shop, sale_with(shop, [("momo", "46.00", theirs)]))
    assert sale["tenders"][0]["verification"] == "recorded"
    assert flags(shop) == ["payment_unverified"]
    assert row(other, theirs).used_sale_id is None


def test_a_payment_asked_as_momo_cannot_verify_a_card_tender(shop):
    attempt = paid(shop)
    sale = push(shop, sale_with(shop, [("card", "46.00", attempt)]))
    assert sale["tenders"][0]["verification"] == "recorded"
    assert flags(shop) == ["payment_unverified"]
    assert row(shop, attempt).used_sale_id is None


def test_the_same_sale_sent_again_is_a_duplicate_and_stays_verified(shop):
    attempt = paid(shop)
    event = sale_with(shop, [("momo", "46.00", attempt)])
    sale = push(shop, event)
    again = shop.extra["till"].push_one(event)
    assert again["status"] == "duplicate"
    assert (
        shop.client.get(f"/api/v1/sales/{sale['id']}").json()["tenders"][0]["verification"]
        == "verified"
    )
    assert flags(shop) == []


def test_a_payment_confirmed_after_the_sale_arrived_is_still_flagged_not_lost(shop):
    """The till lost its connection while waiting and the cashier took the sale anyway."""
    attempt = ask(shop.client, shop, phone=NO_ANSWER)
    sale = push(shop, sale_with(shop, [("momo", "46.00", attempt)]))
    assert sale["tenders"][0]["verification"] == "recorded"
    assert flags(shop) == ["payment_unverified"]


def test_using_a_payment_is_audited(shop):
    attempt = paid(shop)
    sale = push(shop, sale_with(shop, [("momo", "46.00", attempt)]))
    entries = shop.client.get("/api/v1/audit-events?action=payments.used").json()["results"]
    (entry,) = entries
    assert entry["after"]["used_sale_id"] == sale["id"]
    assert sale["receipt_no"] in entry["sentence"]


def test_the_owner_sees_which_providers_can_be_connected(shop, settings):
    settings.PAYMENTS_LIVE_ALLOWED = False
    offered = {p["code"]: p for p in shop.client.get("/api/v1/payment-accounts/providers").json()}
    assert offered["paystack"]["modes"] == ["test"]
    assert offered["paystack"]["needs_email"] is True
    names = [f["name"] for f in offered["paystack"]["key_fields"]]
    assert names == ["secret_key", "webhook_secret"]
    settings.PAYMENTS_LIVE_ALLOWED = True
    offered = {p["code"]: p for p in shop.client.get("/api/v1/payment-accounts/providers").json()}
    assert offered["paystack"]["modes"] == ["test", "live"]


def test_only_the_owner_lists_providers(shop):
    cashier = shop.add_staff("cashier", "branch", [shop.branch_id])
    assert cashier.get("/api/v1/payment-accounts/providers").status_code == 403


# ---------------------------------------------------------------- QR code (checkout page)


def ask_link(biz, amount):
    body = {"id": str(uuid.uuid4()), "register": str(biz.register_id), "amount": amount}
    resp = biz.client.post("/api/v1/payment-attempts", {**body, "channel": "link"}, format="json")
    assert resp.status_code == 201, resp.json()
    return status_of(biz.client, resp.json())


def test_the_till_is_told_what_a_qr_code_can_be_paid_with(shop):
    gateway = shop.client.get("/api/v1/auth/me").json()["payment_gateway"]
    assert gateway["link_methods"] == ["momo", "card"]


def test_a_qr_payment_by_card_verifies_a_card_tender(shop):
    attempt = ask_link(shop, "27.00")  # the fake provider: last digit 7 is paid by card
    assert attempt["status"] == "succeeded" and attempt["paid_method"] == "card"
    assert attempt["checkout_url"].startswith("https://")
    sale = push(shop, sale_with(shop, [("card", "27.00", attempt), ("cash", "19.00", None)]))
    assert sale["tenders"][0]["verification"] == "verified"
    assert flags(shop) == []


def test_a_qr_payment_by_momo_cannot_verify_a_card_tender(shop):
    attempt = ask_link(shop, "46.00")
    assert attempt["paid_method"] == "momo"
    sale = push(shop, sale_with(shop, [("card", "46.00", attempt)]))
    assert sale["tenders"][0]["verification"] == "recorded"
    assert flags(shop) == ["payment_unverified"]
    assert row(shop, attempt).used_sale_id is None


def test_a_momo_prompt_still_needs_the_number(shop):
    resp = shop.client.post(
        "/api/v1/payment-attempts",
        {
            "id": str(uuid.uuid4()),
            "register": str(shop.register_id),
            "amount": "5.00",
            "channel": "momo",
            "network": "mtn",
        },
        format="json",
    )
    assert resp.status_code == 400
