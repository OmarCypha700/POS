"""Step 4.9: core reports and CSV. Exit criterion: each report equals the sum of its records,
and the CSV matches the screen. The figures also agree with the daily summary."""

import csv
import io
from decimal import Decimal

import pytest

from apps.inventory.models import StockLevel, StockMovement
from apps.platform_core.context import tenant_context

from .sync_helpers import Till, product

pytestmark = pytest.mark.django_db


@pytest.fixture
def shop(make_business):
    """A day's trading: discounts, MoMo, credit, a return, a void, a shift."""
    biz = make_business()
    biz.cashier = biz.add_staff("cashier", "branch", [biz.branch_id], name="Yaw Cashier")
    drinks = biz.client.post("/api/v1/categories", {"name": "Drinks"}, format="json").json()
    biz.milo = product(
        biz.client,
        "Milo",
        "35.00",
        stock=20,
        branch=biz.branch_id,
        cost_price="28.50",
        category=drinks["id"],
    )
    biz.sugar = product(biz.client, "Sugar", "12.00", stock=20, branch=biz.branch_id)  # no cost
    owner_till = Till(biz.client, biz.register_id)
    customer = owner_till.customer("Ama", phone="0244000111")
    pushed = owner_till.push_one(customer)
    assert pushed["status"] == "accepted", pushed
    till = Till(biz.cashier, biz.register_id)
    opened = till.open_shift("100.00")
    shift_id = opened["payload"]["shift"]["id"]
    pushed = till.push_one(opened)
    assert pushed["status"] == "accepted", pushed
    customer_id = customer["payload"]["customer"]["id"]
    sales = [
        till.sale([(biz.milo, 2), (biz.sugar, 1)], tendered="100.00", shift_id=shift_id),
        till.sale(
            [(biz.milo, 1, {"discount": {"type": "percent", "value": "4"}})],
            sale_discount={"type": "amount", "value": "0.50"},
            shift_id=shift_id,
        ),
        till.sale([(biz.sugar, 3)], tenders=[("momo", "36.00", "MP1")], shift_id=shift_id),
        till.sale(
            [(biz.milo, 1)],
            tenders=[("credit", "35.00")],
            customer_id=customer_id,
            shift_id=shift_id,
        ),
        till.sale([(biz.sugar, 1)], shift_id=shift_id),
    ]
    for sale in sales:
        assert till.push_one(sale)["status"].startswith("accepted")  # flags are fine here
    for event in (
        owner_till.return_items(sales[0], [(0, 1)], shift_id=shift_id),
        owner_till.void(sales[4], shift_id=shift_id),
    ):
        pushed = owner_till.push_one(event)
        assert pushed["status"].startswith("accepted"), pushed
    closed = till.close_shift(shift_id, counted="200.00", expected="200.00")
    assert till.push_one(closed)["status"].startswith("accepted")
    biz.sales = sales
    return biz


