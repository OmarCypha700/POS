"""Step 4.8: sizes and options (variants). Exit criterion: a variant sells, counts and
reports on its own: its own price, SKU, barcodes, cost and stock."""

from decimal import Decimal

import pytest

from apps.audit.models import AuditEvent
from apps.catalogue import services as catalogue
from apps.catalogue.models import Variant
from apps.inventory.models import StockLevel
from apps.platform_core.context import tenant_context
from apps.sales.models import SaleLine

from .sync_helpers import Till, product

pytestmark = pytest.mark.django_db


@pytest.fixture
def biz(make_business):
    return make_business()


def add_size(client, prod, **body):
    return client.post(f"/api/v1/products/{prod['id']}/variants", body, format="json")


def edit_size(client, prod, variant_id, **body):
    return client.patch(f"/api/v1/products/{prod['id']}/variants/{variant_id}", body, format="json")


def by_name(data, name):
    return next(v for v in data["variants"] if v["name"] == name)


def as_item(prod, variant):
    """What the till sells: the variant's own id, name and price."""
    return {
        "variant_id": variant["id"],
        "name": f"{prod['name']} {variant['name']}".strip(),
        "price": variant["price"],
        "price_version_id": variant["price_version_id"],
    }


def on_hand(biz, variant_id):
    with tenant_context(biz.tenant_id):
        level = StockLevel.objects.filter(variant_id=variant_id, branch_id=biz.branch_id).first()
        return level.on_hand if level else None


def test_adding_a_size_names_the_existing_one_and_keeps_its_own_details(biz):
    coke = product(biz.client, "Coke", "5.00", sku="COKE", barcodes=["5449000000996"])
    resp = add_size(biz.client, coke, name="500ml", price="8.00", sku="COKE5")
    assert resp.status_code == 400
    assert resp.json()["code"] == "variant_name_required"
    assert resp.json()["field"] == "default_name"

    resp = add_size(
        biz.client,
        coke,
        name="500ml",
        default_name="330ml",
        price="8.00",
        sku="COKE5",
        barcodes=["5449000131805"],
        cost_price="6.10",
    )
    assert resp.status_code == 201, resp.json()
    data = resp.json()
    assert [v["name"] for v in data["variants"]] == ["330ml", "500ml"]  # default first
    small, large = by_name(data, "330ml"), by_name(data, "500ml")
    assert small["is_default"] and small["price"] == "5.0000" and small["sku"] == "COKE"
    assert small["barcodes"] == ["5449000000996"]
    assert large["price"] == "8.0000" and large["sku"] == "COKE5"
    assert large["barcodes"] == ["5449000131805"] and large["cost_price"] == "6.1000"
    # The product's flattened fields still describe the first size.
    assert data["variant_id"] == small["id"] and data["price"] == "5.0000"

    # Search finds the product by the size's name, SKU or barcode.
    for term in ("500ml", "COKE5", "5449000131805"):
        found = biz.client.get(f"/api/v1/products?search={term}").json()["results"]
        assert [p["id"] for p in found] == [coke["id"]], term

    with tenant_context(biz.tenant_id):
        actions = list(
            AuditEvent.objects.filter(target_id=coke["id"]).values_list("action", flat=True)
        )
    assert "variant.created" in actions and "variant.updated" in actions


def test_names_skus_and_barcodes_stay_unique(biz):
    coke = product(biz.client, "Coke", "5.00", sku="COKE", barcodes=["111"])
    fanta = product(biz.client, "Fanta", "5.00", sku="FANTA", barcodes=["222"])
    assert add_size(biz.client, coke, name="1L", default_name="1l", price="9").json()["code"] == (
        "duplicate_variant"
    )
    assert add_size(biz.client, coke, name="1L", default_name="330ml", price="9").status_code == 201
    coke = biz.client.get(f"/api/v1/products/{coke['id']}").json()
    assert add_size(biz.client, coke, name="1l", price="9").json()["code"] == "duplicate_variant"
    assert add_size(biz.client, coke, name="2L", price="9", sku="FANTA").json()["code"] == (
        "duplicate_sku"
    )
    assert add_size(biz.client, coke, name="2L", price="9", barcodes=["222"]).json()["code"] == (
        "duplicate_barcode"
    )
    assert add_size(biz.client, fanta, name="", default_name="330ml", price="9").json()["code"] == (
        "validation_error"
    )
    # With two sizes, a name cannot be removed.
    big = by_name(coke, "1L")
    assert edit_size(biz.client, coke, big["id"], name=" ").json()["code"] == (
        "variant_name_required"
    )


