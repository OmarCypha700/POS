"""Step 3.5: the daily summary (doc 13 §3; exit criterion 2).

The rule is shared with the device through golden vectors; the server's summary equals the
sum of the day's records, placed by device time in the business's timezone.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from django.conf import settings

from apps.organisations.models import Organisation
from apps.platform_core.context import tenant_context
from apps.reporting.calc import summarise
from apps.reporting.services import day_bounds

from .sync_helpers import Till, product

VECTORS = json.loads(
    (Path(settings.CONTRACTS_DIR) / "test-vectors" / "daily-summary.json").read_text("utf-8")
)["cases"]


@pytest.mark.parametrize("case", VECTORS, ids=[c["name"] for c in VECTORS])
def test_daily_summary_vector(case):
    result = summarise(
        currency=case["currency"],
        sales=case["sales"],
        payments=case["payments"],
        expenses=case["expenses"],
        reversals=case.get("reversals", []),
    )
    assert result == case["expected"]


def test_day_bounds_follow_the_timezone():
    start, end = day_bounds(datetime(2026, 12, 2).date(), "Africa/Accra")
    assert (start.astimezone(UTC).isoformat(), end - start) == (
        "2026-12-02T00:00:00+00:00",
        timedelta(days=1),
    )
    start, _ = day_bounds(datetime(2026, 12, 2).date(), "Asia/Tokyo")
    assert start.astimezone(UTC).isoformat() == "2026-12-01T15:00:00+00:00"


@pytest.fixture
def shop(make_business):
    biz = make_business()
    milo = product(
        biz.client, "Milo 400g", "35.00", stock=50, branch=biz.branch_id, cost_price="25.00"
    )
    soap = product(biz.client, "Key Soap", "6.50", stock=50, branch=biz.branch_id)  # no cost
    return biz, Till(biz.client, biz.register_id), milo, soap


def summary(client, **params):
    resp = client.get("/api/v1/reports/daily-summary", params)
    assert resp.status_code == 200, resp.json()
    return resp.json()


@pytest.mark.django_db
def test_an_offline_day_adds_up_on_the_server(shop):
    biz, t, milo, soap = shop
    new = t.customer("Ama")
    ama = new["payload"]["customer"]["id"]
    results = t.push(
        new,
        t.sale([(milo, 2)], tenders=[("cash", "100.00")]),  # change 30.00
        t.sale([(milo, 1), (soap, 1)], tenders=[("momo", "20.00"), ("cash", "25.00")]),
        t.sale([(milo, 2)], tenders=[("cash", "20.00"), ("credit", "50.00")], customer_id=ama),
        t.payment(ama, "30.00", method="cash"),
        t.payment(ama, "10.00", method="momo", reference="MP1"),
        t.expense("15.00"),
        t.expense("120.00", method="momo"),
    )["results"]
    assert all(r["status"] == "accepted" for r in results), results
    day = summary(biz.client)
    assert day["sales"] == {"count": 3, "total": "181.50"}
    # cash: 70.00 + 21.50 (25.00 - 3.50 change) + 20.00
    assert day["takings"] == {
        "cash": "111.50",
        "momo": "20.00",
        "card": "0.00",
        "bank_transfer": "0.00",
        "credit": "50.00",
    }
    assert day["credit_given"] == "50.00"
    assert day["debts_collected"]["total"] == "40.00"
    assert day["money_in"]["by_method"]["cash"] == "141.50"
    assert day["money_in"]["total"] == "171.50"
    assert day["expenses"]["total"] == "135.00"
    assert day["cash_expected"] == "126.50"  # 141.50 cash in - 15.00 cash expense
    # Milo: 5 sold x (35 - 25) = 50.00; the soap has no cost price.
    assert day["gross_profit"] == {
        "amount": "50.00",
        "revenue_counted": "175.00",
        "lines_without_cost": 1,
        "estimate_partial": True,
    }
    assert (day["timezone"], day["currency"]) == ("Africa/Accra", "GHS")
    # This device's records are the whole day here, so filtering by it changes nothing.
    device_id = biz.client.get("/api/v1/auth/me").json()["device"]["id"]
    mine = summary(biz.client, device=device_id)
    assert {k: v for k, v in mine.items() if k != "device"} == {
        k: v for k, v in day.items() if k != "device"
    }


@pytest.mark.django_db
def test_records_are_placed_by_device_time_in_the_business_timezone(shop):
    biz, t, milo, _soap = shop
    with tenant_context(biz.tenant_id):
        Organisation.objects.update(timezone="Asia/Tokyo")
    # 16:00 UTC on 1 Dec is 01:00 on 2 Dec in Tokyo.
    t.push_one(t.sale([(milo, 1)], created_at=datetime(2026, 12, 1, 16, 0, tzinfo=UTC)))
    t.push_one(t.expense("5.00", created_at=datetime(2026, 12, 1, 14, 59, tzinfo=UTC)))
    dec1 = summary(biz.client, date="2026-12-01")
    dec2 = summary(biz.client, date="2026-12-02")
    assert (dec1["sales"]["count"], dec1["expenses"]["total"]) == (0, "5.00")
    assert (dec2["sales"]["count"], dec2["expenses"]["total"]) == (1, "0.00")
    assert dec2["from"].startswith("2026-12-02T00:00:00+09:00")


@pytest.mark.django_db
def test_rejected_events_are_not_counted(shop):
    biz, t, _milo, _soap = shop
    bad = t.expense("5.00")
    bad["payload"]["expense"]["currency"] = "USD"
    assert t.push_one(bad)["status"] == "rejected"
    assert summary(biz.client)["expenses"]["count"] == 0


@pytest.mark.django_db
def test_who_may_see_the_summary(shop):
    biz, t, milo, _soap = shop
    t.push_one(t.sale([(milo, 1)]))
    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    assert cashier.get("/api/v1/reports/daily-summary").status_code == 403
    supervisor = biz.add_staff("supervisor", "branch", [biz.branch_id])
    assert summary(supervisor)["sales"]["count"] == 1
    other = biz.client.post(
        "/api/v1/branches", {"code": "KSI", "name": "Kumasi"}, format="json"
    ).json()
    manager = biz.add_staff("branch_manager", "branch", [other["id"]])
    assert summary(manager)["sales"]["count"] == 0
    outside = manager.get("/api/v1/reports/daily-summary", {"branch": biz.branch_id})
    assert outside.status_code == 404
    assert summary(biz.client, branch=other["id"])["sales"]["count"] == 0
    assert summary(biz.client, branch=biz.branch_id)["sales"]["count"] == 1


@pytest.mark.django_db
def test_bad_parameters_are_refused(shop):
    biz, _t, _milo, _soap = shop
    assert biz.client.get("/api/v1/reports/daily-summary", {"date": "today"}).status_code == 400
    assert biz.client.get("/api/v1/reports/daily-summary", {"device": "x"}).status_code == 400


@pytest.mark.django_db
def test_default_is_today_in_the_business_timezone(shop):
    biz, _t, _milo, _soap = shop
    assert summary(biz.client)["date"] == datetime.now(UTC).date().isoformat()  # Accra = UTC
