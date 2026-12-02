"""Step 3.1: payment methods other than cash, and split payments (doc 13 §4.1, §4.3).

MoMo, card and bank transfer are RECORDED by the cashier, never verified by the server.
A sale is still never refused for a payment problem; odd payments are flagged."""

import pytest

from .sync_helpers import Till, product

pytestmark = pytest.mark.django_db


@pytest.fixture
def till(make_business):
    biz = make_business()
    milo = product(biz.client, "Milo 400g", "37.50", stock=20, branch=biz.branch_id)
    return biz, Till(biz.client, biz.register_id), milo


def sale_detail(biz, result):
    return biz.client.get(f"/api/v1/sales/{result['sale_id']}").json()


def test_momo_sale_is_recorded_not_verified_with_its_reference(till):
    biz, t, milo = till
    result = t.push_one(t.sale([(milo, 1)], tenders=[("momo", "37.50", "MP240101.1234.A5")]))
    assert result["status"] == "accepted", result
    sale = sale_detail(biz, result)
    (tender,) = sale["tenders"]
    assert tender["method"] == "momo"
    assert tender["amount"] == "37.5000"
    assert tender["change"] == "0.0000"
    assert tender["reference"] == "MP240101.1234.A5"
    assert tender["verification"] == "recorded"
    assert sale["tendered_total"] == "37.5000"
    assert sale["change_total"] == "0.0000"


def test_split_payment_gives_change_only_from_cash(till):
    biz, t, milo = till
    event = t.sale([(milo, 1)], tenders=[("momo", "20.00"), ("cash", "20.00")])
    result = t.push_one(event)
    assert result["status"] == "accepted", result
    sale = sale_detail(biz, result)
    by_method = {x["method"]: x for x in sale["tenders"]}
    assert by_method["momo"]["change"] == "0.0000"
    assert by_method["cash"]["change"] == "2.5000"
    assert by_method["cash"]["verification"] == "not_required"
    assert sale["change_total"] == "2.5000"
    assert sale["tendered_total"] == "40.0000"


def test_card_bank_and_cash_together(till):
    biz, t, milo = till
    event = t.sale(
        [(milo, 2)], tenders=[("card", "50.00"), ("bank_transfer", "20.00"), ("cash", "5.00")]
    )
    result = t.push_one(event)
    assert result["status"] == "accepted", result
    methods = sorted(x["method"] for x in sale_detail(biz, result)["tenders"])
    assert methods == ["bank_transfer", "card", "cash"]


def test_short_split_payment_is_recorded_and_flagged(till):
    biz, t, milo = till
    result = t.push_one(t.sale([(milo, 1)], tenders=[("momo", "20.00"), ("cash", "10.00")]))
    assert result["status"] == "accepted_with_conflict"
    assert [c["type"] for c in result["conflicts"]] == ["payment_short"]


def test_card_paying_more_than_the_total_is_flagged_and_gives_no_change(till):
    biz, t, milo = till
    result = t.push_one(t.sale([(milo, 1)], tenders=[("card", "40.00")]))
    assert result["status"] == "accepted_with_conflict"
    assert [c["type"] for c in result["conflicts"]] == ["non_cash_overpaid"]
    assert sale_detail(biz, result)["change_total"] == "0.0000"


@pytest.mark.parametrize(
    "tender",
    [
        {"method": "cheque", "amount": "37.50"},  # unknown method
        {"method": "momo", "amount": "0.00"},  # zero payment
        {"method": "momo", "amount": "37.50", "reference": "x" * 101},  # reference too long
    ],
)
def test_malformed_tenders_are_rejected_and_kept_on_the_device(till, tender):
    _biz, t, milo = till
    event = t.sale([(milo, 1)], tenders=[("cash", "37.50")])
    event["payload"]["sale"]["tenders"] = [{"id": event["event_id"], **tender}]
    result = t.push_one(event)
    assert result["status"] == "rejected"
    assert result["error_code"] == "invalid_event"


def test_v2_events_queued_by_older_apps_are_still_accepted(till):
    biz, t, milo = till
    member = biz.client.get("/api/v1/auth/me").json()["membership_id"]
    event = t.sale([(milo, 1)], tendered="50.00", seller=member)
    assert event["schema"] == 2
    result = t.push_one(event)
    assert result["status"] == "accepted"
    (tender,) = sale_detail(biz, result)["tenders"]
    assert (tender["method"], tender["change"], tender["verification"]) == (
        "cash",
        "12.5000",
        "not_required",
    )


def test_v2_events_may_not_use_other_methods(till):
    _biz, t, milo = till
    member = t.client.get("/api/v1/auth/me").json()["membership_id"]
    event = t.sale([(milo, 1)], seller=member)
    event["payload"]["sale"]["tenders"][0]["method"] = "momo"
    assert t.push_one(event)["status"] == "rejected"
