"""Step 6.5 (doc 21 §5.5): the Payments page. Done when confirmed, recorded, paid-not-used,
waiting and settlements match the records, with CSV; attaching a payment is audited and never
changes the sale; settlement differences are listed and nothing is changed to make them match.
"""

import csv
import io
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.payments import services
from apps.payments.models import PaymentAttempt, ProviderSettlement
from apps.platform_core.context import tenant_context
from apps.sales.models import SaleTender

from .sync_helpers import Till, product
from .test_payments import MISMATCH, NO_ANSWER, PAYS, actions, ask, connect, status_of

pytestmark = pytest.mark.django_db


@pytest.fixture
def shop(make_business):
    biz = make_business()
    assert connect(biz).status_code == 201
    biz.extra["cashier"] = biz.add_staff("cashier", "branch", [biz.branch_id])
    return biz


def report(client, key, **params):
    resp = client.get(f"/api/v1/reports/payments/{key}", params)
    assert resp.status_code == 200, resp.json()
    return resp.json()


def paid(biz, phone=PAYS, amount="46.00"):
    attempt = ask(biz.extra["cashier"], biz, phone=phone, amount=amount)
    return status_of(biz.extra["cashier"], attempt)


def a_sale(biz, tenders=None):
    till = biz.extra.setdefault("till", Till(biz.client, biz.register_id))
    item = product(biz.client, name="Milo", price="46.00", stock=10, branch=biz.branch_id)
    pushed = till.push_one(till.sale([(item, 1)], tenders=tenders or [("cash", "46.00")]))
    assert pushed["status"] == "accepted", pushed
    return pushed["sale_id"]


def receipt_of(biz, sale_id):
    return biz.client.get(f"/api/v1/sales/{sale_id}").json()["receipt_no"]


# ---------------------------------------------------------------- the lists


def test_payments_through_the_provider_are_listed_with_what_confirmed_them(shop):
    ok = paid(shop)
    paid(shop, phone=MISMATCH)
    waiting = ask(shop.extra["cashier"], shop, phone=NO_ANSWER, amount="10.00")
    table = report(shop.client, "provider-payments")
    rows = {r["reference"]: r for r in table["rows"]}
    assert rows[ok["reference"]]["status"] == "Paid, confirmed"
    assert rows[ok["reference"]]["confirmed"] == "46.00"
    assert rows[ok["reference"]]["confirmed_by"] == "Server check"
    assert rows[ok["reference"]]["sale"] == "Not used"
    assert rows[ok["reference"]]["_actions"] == ["attach"]
    assert rows[ok["reference"]]["customer"] == "024****561"
    mismatch = next(r for r in table["rows"] if r["status"].startswith("Different amount"))
    assert mismatch["confirmed"] is None and "45.00" in mismatch["status"]
    assert rows[waiting["reference"]]["_actions"] == ["check"]
    # Only what the provider confirmed for the amount asked adds up.
    assert table["totals"]["confirmed"] == "46.00"
    assert table["totals"]["fee"] is None  # the fake provider reports none: blank, not 0.00

    by_day = report(shop.client, "by-day")["rows"]
    assert len(by_day) == 1
    assert by_day[0]["count"] == 1 and by_day[0]["confirmed"] == "46.00"
    assert by_day[0]["not_used"] == 1 and by_day[0]["not_paid"] == 1


def test_recorded_payments_are_listed_as_not_confirmed(shop):
    a_sale(shop, tenders=[("momo", "46.00", "MOMO-REF-1")])
    a_sale(shop)  # cash: not listed
    rows = report(shop.client, "recorded")["rows"]
    assert len(rows) == 1
    assert rows[0]["method"] == "Mobile money"
    assert rows[0]["amount"] == "46.00"
    assert rows[0]["reference"] == "MOMO-REF-1"
    assert rows[0]["for"].startswith("Sale ")
    with tenant_context(shop.tenant_id):
        assert SaleTender.objects.filter(verification="recorded").count() == 1


def test_paid_not_used_and_still_waiting(shop):
    ok = paid(shop)
    stuck = ask(shop.extra["cashier"], shop, phone=NO_ANSWER, amount="10.00")
    assert [r["reference"] for r in report(shop.client, "not-used")["rows"]] == [ok["reference"]]
    # Waiting lists only payments the till has stopped waiting for (after 3 minutes).
    assert report(shop.client, "waiting")["rows"] == []
    with tenant_context(shop.tenant_id):
        PaymentAttempt.objects.filter(pk=stuck["id"]).update(
            till_timeout_at=timezone.now() - timedelta(seconds=1)
        )
    (row,) = report(shop.client, "waiting")["rows"]
    assert row["_id"] == stuck["id"] and row["_actions"] == ["check"]
    checked = shop.client.post(f"/api/v1/payment-attempts/{stuck['id']}/check")
    assert checked.status_code == 200 and checked.json()["status"] == "pending"