def test_editing_a_size_and_its_price(biz):
    coke = product(biz.client, "Coke", "5.00")
    data = add_size(biz.client, coke, name="500ml", default_name="330ml", price="8.00").json()
    large = by_name(data, "500ml")
    resp = edit_size(
        biz.client, coke, large["id"], name="50cl", price="8.50", sku="C50", barcodes=["999"]
    )
    assert resp.status_code == 200, resp.json()
    changed = by_name(resp.json(), "50cl")
    assert changed["price"] == "8.5000" and changed["sku"] == "C50"
    assert changed["barcodes"] == ["999"]
    assert changed["price_version_id"] != large["price_version_id"]
    prices = biz.client.get(f"/api/v1/products/{coke['id']}/prices").json()
    assert {p["amount"] for p in prices} == {"5.0000", "8.0000", "8.5000"}

    # Another size can be taken off sale; the first one cannot (take the product off instead).
    off = edit_size(biz.client, coke, large["id"], is_active=False).json()
    assert by_name(off, "50cl")["is_active"] is False
    small = by_name(off, "330ml")
    assert edit_size(biz.client, coke, small["id"], is_active=False).json()["code"] == (
        "default_variant"
    )
    # A size of another product, or a made-up id, is not found.
    other = product(biz.client, "Fanta", "5.00")
    assert edit_size(biz.client, other, large["id"], name="x").status_code == 404
    assert edit_size(biz.client, other, "nope", name="x").status_code == 404


def test_a_size_sells_counts_and_reports_on_its_own(biz):
    coke = product(biz.client, "Coke", "5.00", stock=10, branch=biz.branch_id)
    data = add_size(biz.client, coke, name="500ml", default_name="330ml", price="8.00").json()
    large = by_name(data, "500ml")
    small = by_name(data, "330ml")
    # Its own stock count.
    resp = biz.client.post(
        "/api/v1/stock-adjustments",
        {"variant": large["id"], "branch": biz.branch_id, "counted_quantity": "4"},
        format="json",
    )
    assert resp.status_code == 201, resp.json()
    assert on_hand(biz, large["id"]) == Decimal("4")
    assert on_hand(biz, small["id"]) == Decimal("10")

    till = Till(biz.client, biz.register_id)
    result = till.push_one(
        till.sale([(as_item(data, large), 3), (as_item(data, small), 1)], tendered="29.00")
    )
    assert result["status"] == "accepted", result
    assert on_hand(biz, large["id"]) == Decimal("1")
    assert on_hand(biz, small["id"]) == Decimal("9")
    with tenant_context(biz.tenant_id):
        lines = {line.variant_id.hex: line for line in SaleLine.objects.all()}
    assert lines[large["id"].replace("-", "")].product_name == "Coke 500ml"
    assert lines[large["id"].replace("-", "")].unit_price == Decimal("8.00")

    # Stock levels name the size.
    levels = biz.client.get(f"/api/v1/stock-levels?branch={biz.branch_id}").json()["results"]
    assert {(row["product_name"], row["variant_name"]) for row in levels} == {
        ("Coke", "330ml"),
        ("Coke", "500ml"),
    }
    # The till downloads both sizes.
    biz_sync = biz.client.get("/api/v1/sync/bootstrap").json()["changes"]
    assert {v["name"] for v in biz_sync["variants"]} == {"330ml", "500ml"}
    assert {b["variant_id"] for b in biz_sync["barcodes"]} <= {small["id"], large["id"]}


def test_sizes_count_as_one_product_and_need_edit_permission(biz):
    coke = product(biz.client, "Coke", "5.00")
    resp = biz.client.get("/api/v1/reports/plan-usage")
    used_before = next(
        (i["used"] for i in resp.json().get("items", []) if i["key"] == "limits.products"), None
    )
    assert add_size(
        biz.client, coke, name="500ml", default_name="330ml", price="8"
    ).status_code == (201)
    resp = biz.client.get("/api/v1/reports/plan-usage")
    used_after = next(
        (i["used"] for i in resp.json().get("items", []) if i["key"] == "limits.products"), None
    )
    assert used_before is not None and used_before == used_after

    cashier = biz.add_staff("cashier", "branch", [biz.branch_id])
    assert add_size(cashier, coke, name="1L", price="9").status_code == 403
    data = biz.client.get(f"/api/v1/products/{coke['id']}").json()
    assert edit_size(cashier, coke, by_name(data, "500ml")["id"], name="x").status_code == 403
    # Cost prices stay hidden from people who may not see them.
    assert all(
        v["cost_price"] is None
        for v in cashier.get(f"/api/v1/products/{coke['id']}").json()["variants"]
    )


