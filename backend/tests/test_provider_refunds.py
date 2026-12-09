"""Step 6.4 (doc 21 §5.4, D6-8): refunds through the provider.

Done when a verified payment is refunded after approval, and a refused refund is shown, never
marked done. Against the fake provider: refunds of payments whose customer number ends in 3 are
refused; others are processed at once in tests.
"""

import io
import uuid
from decimal import Decimal

import pytest
from django.core.management import call_command

from apps.audit.models import AuditEvent
from apps.payments import providers
from apps.payments.models import ProviderRefund
from apps.payments.providers.fake import FakeProvider
from apps.platform_core.context import tenant_context
from apps.sales.models import SaleRefund
from apps.sync.models import ConflictRecord

from .sync_helpers import Till, past, product
from .test_payments import PAYS, connect, status_of

pytestmark = pytest.mark.django_db

REFUSES = "0241234563"  # the fake provider refuses refunds of this customer's payments


@pytest.fixture
def shop(make_business):
    biz = make_business()
    assert connect(biz).status_code == 201
    biz.cashier = biz.add_staff("cashier", "branch", [biz.branch_id], name="Yaw Cashier")
    biz.supervisor = biz.add_staff("supervisor", "branch", [biz.branch_id], name="Ama Supervisor")
    biz.manager = biz.add_staff("branch_manager", "branch", [biz.branch_id], name="Kofi Manager")
    biz.milo = product(biz.client, "Milo", "46.00", stock=10, branch=biz.branch_id)
    biz.till = Till(biz.cashier, biz.register_id)
    return biz


def pay(shop, amount="46.00", phone=PAYS):
    resp = shop.cashier.post(
        "/api/v1/payment-attempts",
        {
            "id": str(uuid.uuid4()),
            "register": str(shop.register_id),
            "amount": amount,
            "channel": "momo",
            "network": "mtn",
            "phone": phone,
        },
        format="json",
    )
    assert resp.status_code == 201, resp.json()
    attempt = status_of(shop.cashier, resp.json())
    assert attempt["status"] == "succeeded"
    return attempt


def sold(shop, attempt, quantity=1, created_at=None):
    """A sale at the till paid by the provider payment, verified on sync."""
    event = shop.till.sale(
        [(shop.milo, quantity)],
        tenders=[("momo", attempt["confirmed_amount"][:-2], attempt["reference"])],
        created_at=created_at or past(1),
    )
    event["payload"]["sale"]["tenders"][0]["payment_attempt_id"] = attempt["id"]
    event["schema"] = 8
    # Backdated sales may be flagged for their price's age; they are still recorded.
    assert shop.till.push_one(event)["status"] in ("accepted", "accepted_with_conflict")
    return event


def through_provider(event, attempt, method="momo"):
    """Make every refund of a void or return event go back through the provider."""
    for refund in event["payload"][next(iter(event["payload"]))]["refunds"]:
        refund["method"] = method
        refund["payment_attempt_id"] = attempt["id"]
    event["schema"] = 3
    return event


def push(shop, event, capture):
    with capture(execute=True):  # the refund is sent once the reversal is saved
        result = shop.till.push_one(event)
    assert result["status"] in ("accepted", "accepted_with_conflict"), result
    return result


def refunds(shop):
    with tenant_context(shop.tenant_id):
        return list(ProviderRefund.objects.order_by("requested_at"))


def flags(shop):
    with tenant_context(shop.tenant_id):
        return sorted(ConflictRecord.objects.values_list("type", flat=True))


def look(shop, refund, client=None):
    resp = (client or shop.client).get(f"/api/v1/payment-refunds/{refund.pk}")
    assert resp.status_code == 200, resp.json()
    return resp.json()


def actions(shop):
    with tenant_context(shop.tenant_id):
        return list(
            AuditEvent.objects.filter(action__startswith="payments.refund")
            .order_by("seq")
            .values_list("action", flat=True)
        )


# ---------------------------------------------------------------- from a void or return


def test_a_void_within_the_rules_is_refunded_through_the_provider(
    shop, django_capture_on_commit_callbacks
):
    attempt = pay(shop)
    sale = sold(shop, attempt)
    push(shop, through_provider(shop.till.void(sale), attempt), django_capture_on_commit_callbacks)
    (refund,) = refunds(shop)
    assert refund.status == "pending"  # sent; the provider is processing it
    assert refund.amount == Decimal("46.00") and refund.source == "reversal"
    assert refund.provider_refund_id
    with tenant_context(shop.tenant_id):
        (sale_refund,) = SaleRefund.objects.all()
    assert str(sale_refund.payment_attempt_id) == attempt["id"]
    assert str(refund.sale_refund_id) == str(sale_refund.id)
    # The server asks the provider where it stands: only then is it refunded.
    assert look(shop, refund)["status"] == "processed"
    assert status_of(shop.client, attempt)["refundable"] == "0.0000"
    assert actions(shop) == [
        "payments.refund_requested",
        "payments.refund_sent",
        "payments.refunded",
    ]
    assert flags(shop) == []