def test_the_csv_is_the_same_table_without_the_buttons(shop):
    paid(shop)
    table = report(shop.client, "provider-payments")
    resp = shop.client.get("/api/v1/reports/payments/provider-payments", {"download": "csv"})
    assert resp.status_code == 200
    lines = list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))
    assert lines[0] == [c["label"] for c in table["columns"]]
    assert len(lines) == 1 + len(table["rows"]) + 1  # header, rows, totals
    assert "_actions" not in resp.content.decode() and "attach" not in lines[1]


# ---------------------------------------------------------------- attaching


def test_a_manager_attaches_a_payment_to_its_sale_and_it_is_audited(shop):
    ok = paid(shop)
    sale_id = a_sale(shop, tenders=[("momo", "46.00")])
    before = shop.client.get(f"/api/v1/sales/{sale_id}").json()
    manager = shop.add_staff("branch_manager", "branch", [shop.branch_id])
    resp = manager.post(
        f"/api/v1/sales/{sale_id}/attach-payment",
        {"payment": ok["id"], "reason": "Customer paid by prompt; cashier typed it in."},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    assert resp.json()["receipt_no"] == receipt_of(shop, sale_id)
    # The sale's own record is unchanged.
    assert shop.client.get(f"/api/v1/sales/{sale_id}").json() == before
    assert report(shop.client, "not-used")["rows"] == []
    row = report(shop.client, "provider-payments")["rows"][0]
    assert row["sale"] == f"{before['receipt_no']} (attached by a manager)"
    assert row["_actions"] == []
    assert actions(shop)[-1] == "payments.attached"
    again = manager.post(
        f"/api/v1/sales/{sale_id}/attach-payment",
        {"payment": ok["id"], "reason": "Twice"},
        format="json",
    )
    assert again.status_code == 409 and again.json()["code"] == "payment_already_used"


@pytest.mark.parametrize(
    "phone, code", [(NO_ANSWER, "payment_not_paid"), (MISMATCH, "payment_not_paid")]
)
def test_only_a_confirmed_payment_can_be_attached(shop, phone, code):
    attempt = paid(shop, phone=phone)
    sale_id = a_sale(shop)
    resp = shop.client.post(
        f"/api/v1/sales/{sale_id}/attach-payment",
        {"payment": attempt["id"], "reason": "Test"},
        format="json",
    )
    assert resp.status_code == 409 and resp.json()["code"] == code


def test_attaching_needs_a_reason_and_the_permission(shop):
    ok = paid(shop)
    sale_id = a_sale(shop)
    blank = shop.client.post(
        f"/api/v1/sales/{sale_id}/attach-payment",
        {"payment": ok["id"], "reason": " "},
        format="json",
    )
    assert blank.status_code == 400
    cashier = shop.extra["cashier"]
    refused = cashier.post(
        f"/api/v1/sales/{sale_id}/attach-payment",
        {"payment": ok["id"], "reason": "Mine"},
        format="json",
    )
    assert refused.status_code == 403
    with tenant_context(shop.tenant_id):
        assert PaymentAttempt.objects.get(pk=ok["id"]).used_sale_id is None


def test_a_payment_of_another_branch_cannot_be_attached_by_a_branch_manager(shop):
    branch = shop.client.post("/api/v1/branches", {"code": "B2", "name": "Kumasi"}, format="json")
    register = shop.client.post(
        "/api/v1/registers",
        {"branch": branch.json()["id"], "code": "K1", "name": "Kumasi 1"},
        format="json",
    ).json()["id"]
    theirs = ask(shop.client, shop, register=register)
    status_of(shop.client, theirs)
    sale_id = a_sale(shop)
    manager = shop.add_staff("branch_manager", "branch", [shop.branch_id])
    resp = manager.post(
        f"/api/v1/sales/{sale_id}/attach-payment",
        {"payment": theirs["id"], "reason": "Not mine"},
        format="json",
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------- settlements


def _fetch(client, days_back=3):
    today = timezone.localdate()
    return client.post(
        "/api/v1/payment-settlements/fetch",
        {
            "date_from": str(today - timedelta(days=days_back)),
            "date_to": str(today + timedelta(days=1)),
        },
        format="json",
    )


def test_settlements_are_fetched_and_match_the_payments(shop):
    paid(shop)
    paid(shop, amount="20.00")
    resp = _fetch(shop.client)
    assert resp.status_code == 200, resp.json()
    assert resp.json() == {"new": 1, "changed": 0, "unchanged": 0, "errors": []}
    (row,) = report(shop.client, "settlements")["rows"]
    assert row["payments"] == 2 and row["gross"] == "66.00" and row["net"] == "66.00"
    assert row["fees"] is None  # not reported by the provider: we invent none
    assert row["differences"] == 0
    assert report(shop.client, "settlement-differences")["rows"] == []
    # Fetching again changes nothing.
    assert _fetch(shop.client).json()["unchanged"] == 1
    assert actions(shop).count("payments.settlements_fetched") == 2


def test_differences_are_listed_and_nothing_is_changed_to_match(shop):
    paid(shop)
    mismatch = paid(shop, phone=MISMATCH)  # the fake provider pays out 45.00 for it
    _fetch(shop.client)
    rows = report(shop.client, "settlement-differences")["rows"]
    assert [(r["reference"], r["settled"], r["ours"]) for r in rows] == [
        (mismatch["reference"], "45.00", "46.00")
    ]
    assert rows[0]["what"].startswith("Settled, but the payment here is")
    with tenant_context(shop.tenant_id):
        assert PaymentAttempt.objects.get(pk=mismatch["id"]).status == "mismatch"
    assert report(shop.client, "settlements")["rows"][0]["differences"] == 1


def test_a_settlement_the_provider_changes_is_updated_and_audited(shop):
    paid(shop)
    _fetch(shop.client)
    paid(shop, amount="5.00")  # same day: the provider's settlement now has two payments
    assert _fetch(shop.client).json()["changed"] == 1
    assert actions(shop)[-1] == "payments.settlements_fetched"
    assert "payments.settlement_changed" in actions(shop)
    with tenant_context(shop.tenant_id):
        assert ProviderSettlement.objects.get().payment_count == 2


def test_a_confirmed_payment_missing_from_settlements_is_listed(shop):
    ok = paid(shop)
    with tenant_context(shop.tenant_id):
        PaymentAttempt.objects.filter(pk=ok["id"]).update(
            verified_at=timezone.now() - timedelta(days=3),
            requested_at=timezone.now() - timedelta(days=3),
        )
    today = timezone.localdate()
    rows = report(
        shop.client,
        "settlement-differences",
        **{"from": str(today - timedelta(days=4)), "to": str(today)},
    )["rows"]
    assert [r["reference"] for r in rows] == [ok["reference"]]
    assert "in no settlement" in rows[0]["what"]


def test_settlements_need_the_whole_business(shop):
    manager = shop.add_staff("branch_manager", "branch", [shop.branch_id])
    refused = _fetch(manager)
    assert refused.status_code == 403 and refused.json()["code"] == "whole_business_only"
    paid(shop)
    _fetch(shop.client)
    table = report(manager, "settlements")
    assert table["rows"] == [] and "whole business" in table["notes"][0]


def test_fetching_more_than_a_year_is_refused(shop):
    resp = shop.client.post(
        "/api/v1/payment-settlements/fetch",
        {"date_from": "2025-01-01", "date_to": "2026-06-01"},
        format="json",
    )
    assert resp.json()["code"] == "period_too_long"


def test_a_branch_manager_sees_only_their_branches_payments(shop):
    branch = shop.client.post("/api/v1/branches", {"code": "B2", "name": "Kumasi"}, format="json")
    register = shop.client.post(
        "/api/v1/registers",
        {"branch": branch.json()["id"], "code": "K1", "name": "Kumasi 1"},
        format="json",
    ).json()["id"]
    mine = paid(shop)
    theirs = ask(shop.client, shop, register=register)
    manager = shop.add_staff("branch_manager", "branch", [shop.branch_id])
    refs = {r["reference"] for r in report(manager, "provider-payments")["rows"]}
    assert refs == {mine["reference"]}
    assert theirs["reference"] not in refs


def test_services_never_change_a_payment_when_fetching(shop):
    ok = paid(shop)
    with tenant_context(shop.tenant_id):
        before = PaymentAttempt.objects.get(pk=ok["id"]).updated_at
        services.fetch_settlements(
            actor=None,
            since=timezone.localdate() - timedelta(days=1),
            until=timezone.localdate() + timedelta(days=1),
        )
        assert PaymentAttempt.objects.get(pk=ok["id"]).updated_at == before


def test_fees_the_provider_reports_are_shown_and_added_up(shop, monkeypatch):
    """Fees come only from the provider's own figure (here a made-up example of 0.90)."""
    from decimal import Decimal

    from apps.payments.providers.fake import FakeProvider

    original = FakeProvider.verify

    def with_fee(self, attempt, credentials):
        result = original(self, attempt, credentials)
        result.fee = Decimal("0.90")
        return result

    monkeypatch.setattr(FakeProvider, "verify", with_fee)
    paid(shop)
    table = report(shop.client, "provider-payments")
    assert table["rows"][0]["fee"] == "0.90" and table["totals"]["fee"] == "0.90"
    assert report(shop.client, "by-day")["rows"][0]["fees"] == "0.90"
