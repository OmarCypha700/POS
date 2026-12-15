"""Step 6.1 (doc 21 §5.2, ADR-052): payments through the business's own provider account,
against the fake provider.

Done when a full payment, a duplicate webhook, a forged webhook and a server-check mismatch
each behave as §5.2 says: a payment counts as paid only when the server's own check with the
provider agrees, for the amount asked; a repeated or forged webhook changes nothing.
"""

import json
import logging
import uuid
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.payments import crypto
from apps.payments.models import PaymentAttempt, ProviderAccount, ProviderEvent
from apps.payments.providers.fake import sign
from apps.platform_core.context import tenant_context
from conftest import PASSWORD

pytestmark = pytest.mark.django_db

SECRET = "sk_fake_SECRETVALUE_1234"
WEBHOOK_SECRET = "whsec_fake_WEBHOOKSECRET_5678"
PAYS = "0241234561"  # the fake provider approves
DECLINES = "0241234560"
MISMATCH = "0241234568"
NO_ANSWER = "0241234569"


def connect(biz, **overrides):
    body = {
        "provider": "fake",
        "mode": "test",
        "display_name": "Fake test account",
        "credentials": {"secret_key": SECRET, "webhook_secret": WEBHOOK_SECRET},
        "password": PASSWORD,
        **overrides,
    }
    return biz.client.post("/api/v1/payment-accounts", body, format="json")


@pytest.fixture
def shop(make_business):
    biz = make_business()
    resp = connect(biz)
    assert resp.status_code == 201, resp.json()
    biz.extra["account"] = resp.json()
    biz.extra["cashier"] = biz.add_staff("cashier", "branch", [biz.branch_id])
    return biz


def ask(client, biz, phone=PAYS, amount="46.00", attempt_id=None, register=None, expect=201):
    resp = client.post(
        "/api/v1/payment-attempts",
        {
            "id": str(attempt_id or uuid.uuid4()),
            "register": str(register or biz.register_id),
            "sale_id": str(uuid.uuid4()),
            "amount": amount,
            "channel": "momo",
            "network": "mtn",
            "phone": phone,
        },
        format="json",
    )
    assert resp.status_code == expect, resp.json()
    return resp.json()


def status_of(client, attempt):
    resp = client.get(f"/api/v1/payment-attempts/{attempt['id']}")
    assert resp.status_code == 200, resp.json()
    return resp.json()


def webhook(biz, attempt, event="charge.success", event_id=None, secret=WEBHOOK_SECRET, sig=None):
    body = json.dumps(
        {
            "id": event_id or f"evt_{uuid.uuid4().hex[:10]}",
            "event": event,
            "data": {"reference": attempt["reference"], "amount": attempt["amount"]},
        }
    ).encode()
    path = biz.extra["account"]["webhook_path"]
    headers = {"HTTP_X_FAKE_SIGNATURE": sig if sig is not None else sign(body, secret)}
    from rest_framework.test import APIClient

    return APIClient().post(path, body, content_type="application/json", **headers)


def actions(biz, prefix="payments."):
    with tenant_context(biz.tenant_id):
        return list(
            AuditEvent.objects.filter(action__startswith=prefix)
            .order_by("seq")
            .values_list("action", flat=True)
        )


def events(biz):
    with tenant_context(biz.tenant_id):
        return list(ProviderEvent.objects.order_by("received_at", "created_at"))


def attempt_row(biz, attempt):
    with tenant_context(biz.tenant_id):
        return PaymentAttempt.objects.get(pk=attempt["id"])


# ---------------------------------------------------------------- the account