def test_without_the_approval_the_rules_need_the_refund_waits_for_a_manager(
    shop, django_capture_on_commit_callbacks, monkeypatch
):
    attempt = pay(shop)
    sale = sold(shop, attempt, created_at=past(30))  # too late for a cashier's own void
    sent = []
    real = FakeProvider.refund
    monkeypatch.setattr(FakeProvider, "refund", lambda *a: sent.append(1) or real(*a))
    push(shop, through_provider(shop.till.void(sale), attempt), django_capture_on_commit_callbacks)
    (refund,) = refunds(shop)
    assert refund.status == "awaiting_approval"
    assert sent == []  # nothing goes to the provider before approval
    assert "reversal_not_approved" in flags(shop)
    # A cashier cannot approve it; a manager can.
    assert shop.cashier.post(f"/api/v1/payment-refunds/{refund.pk}/approve").status_code == 403
    with django_capture_on_commit_callbacks(execute=True):
        resp = shop.manager.post(f"/api/v1/payment-refunds/{refund.pk}/approve")
    assert resp.status_code == 200, resp.json()
    assert sent == [1]
    assert look(shop, refund)["status"] == "processed"
    assert look(shop, refund)["approved_by_name"] == "Kofi Manager"


def test_a_return_approved_by_a_supervisor_is_sent_at_once(
    shop, django_capture_on_commit_callbacks
):
    from .test_reversals import approve

    attempt = pay(shop, "92.00")
    sale = sold(shop, attempt, quantity=2, created_at=past(30))
    sale_id = sale["payload"]["sale"]["id"]
    ok = approve(shop, action="sales.refund", sale_id=sale_id, amount="46.00")
    event = through_provider(shop.till.return_items(sale, [(0, "1")], approvals=ok), attempt)
    push(shop, event, django_capture_on_commit_callbacks)
    (refund,) = refunds(shop)
    assert refund.status == "pending" and refund.amount == Decimal("46.00")
    assert refund.approval_ids == [ok[0]["request_id"]]  # the return's own approval
    assert status_of(shop.client, attempt)["refundable"] == "46.0000"  # partial refund


def test_a_refund_the_provider_refuses_is_shown_never_marked_done(
    shop, django_capture_on_commit_callbacks
):
    attempt = pay(shop, phone=REFUSES)
    sale = sold(shop, attempt)
    push(shop, through_provider(shop.till.void(sale), attempt), django_capture_on_commit_callbacks)
    (refund,) = refunds(shop)
    assert refund.status == "failed"
    assert refund.message == "The fake provider refused the refund."
    shown = shop.manager.get("/api/v1/payment-refunds?status=failed").json()["results"]
    assert [r["id"] for r in shown] == [str(refund.pk)]
    # Failed refunds use up nothing: the whole payment can still be refunded.
    assert status_of(shop.client, attempt)["refundable"] == "46.0000"
    # The manager closes it, saying what happened instead; it is never "processed".
    bad = shop.manager.post(
        f"/api/v1/payment-refunds/{refund.pk}/close", {"note": " "}, format="json"
    )
    assert bad.status_code == 400
    closed = shop.manager.post(
        f"/api/v1/payment-refunds/{refund.pk}/close",
        {"note": "Refunded in cash from the drawer"},
        format="json",
    ).json()
    assert closed["status"] == "cancelled" and closed["decision_note"].startswith("Refunded")
    assert "payments.refunded" not in actions(shop)


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"method": "card"}, "not card"),
        ({"amount": "50.00"}, "can still be refunded"),
        ({"attempt": "other"}, "not used for this sale"),
        ({"attempt": "unknown"}, "No payment"),
    ],
)
def test_a_refund_that_cannot_go_through_the_provider_is_flagged_and_nothing_sent(
    shop, django_capture_on_commit_callbacks, change, reason
):
    attempt = pay(shop)
    sale = sold(shop, attempt)
    target = attempt
    if change.get("attempt") == "other":
        target = pay(shop)  # confirmed, but on no sale
    elif change.get("attempt") == "unknown":
        target = {"id": str(uuid.uuid4())}
    event = through_provider(shop.till.void(sale), target, method=change.get("method", "momo"))
    if "amount" in change:
        event["payload"]["void"]["refunds"][0]["amount"] = change["amount"]
    push(shop, event, django_capture_on_commit_callbacks)
    assert refunds(shop) == []
    assert "provider_refund_problem" in flags(shop)
    with tenant_context(shop.tenant_id):
        problem = ConflictRecord.objects.get(type="provider_refund_problem")
    assert reason in problem.details["reason"]
    assert "another way" in problem.details["reason"]


def test_a_reversal_sent_again_refunds_once(shop, django_capture_on_commit_callbacks):
    attempt = pay(shop)
    sale = sold(shop, attempt)
    event = through_provider(shop.till.void(sale), attempt)
    push(shop, event, django_capture_on_commit_callbacks)
    with django_capture_on_commit_callbacks(execute=True):
        again = shop.till.push_one(event)
    assert again["status"] == "duplicate"
    assert len(refunds(shop)) == 1