def test_a_product_is_created_with_its_variants_all_or_nothing(biz):
    body = {
        "name": "Don Simon",
        "price": "12.00",
        "variant_name": "Multifruit",
        "more_variants": [
            {"name": "Delight", "price": "10.00", "barcodes": ["111"]},
            {"name": "delight", "price": "10.00"},
        ],
    }
    resp = biz.client.post("/api/v1/products", body, format="json")
    assert resp.json()["code"] == "duplicate_variant"
    assert biz.client.get("/api/v1/products").json()["results"] == []

    body["more_variants"][1]["name"] = "Mango"
    resp = biz.client.post("/api/v1/products", body, format="json")
    assert resp.status_code == 201, resp.json()
    data = resp.json()
    assert [v["name"] for v in data["variants"]] == ["Multifruit", "Delight", "Mango"]
    assert by_name(data, "Delight")["barcodes"] == ["111"]
    assert by_name(data, "Multifruit")["price"] == "12.0000"


def test_a_first_count_of_zero_is_kept_so_the_till_can_show_out_of_stock(biz):
    cola = product(biz.client, "Cola", "5.00")
    cursor = biz.client.get("/api/v1/sync/pull?cursor=0").json()["cursor"]
    body = {"variant": cola["variant_id"], "branch": str(biz.branch_id), "counted_quantity": "0"}
    resp = biz.client.post("/api/v1/stock-adjustments", body, format="json")
    assert resp.status_code == 201, resp.json()
    assert resp.json()["movement"] is None
    assert on_hand(biz, cola["variant_id"]) == Decimal("0")
    # A till already in use receives it with its next changes.
    changes = biz.client.get(f"/api/v1/sync/pull?cursor={cursor}").json()["changes"]
    assert [row["variant_id"] for row in changes["stock_levels"]] == [cola["variant_id"]]
    again = biz.client.post("/api/v1/stock-adjustments", body, format="json")
    assert again.json()["code"] == "no_change"


def test_an_empty_sku_is_made_from_the_names(biz):
    body = {
        "name": "Don Simon",
        "price": "12.00",
        "variant_name": "Multifruit",
        "more_variants": [
            {"name": "Delight", "price": "10.00"},
            {"name": "Mango", "price": "10.00", "sku": "don-simo-deligh"},
        ],
    }
    data = biz.client.post("/api/v1/products", body, format="json").json()
    assert [v["sku"] for v in data["variants"]] == [
        "DON-SIMO-MULTIF",
        "DON-SIMO-DELIGH-2",
        "don-simo-deligh",
    ]
    # Taken SKUs get a number; a typed one is kept as typed.
    assert product(biz.client, "Milo 400g", "5.00")["sku"] == "MILO-400G"
    assert product(biz.client, "Milo 400g", "5.00")["sku"] == "MILO-400G-2"
    assert product(biz.client, "Tea", "5.00", sku="T1")["sku"] == "T1"
    added = add_size(biz.client, data, name="Apple", price="9.00").json()
    assert by_name(added, "Apple")["sku"] == "DON-SIMO-APPLE"


def test_variants_can_be_put_in_order_and_tills_hear_of_it(biz):
    body = {
        "name": "Juice",
        "price": "5.00",
        "variant_name": "Mango",
        "more_variants": [{"name": "Apple", "price": "5.00"}, {"name": "Lime", "price": "5.00"}],
    }
    juice = biz.client.post("/api/v1/products", body, format="json").json()
    assert [v["name"] for v in juice["variants"]] == ["Mango", "Apple", "Lime"]  # as typed
    cursor = biz.client.get("/api/v1/sync/pull?cursor=0").json()["cursor"]

    url = f"/api/v1/products/{juice['id']}/variant-order"
    ids = [by_name(juice, n)["id"] for n in ("Lime", "Mango", "Apple")]
    assert biz.client.post(url, {"variants": ids[:2]}, format="json").json()["code"] == (
        "variants_changed"
    )
    resp = biz.client.post(url, {"variants": ids}, format="json")
    assert resp.status_code == 200, resp.json()
    assert [v["name"] for v in resp.json()["variants"]] == ["Lime", "Mango", "Apple"]
    pulled = biz.client.get(f"/api/v1/sync/pull?cursor={cursor}").json()["changes"]["variants"]
    assert {row["name"]: row["sort_order"] for row in pulled} == {"Lime": 1, "Mango": 2, "Apple": 3}

    added = add_size(biz.client, juice, name="Guava", price="5.00").json()
    assert [v["name"] for v in added["variants"]] == ["Lime", "Mango", "Apple", "Guava"]


def test_missing_skus_can_be_filled_in(biz):
    juice = product(biz.client, "Juice", "5.00")
    add_size(biz.client, juice, name="Apple", default_name="Mango", price="5.00")
    tea = product(biz.client, "Tea", "2.00", sku="T1")
    with tenant_context(biz.tenant_id):
        for variant in Variant.objects.filter(product_id=juice["id"]):
            variant.sku = None
            variant.save()
        assert sorted(sku for _label, sku in catalogue.fill_missing_skus()) == [
            "JUIC-APPLE",
            "JUIC-MANGO",
        ]
        assert catalogue.fill_missing_skus() == []
    assert biz.client.get(f"/api/v1/products/{tea['id']}").json()["sku"] == "T1"