def test_the_owner_connects_an_account_and_the_keys_are_never_shown_again(shop):
    account = shop.extra["account"]
    assert account["credentials_hint"] == "…1234"
    assert account["webhook_path"] == f"/api/v1/payments/webhooks/fake/{account['id']}"
    listed = shop.client.get("/api/v1/payment-accounts")
    one = shop.client.get(f"/api/v1/payment-accounts/{account['id']}")
    for resp in (listed, one):
        assert resp.status_code == 200
        assert SECRET not in resp.content.decode()
        assert WEBHOOK_SECRET not in resp.content.decode()
    with tenant_context(shop.tenant_id):
        row = ProviderAccount.objects.get(pk=account["id"])
        assert SECRET not in row.credentials and WEBHOOK_SECRET not in row.credentials
        assert crypto.decrypt(row.credentials)["secret_key"] == SECRET
    assert actions(shop) == ["payments.account_connected"]


def test_new_keys_replace_the_old_and_the_change_is_audited_without_them(shop):
    account = shop.extra["account"]
    resp = shop.client.patch(
        f"/api/v1/payment-accounts/{account['id']}",
        {
            "credentials": {"secret_key": "sk_fake_NEWKEY_9999", "webhook_secret": "whsec_new_000"},
            "password": PASSWORD,
        },
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    assert resp.json()["credentials_hint"] == "…9999"
    checked = shop.client.post(f"/api/v1/payment-accounts/{account['id']}/check")
    assert checked.json()["last_check_ok"] is True
    audit = shop.client.get("/api/v1/audit-events").content.decode()
    for secret in (SECRET, WEBHOOK_SECRET, "sk_fake_NEWKEY_9999", "whsec_new_000"):
        assert secret not in audit
    assert actions(shop)[-2:] == ["payments.account_changed", "payments.account_checked"]


def test_only_the_owner_connects_an_account(make_business):
    biz = make_business()
    manager = biz.add_staff("general_manager")
    resp = manager.post(
        "/api/v1/payment-accounts",
        {"provider": "fake", "mode": "test", "credentials": {"secret_key": SECRET}},
        format="json",
    )
    assert resp.status_code == 403
    assert manager.get("/api/v1/payment-accounts").status_code == 403


@pytest.mark.parametrize(
    "overrides, status, code",
    [
        ({"mode": "live"}, 400, "unknown_mode"),  # the fake provider has a test mode only
        ({"provider": "nobody"}, 400, "unknown_provider"),
        ({"credentials": {"secret_key": "short"}}, 400, "bad_provider_credentials"),
    ],
)
def test_accounts_that_cannot_be_used_are_refused(make_business, overrides, status, code):
    biz = make_business()
    resp = connect(biz, **overrides)
    assert resp.status_code == status, resp.json()
    assert resp.json()["code"] == code


def test_one_account_per_provider_and_mode(shop):
    resp = connect(shop)
    assert resp.status_code == 409
    assert resp.json()["code"] == "provider_account_exists"


def test_live_accounts_stay_off_until_switched_on(make_business, settings):
    from apps.payments import providers
    from apps.payments.providers.fake import FakeProvider

    class LiveFake(FakeProvider):
        modes = ("test", "live")

    original = providers.registry
    providers.registry = lambda: {"fake": LiveFake()}
    try:
        resp = connect(make_business(), mode="live")
    finally:
        providers.registry = original
    assert resp.status_code == 400
    assert resp.json()["code"] == "live_payments_off"


# ---------------------------------------------------------------- asking for a payment


def test_a_full_payment_is_confirmed_by_the_server_check(shop):
    cashier = shop.extra["cashier"]
    attempt = ask(cashier, shop)
    assert attempt["status"] == "pending"
    assert attempt["customer_phone"] == "024****561"
    assert attempt["verification_source"] == ""
    paid = status_of(cashier, attempt)
    assert paid["status"] == "succeeded"
    assert paid["verification_source"] == "server_check"
    assert paid["confirmed_amount"] == "46.0000"
    assert paid["provider_fee"] is None  # the fake provider reports none; we invent none
    assert actions(shop)[-2:] == ["payments.requested", "payments.succeeded"]
    # Asking again changes nothing.
    assert status_of(cashier, attempt)["status"] == "succeeded"
    assert actions(shop)[-1] == "payments.succeeded"
    assert actions(shop).count("payments.succeeded") == 1


def test_the_full_number_is_not_kept(shop):
    attempt = ask(shop.extra["cashier"], shop)
    with tenant_context(shop.tenant_id):
        stored = json.dumps(
            list(PaymentAttempt.objects.filter(pk=attempt["id"]).values()), default=str
        )
        audit = json.dumps(list(AuditEvent.objects.values("before", "after")), default=str)
    assert PAYS not in stored and PAYS not in audit


def test_asking_twice_with_the_same_id_asks_once(shop):
    cashier = shop.extra["cashier"]
    attempt_id = uuid.uuid4()
    first = ask(cashier, shop, attempt_id=attempt_id)
    again = ask(cashier, shop, attempt_id=attempt_id, expect=200)
    assert again["id"] == first["id"] and again["reference"] == first["reference"]
    assert actions(shop).count("payments.requested") == 1


def test_a_declined_payment_fails_and_another_can_be_asked(shop):
    cashier = shop.extra["cashier"]
    attempt = ask(cashier, shop, phone=DECLINES)
    assert attempt["status"] == "failed"
    assert attempt["message"] == "The customer declined."
    assert ask(cashier, shop)["status"] == "pending"


def test_a_different_amount_from_the_provider_is_never_counted_as_paid(shop):
    cashier = shop.extra["cashier"]
    attempt = ask(cashier, shop, phone=MISMATCH)
    checked = status_of(cashier, attempt)
    assert checked["status"] == "mismatch"
    assert checked["confirmed_amount"] == "45.0000"
    assert checked["verified_at"] is None
    assert "Not counted as paid" in checked["message"]
    assert actions(shop)[-1] == "payments.mismatch"
    # A signed webhook saying "paid" does not change that.
    assert webhook(shop, attempt).status_code == 200
    assert status_of(cashier, attempt)["status"] == "mismatch"


def test_the_cashier_cancels_and_a_late_payment_still_shows(shop, settings):
    settings.PAYMENTS_FAKE_APPROVE_SECONDS = 600
    cashier = shop.extra["cashier"]
    attempt = ask(cashier, shop)
    assert status_of(cashier, attempt)["status"] == "pending"
    cancelled = cashier.post(f"/api/v1/payment-attempts/{attempt['id']}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    again = cashier.post(f"/api/v1/payment-attempts/{attempt['id']}/cancel")
    assert again.status_code == 409 and again.json()["code"] == "payment_finished"
    # The customer approves on their phone after all; the scheduled check finds it.
    with tenant_context(shop.tenant_id):
        row = PaymentAttempt.objects.get(pk=attempt["id"])
        row.provider_data["approve_at"] = (timezone.now() - timedelta(seconds=1)).isoformat()
        row.save()
    call_command("check_payments")
    late = status_of(cashier, attempt)
    assert late["status"] == "succeeded"
    assert late["message"] == "Paid after the till stopped waiting."


def test_the_till_asking_often_checks_with_the_provider_at_most_every_few_seconds(shop, settings):
    settings.PAYMENTS_FAKE_APPROVE_SECONDS = 600
    cashier = shop.extra["cashier"]
    attempt = ask(cashier, shop)
    for _ in range(3):
        status_of(cashier, attempt)
    assert attempt_row(shop, attempt).check_count == 1


def test_a_payment_with_no_answer_expires_after_24_hours(shop):
    cashier = shop.extra["cashier"]
    attempt = ask(cashier, shop, phone=NO_ANSWER)
    assert status_of(cashier, attempt)["status"] == "pending"
    with tenant_context(shop.tenant_id):
        PaymentAttempt.objects.filter(pk=attempt["id"]).update(
            check_until=timezone.now() - timedelta(minutes=1)
        )
    call_command("check_payments")
    assert status_of(cashier, attempt)["status"] == "expired"
    assert actions(shop)[-1] == "payments.expired"


def test_the_plan_must_include_provider_payments(shop):
    shop.set_plan("paid_mobile")
    resp = shop.extra["cashier"].post(
        "/api/v1/payment-attempts",
        {
            "id": str(uuid.uuid4()),
            "register": shop.register_id,
            "amount": "5.00",
            "channel": "momo",
            "network": "mtn",
            "phone": PAYS,
        },
        format="json",
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == "entitlement_exceeded"


def test_without_an_account_the_till_is_told_to_connect_one(make_business):
    biz = make_business()
    resp = biz.client.post(
        "/api/v1/payment-attempts",
        {
            "id": str(uuid.uuid4()),
            "register": biz.register_id,
            "amount": "5.00",
            "channel": "momo",
            "network": "mtn",
            "phone": PAYS,
        },
        format="json",
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "no_payment_account"


def test_a_disabled_account_takes_no_new_payments(shop):
    account = shop.extra["account"]
    shop.client.patch(
        f"/api/v1/payment-accounts/{account['id']}", {"status": "disabled"}, format="json"
    )
    resp = shop.extra["cashier"].post(
        "/api/v1/payment-attempts",
        {
            "id": str(uuid.uuid4()),
            "register": shop.register_id,
            "amount": "5.00",
            "channel": "momo",
            "network": "mtn",
            "phone": PAYS,
        },
        format="json",
    )
    assert resp.json()["code"] == "no_payment_account"


@pytest.mark.parametrize(
    "field, value, code",
    [
        ("phone", "12345", "invalid_phone"),
        ("amount", "0.00", "invalid_amount"),
        ("amount", "4.999", "invalid_amount"),
        ("network", "nope", "validation_error"),
        ("channel", "card", "validation_error"),
    ],
)
def test_bad_requests_are_refused_and_nothing_is_asked(shop, field, value, code):
    body = {
        "id": str(uuid.uuid4()),
        "register": shop.register_id,
        "amount": "5.00",
        "channel": "momo",
        "network": "mtn",
        "phone": PAYS,
        field: value,
    }
    resp = shop.extra["cashier"].post("/api/v1/payment-attempts", body, format="json")
    assert resp.status_code == 400, resp.json()
    assert resp.json()["code"] == code
    assert "payments.requested" not in actions(shop)


def test_a_cashier_asks_only_at_their_own_branch(shop):
    branch = shop.client.post("/api/v1/branches", {"code": "B2", "name": "Kumasi"}, format="json")
    register = shop.client.post(
        "/api/v1/registers",
        {"branch": branch.json()["id"], "code": "K1", "name": "Kumasi 1"},
        format="json",
    )
    assert register.status_code == 201, register.json()
    other_till = register.json()["id"]
    cashier = shop.extra["cashier"]
    refused = ask(cashier, shop, register=other_till, expect=403)
    assert refused["code"] == "permission_denied"
    # The owner's payment at the other branch is not the cashier's to see or cancel.
    theirs = ask(shop.client, shop, register=other_till)
    assert cashier.get(f"/api/v1/payment-attempts/{theirs['id']}").status_code == 404
    assert cashier.post(f"/api/v1/payment-attempts/{theirs['id']}/cancel").status_code == 404


# ---------------------------------------------------------------- webhooks


def test_a_signed_webhook_makes_the_server_check_at_once(shop, settings):
    cashier = shop.extra["cashier"]
    attempt = ask(cashier, shop)
    resp = webhook(shop, attempt)
    assert resp.status_code == 200, resp.json()
    row = attempt_row(shop, attempt)
    assert row.status == "succeeded"
    assert row.verification_source == "signed_webhook"
    (event,) = events(shop)
    assert event.signature_valid and event.outcome == "processed"
    assert event.attempt_id == row.pk
    assert json.loads(event.raw_body)["data"]["reference"] == attempt["reference"]


def test_a_repeated_webhook_is_stored_as_a_duplicate_and_changes_nothing(shop):
    attempt = ask(shop.extra["cashier"], shop)
    assert webhook(shop, attempt, event_id="evt_same").status_code == 200
    before = (attempt_row(shop, attempt).updated_at, actions(shop))
    assert webhook(shop, attempt, event_id="evt_same").status_code == 200
    assert webhook(shop, attempt, event_id="evt_same").status_code == 200
    assert (attempt_row(shop, attempt).updated_at, actions(shop)) == before
    first, *repeats = events(shop)
    assert first.outcome == "processed"
    assert [(e.outcome, e.duplicate_of_id) for e in repeats] == [("duplicate", first.pk)] * 2


def test_a_forged_webhook_is_stored_and_changes_nothing(shop):
    cashier = shop.extra["cashier"]
    attempt = ask(cashier, shop, phone=NO_ANSWER)
    forged = webhook(shop, attempt, event_id="evt_1", secret="not-the-secret")
    unsigned = webhook(shop, attempt, event_id="evt_2", sig="")
    for resp in (forged, unsigned):
        assert resp.status_code == 401
        assert resp.json()["code"] == "webhook_signature_invalid"
    assert attempt_row(shop, attempt).status == "pending"
    assert [e.outcome for e in events(shop)] == ["bad_signature", "bad_signature"]
    assert "payments.succeeded" not in actions(shop)
    # A forged event cannot use up the id of the real one that comes later.
    real = webhook(shop, attempt, event_id="evt_1")
    assert real.status_code == 200
    assert events(shop)[-1].outcome != "duplicate"


def test_when_the_webhook_says_paid_but_the_server_check_does_not_the_check_wins(shop):
    cashier = shop.extra["cashier"]
    attempt = ask(cashier, shop, phone=NO_ANSWER)  # the provider has no payment yet
    assert webhook(shop, attempt).status_code == 200
    assert attempt_row(shop, attempt).status == "pending"
    (event,) = events(shop)
    assert event.outcome == "check_disagreed"
    assert "server check says pending" in event.outcome_detail
    assert "payments.succeeded" not in actions(shop)


def test_a_webhook_cannot_reach_another_business_payment(shop, make_business):
    other = make_business()
    assert connect(other).status_code == 201
    theirs = ask(other.client, other)
    # Correctly signed for this shop's account, naming the other business's payment.
    assert webhook(shop, theirs).status_code == 200
    assert events(shop)[-1].outcome == "unmatched"
    assert attempt_row(other, theirs).status == "pending"


def test_unknown_accounts_and_oversized_events_are_refused(shop):
    from rest_framework.test import APIClient

    client = APIClient()
    assert (
        client.post(
            f"/api/v1/payments/webhooks/fake/{uuid.uuid4()}", b"{}", content_type="application/json"
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/payments/webhooks/paystack/{shop.extra['account']['id']}",
            b"{}",
            content_type="application/json",
        ).status_code
        == 404
    )
    big = client.post(
        shop.extra["account"]["webhook_path"], b"x" * (65 * 1024), content_type="application/json"
    )
    assert big.status_code == 413
    assert events(shop) == []


def test_a_changed_server_key_makes_the_keys_unreadable_not_wrong(shop, settings):
    settings.PAYMENTS_KEY = "a-different-key"
    resp = shop.extra["cashier"].post(
        "/api/v1/payment-attempts",
        {
            "id": str(uuid.uuid4()),
            "register": shop.register_id,
            "amount": "5.00",
            "channel": "momo",
            "network": "mtn",
            "phone": PAYS,
        },
        format="json",
    )
    assert resp.json()["code"] == "provider_keys_unreadable"


# ---------------------------------------------------------------- secrets


def test_provider_keys_never_reach_the_logs(shop, caplog, settings):
    caplog.set_level(logging.DEBUG)
    cashier = shop.extra["cashier"]
    attempt = ask(cashier, shop)
    webhook(shop, attempt, secret="wrong")
    webhook(shop, attempt)
    status_of(cashier, attempt)
    settings.PAYMENTS_KEY = "changed"
    shop.client.post(f"/api/v1/payment-accounts/{shop.extra['account']['id']}/check")
    text = caplog.text + "".join(str(r.args) for r in caplog.records)
    assert SECRET not in text and WEBHOOK_SECRET not in text