def test_when_the_provider_cannot_be_reached_the_refund_is_sent_later(
    shop, django_capture_on_commit_callbacks, monkeypatch
):
    attempt = pay(shop)
    sale = sold(shop, attempt)

    def down(*args):
        raise providers.ProviderUnavailable("down")

    real = FakeProvider.refund
    monkeypatch.setattr(FakeProvider, "refund", down)
    push(shop, through_provider(shop.till.void(sale), attempt), django_capture_on_commit_callbacks)
    (refund,) = refunds(shop)
    assert refund.status == "to_send"
    assert "trying again" in refund.message
    monkeypatch.setattr(FakeProvider, "refund", real)
    call_command("check_payments", stdout=io.StringIO())
    with tenant_context(shop.tenant_id):
        refund.refresh_from_db()
    assert refund.status in ("pending", "processed")


# ---------------------------------------------------------------- payments on no sale


def test_a_manager_refunds_a_payment_that_was_on_no_sale(shop, django_capture_on_commit_callbacks):
    attempt = pay(shop)
    url = f"/api/v1/payment-attempts/{attempt['id']}/refund"
    body = {"amount": "46.00", "reason": "Paid twice; the sale was paid in cash"}
    assert shop.cashier.post(url, body, format="json").status_code == 403
    too_much = shop.manager.post(url, {**body, "amount": "46.01"}, format="json")
    assert too_much.status_code == 400 and too_much.json()["code"] == "invalid_amount"
    with django_capture_on_commit_callbacks(execute=True):
        resp = shop.manager.post(url, body, format="json")
    assert resp.status_code == 201, resp.json()
    refund = resp.json()
    assert refund["source"] == "not_used" and refund["approved_by_name"] == "Kofi Manager"
    assert shop.manager.get(f"/api/v1/payment-refunds/{refund['id']}").json()["status"] == (
        "processed"
    )
    again = shop.manager.post(url, {**body, "amount": "1.00"}, format="json")
    assert again.status_code == 400  # nothing left to refund


def test_a_payment_on_a_sale_is_refunded_at_the_till_not_here(shop):
    attempt = pay(shop)
    sold(shop, attempt)
    resp = shop.manager.post(
        f"/api/v1/payment-attempts/{attempt['id']}/refund",
        {"amount": "46.00", "reason": "x"},
        format="json",
    )
    assert resp.status_code == 409 and resp.json()["code"] == "payment_already_used"


def test_nobody_approves_their_own_refund(shop):
    from apps.accounts.models import Membership
    from apps.payments import services

    attempt = pay(shop)
    sale = sold(shop, attempt)
    manager_id = shop.manager.get("/api/v1/auth/me").json()["membership_id"]
    with tenant_context(shop.tenant_id):
        manager = Membership.objects.get(pk=manager_id)
        refund, problem = services.refund_for_reversal(
            attempt["id"],
            sale_id=sale["payload"]["sale"]["id"],
            reversal_id=uuid.uuid4(),
            sale_refund_id=uuid.uuid4(),
            method="momo",
            amount=Decimal("46.00"),
            reason="R-1: test",
            actor=manager,
            approved=False,
            approval_ids=[],
        )
    assert problem == "" and refund.status == "awaiting_approval"
    resp = shop.manager.post(f"/api/v1/payment-refunds/{refund.pk}/approve")
    assert resp.status_code == 400 and resp.json()["code"] == "self_approval"
    assert shop.client.post(f"/api/v1/payment-refunds/{refund.pk}/approve").status_code == 200


# ---------------------------------------------------------------- on the Payments page


def page(client, key):
    resp = client.get(f"/api/v1/reports/payments/{key}")
    assert resp.status_code == 200, resp.json()
    return resp.json()


def test_the_payments_page_lists_refunds_with_their_own_status(
    shop, django_capture_on_commit_callbacks
):
    attempt = pay(shop, phone=REFUSES)
    sale = sold(shop, attempt)
    push(shop, through_provider(shop.till.void(sale), attempt), django_capture_on_commit_callbacks)
    loose = pay(shop, amount="20.00")
    rows = page(shop.manager, "not-used")["rows"]
    (row,) = [r for r in rows if r["_id"] == loose["id"]]
    assert row["_actions"] == ["attach", "refund"] and row["_refundable"] == "20.0000"

    with django_capture_on_commit_callbacks(execute=True):
        shop.manager.post(
            f"/api/v1/payment-attempts/{loose['id']}/refund",
            {"amount": "5.00", "reason": "Overpaid"},
            format="json",
        )
    (row,) = [r for r in page(shop.manager, "not-used")["rows"] if r["_id"] == loose["id"]]
    assert row["_actions"] == ["refund"] and row["refunded"] is not None  # no attach once refunded

    shown = {r["source"]: r for r in page(shop.manager, "refunds")["rows"]}
    refused = shown["Void or return"]
    assert refused["status"] == "Refused by the provider: The fake provider refused the refund."
    assert (
        refused["_actions"] == ["close"]
        and refused["sale"] == sale["payload"]["sale"]["receipt_no"]
    )
    assert shown["Paid, not used"]["approved_by"] == "Kofi Manager"
    assert (
        "Refunded" in shown["Paid, not used"]["status"]
        or "processing" in (shown["Paid, not used"]["status"])
    )