def report(client, key, kind="sales", **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    resp = client.get(f"/api/v1/reports/{kind}/{key}?{query}")
    assert resp.status_code == 200, resp.content
    return resp.json()


def money(value):
    return Decimal(value or "0")


def column_sum(data, key):
    return sum((money(r[key]) for r in data["rows"] if r[key] not in (None, "")), Decimal(0))


def assert_totals_are_row_sums(data):
    for column in data["columns"]:
        key = column["key"]
        if data["totals"] and key in data["totals"] and column["kind"] in ("money", "quantity"):
            assert money(data["totals"][key]) == column_sum(data, key), key
        if data["totals"] and key in data["totals"] and column["kind"] == "count":
            assert data["totals"][key] == sum(r[key] for r in data["rows"]), key


def test_sales_reports_add_up_and_agree_with_the_daily_summary(shop):
    summary = shop.client.get("/api/v1/reports/daily-summary").json()
    by_product = report(shop.client, "by-product")
    assert_totals_are_row_sums(by_product)
    totals = by_product["totals"]
    assert money(totals["sales"]) == money(summary["sales"]["total"])
    assert money(totals["refunds"]) == money(summary["refunds"]["total"]) > 0
    assert money(totals["net"]) == money(summary["net_sales"])
    assert money(totals["discounts"]) == money(summary["discounts"])
    # Profit: the same estimate as the summary (Sugar has no cost and is left out).
    assert money(totals["profit"]) == money(summary["gross_profit"]["amount"])
    rows = {(r["product"], r["size"]): r for r in by_product["rows"]}
    milo = rows[("Milo", "")]
    assert milo["category"] == "Drinks" and milo["sold"] == "4" and milo["returned"] == "1"
    assert (
        rows[("Sugar", "")]["profit"] is None and rows[("Sugar", "")]["category"] == "No category"
    )
    assert any("no cost price" in n for n in by_product["notes"])

    for key in ("by-category", "by-staff", "by-till", "by-day"):
        data = report(shop.client, key)
        assert_totals_are_row_sums(data)
        for figure in ("sales", "refunds", "net", "discounts"):
            assert money(data["totals"][figure]) == money(totals[figure]), (key, figure)
    staff = {r["staff"]: r for r in report(shop.client, "by-staff")["rows"]}
    assert staff["Yaw Cashier"]["sales_count"] == 5
    owner = next(r for name, r in staff.items() if name != "Yaw Cashier")
    assert (owner["sales_count"], owner["voids"], owner["returns"]) == (0, 1, 1)


def test_payment_methods_match_the_summary(shop):
    summary = shop.client.get("/api/v1/reports/daily-summary").json()
    data = report(shop.client, "payment-methods")
    assert_totals_are_row_sums(data)
    rows = {r["method"]: r for r in data["rows"]}
    assert money(rows["Cash"]["takings"]) == money(summary["takings"]["cash"])
    assert money(rows["Mobile money"]["takings"]) == Decimal("36.00")
    assert money(rows["On credit"]["takings"]) == money(summary["credit_given"])
    assert rows["On credit"]["money_in"] is None
    assert money(data["totals"]["money_in"]) == money(summary["money_in"]["total"])


def test_record_lists_discounts_voids_returns_and_shifts(shop):
    discounts = report(shop.client, "discounts")
    assert len(discounts["rows"]) == 1
    assert discounts["rows"][0]["receipt"] == shop.sales[1]["payload"]["sale"]["receipt_no"]
    assert discounts["rows"][0]["staff"] == "Yaw Cashier"
    reversals = report(shop.client, "voids-and-returns")
    assert sorted(r["kind"] for r in reversals["rows"]) == ["Return", "Void"]
    assert_totals_are_row_sums(reversals)
    void = next(r for r in reversals["rows"] if r["kind"] == "Void")
    assert void["sale_receipt"] == shop.sales[4]["payload"]["sale"]["receipt_no"]
    assert void["how"] == "Cash 12.00"
    shifts = report(shop.client, "shifts")
    (shift,) = shifts["rows"]
    assert shift["status"] == "Closed" and shift["float"] == "100.00"
    assert shift["opened_by"] == "Yaw Cashier"
    assert money(shift["difference"]) == money(shift["counted"]) - money(shift["expected"])


def test_csv_is_the_same_table_as_the_screen(shop):
    for kind, key in (
        ("sales", "by-product"),
        ("sales", "voids-and-returns"),
        ("stock", "on-hand"),
    ):
        data = report(shop.client, key, kind)
        resp = shop.client.get(f"/api/v1/reports/{kind}/{key}?download=csv")
        assert resp.status_code == 200
        assert resp["Content-Type"].startswith("text/csv")
        assert f"{key}_" in resp["Content-Disposition"]
        text = resp.content.decode("utf-8")
        assert text.startswith("﻿")  # so Excel reads it as UTF-8
        rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
        assert rows[0] == [c["label"] for c in data["columns"]]
        keys = [c["key"] for c in data["columns"]]
        for line, row in zip(rows[1:], data["rows"], strict=False):
            assert line == ["" if row[k] is None else str(row[k]) for k in keys]
        if data["totals"] is not None:
            assert rows[-1][0] == "Total"
            assert len(rows) == len(data["rows"]) + 2
        else:
            assert len(rows) == len(data["rows"]) + 1


def test_csv_text_cannot_run_as_a_formula(shop):
    product(shop.client, '=HYPERLINK("http://x")', "1.00", stock=1, branch=shop.branch_id)
    text = shop.client.get("/api/v1/reports/stock/on-hand?download=csv").content.decode()
    assert "'=HYPERLINK" in text


def test_stock_reports(shop):
    data = report(shop.client, "on-hand", "stock")
    with tenant_context(shop.tenant_id):
        levels = {lv.variant_id.hex: lv.on_hand for lv in StockLevel.objects.all()}
        moved = StockMovement.objects.count()
    rows = {r["product"]: r for r in data["rows"]}
    assert Decimal(rows["Milo"]["on_hand"]) == levels[shop.milo["variant_id"].replace("-", "")]
    assert money(rows["Milo"]["value"]) == Decimal(rows["Milo"]["on_hand"]) * Decimal("28.50")
    assert rows["Sugar"]["value"] is None
    assert money(data["totals"]["value"]) == column_sum(data, "value")
    movements = report(shop.client, "movements", "stock")
    assert len(movements["rows"]) == moved
    assert movements["totals"] is None
    assert {r["reason"] for r in movements["rows"]} >= {"Opening stock", "Sale", "Customer return"}


def test_who_sees_what(shop):
    other = shop.client.post(
        "/api/v1/branches", {"code": "KSI", "name": "Kumasi"}, format="json"
    ).json()
    manager = shop.add_staff("branch_manager", "branch", [shop.branch_id])
    inventory = shop.add_staff("inventory_manager", "branch", [shop.branch_id])
    assert shop.cashier.get("/api/v1/reports/sales/by-product").status_code == 403
    assert inventory.get("/api/v1/reports/sales/by-product").status_code == 403
    assert inventory.get("/api/v1/reports/stock/on-hand").status_code == 200
    assert manager.get(f"/api/v1/reports/sales/by-day?branch={other['id']}").status_code == 404
    assert report(manager, "by-day")["totals"]["sales_count"] == 5
    assert (
        shop.client.get(f"/api/v1/reports/sales/by-day?branch={other['id']}").json()["totals"][
            "sales_count"
        ]
        == 0
    )


def test_periods_and_unknown_reports(shop):
    data = report(shop.client, "by-day", **{"from": "2026-01-01", "to": "2026-01-07"})
    assert [r["date"] for r in data["rows"]][0] == "2026-01-01" and len(data["rows"]) == 7
    assert data["totals"]["sales_count"] == 0
    too_long = shop.client.get("/api/v1/reports/sales/by-day?from=2025-01-01&to=2026-06-01")
    assert too_long.status_code == 400 and too_long.json()["code"] == "period_too_long"
    backwards = shop.client.get("/api/v1/reports/sales/by-day?from=2026-01-07&to=2026-01-01")
    assert backwards.status_code == 400
    assert shop.client.get("/api/v1/reports/sales/nope").status_code == 404
    assert shop.client.get("/api/v1/reports/stock/by-product").status_code == 404
    assert shop.client.get("/api/v1/reports/sales/by-day?from=yesterday").status_code == 400
