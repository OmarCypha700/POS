"""Step 2.2: devices downloading catalogue, prices, barcodes and stock."""

import pytest

from .sync_helpers import Till, product

pytestmark = pytest.mark.django_db


@pytest.fixture
def biz(make_business):
    return make_business()


def pull(client, cursor=0, limit=None, expect=200):
    url = f"/api/v1/sync/pull?cursor={cursor}" + (f"&limit={limit}" if limit else "")
    resp = client.get(url)
    assert resp.status_code == expect, resp.json()
    return resp.json()


def test_bootstrap_contains_everything_the_till_needs(biz):
    p = product(
        biz.client,
        "Peak Milk",
        "12.50",
        stock=6,
        branch=biz.branch_id,
        sku="PEAK",
        barcodes=["555"],
        cost_price="10.00",
    )
    snap = biz.client.get("/api/v1/sync/bootstrap").json()
    changes = snap["changes"]
    assert [x["name"] for x in changes["products"]] == ["Peak Milk"]
    variant = changes["variants"][0]
    assert variant["price"] == "12.5000" and variant["price_version_id"] == p["price_version_id"]
    assert variant["cost_price"] == "10.0000"  # owner may see cost
    assert [b["code"] for b in changes["barcodes"]] == ["555"]
    assert changes["stock_levels"][0]["on_hand"] == "6.000"
    assert snap["has_more"] is False and snap["cursor"] > 0


def test_incremental_pull_returns_only_what_changed(biz):
    p = product(biz.client, "Sugar", "8.00")
    cursor = pull(biz.client)["cursor"]
    assert pull(biz.client, cursor)["changes"]["variants"] == []

    biz.client.post(f"/api/v1/products/{p['id']}/price", {"amount": "9.00"}, format="json")
    changed = pull(biz.client, cursor)
    assert [v["price"] for v in changed["changes"]["variants"]] == ["9.0000"]
    assert changed["changes"]["products"] == []
    assert changed["cursor"] > cursor


def test_removed_barcode_reaches_devices_as_inactive(biz):
    p = product(biz.client, "Rice", "50.00", barcodes=["777"])
    cursor = pull(biz.client)["cursor"]
    biz.client.patch(f"/api/v1/products/{p['id']}", {"barcodes": []}, format="json")
    barcodes = pull(biz.client, cursor)["changes"]["barcodes"]
    assert [(b["code"], b["is_active"]) for b in barcodes] == [("777", False)]


def test_paging_with_a_small_limit_returns_every_change_once(biz):
    for i in range(5):
        product(biz.client, f"Item {i}", "1.00")
    seen, cursor, rounds = [], 0, 0
    while True:
        page = pull(biz.client, cursor, limit=3)
        for items in page["changes"].values():
            seen += [i["id"] for i in items]
        cursor, rounds = page["cursor"], rounds + 1
        if not page["has_more"]:
            break
    assert rounds > 1
    # 5 products + 5 variants, plus the 6 expense categories every new business starts with.
    assert len(seen) == len(set(seen)) == 16


def test_cashier_devices_get_no_cost_and_only_their_branch_stock(biz):
    other = biz.client.post("/api/v1/branches", {"code": "B2", "name": "Two"}, format="json").json()
    p = product(biz.client, "Tea", "3.00", stock=5, branch=biz.branch_id, cost_price="2.00")
    biz.client.post(
        "/api/v1/stock-adjustments",
        {"variant": p["variant_id"], "branch": other["id"], "counted_quantity": "9"},
        format="json",
    )
    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    changes = pull(cashier)["changes"]
    assert changes["variants"][0]["cost_price"] is None
    assert {s["branch_id"] for s in changes["stock_levels"]} == {biz.branch_id}


def test_device_with_a_cursor_from_the_future_must_resync(biz):
    product(biz.client, "Bread", "6.00")
    head = pull(biz.client)["cursor"]
    body = pull(biz.client, head + 1000, expect=409)
    assert body["code"] == "resync_required"
    assert body["server_cursor"] == head


def test_pull_records_progress_in_sync_status(biz):
    product(biz.client, "Eggs", "2.00")
    cursor = pull(biz.client)["cursor"]
    status = biz.client.get("/api/v1/sync/status").json()
    assert status["last_pull_cursor"] == cursor
    assert status["server_cursor"] >= cursor


def test_stock_change_from_a_sale_reaches_other_devices(biz):
    p = product(biz.client, "Soap", "4.00", stock=10, branch=biz.branch_id)
    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    cursor = pull(cashier)["cursor"]
    till = Till(biz.client, biz.register_id)
    till.push_one(till.sale([(p, 3)]))
    stock = pull(cashier, cursor)["changes"]["stock_levels"]
    assert [s["on_hand"] for s in stock] == ["7.000"]
