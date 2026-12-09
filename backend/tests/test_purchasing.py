"""Step 4.7: suppliers, purchase orders, goods received and supplier payments.

Exit criteria: goods received link to their stock movements (both ways), every stock level
equals the sum of its movements, and every supplier balance equals the sum of its ledger."""

from decimal import Decimal

import pytest
from django.db import connection
from django.db.models import Sum

from apps.audit.models import AuditEvent
from apps.catalogue.models import Variant
from apps.inventory.models import StockLevel, StockMovement
from apps.platform_core.context import tenant_context
from apps.purchasing.models import GoodsReceipt, Supplier, SupplierLedgerEntry

pytestmark = pytest.mark.django_db


class Shop:
    pass


def _product(client, name, sku, cost=None):
    body = {"name": name, "price": "20.00", "sku": sku}
    if cost:
        body["cost_price"] = cost
    resp = client.post("/api/v1/products", body, format="json")
    assert resp.status_code == 201, resp.json()
    return resp.json()["variant_id"]


@pytest.fixture
def shop(make_business):
    biz = make_business()
    s = Shop()
    s.biz, s.owner, s.main = biz, biz.client, biz.branch_id
    s.rice = _product(biz.client, "Rice", "RICE", "50.00")
    s.oil = _product(biz.client, "Oil", "OIL")
    resp = biz.client.post(
        "/api/v1/suppliers", {"name": "Accra Wholesale", "phone": "0244000111"}, format="json"
    )
    assert resp.status_code == 201, resp.json()
    s.supplier = resp.json()["id"]
    return s


def receive(client, shop, lines, **extra):
    return client.post(
        "/api/v1/goods-receipts",
        {
            "supplier": shop.supplier,
            "branch": shop.main,
            "lines": [
                {"variant": v, "quantity": str(q), **({"unit_cost": c} if c else {})}
                for v, q, c in lines
            ],
            **extra,
        },
        format="json",
    )


def order(client, shop, lines, **extra):
    resp = client.post(
        "/api/v1/purchase-orders",
        {
            "supplier": shop.supplier,
            "branch": shop.main,
            "lines": [
                {"variant": v, "quantity": str(q), **({"unit_cost": c} if c else {})}
                for v, q, c in lines
            ],
            **extra,
        },
        format="json",
    )
    assert resp.status_code == 201, resp.json()
    return resp.json()


def balance(shop):
    with tenant_context(shop.biz.tenant_id):
        return Supplier.objects.get(pk=shop.supplier).balance


def on_hand(shop, variant):
    with tenant_context(shop.biz.tenant_id):
        level = StockLevel.objects.filter(variant_id=variant, branch_id=shop.main).first()
        return level.on_hand if level else Decimal(0)


def assert_books_balance(shop):
    """Stock level = sum of movements; supplier balance = sum of its ledger."""
    with tenant_context(shop.biz.tenant_id):
        for level in StockLevel.objects.all():
            moved = StockMovement.objects.filter(
                variant_id=level.variant_id, branch_id=level.branch_id
            ).aggregate(t=Sum("qty_delta"))["t"]
            assert level.on_hand == (moved or 0)
        for supplier in Supplier.objects.all():
            owed = SupplierLedgerEntry.objects.filter(supplier=supplier).aggregate(t=Sum("amount"))[
                "t"
            ]
            assert supplier.balance == (owed or 0)


# ---------------------------------------------------------------- suppliers


def test_a_supplier_with_an_opening_balance(shop):
    resp = shop.owner.post(
        "/api/v1/suppliers", {"name": "Kumasi Traders", "opening_balance": "120.00"}, format="json"
    )
    assert resp.status_code == 201, resp.json()
    assert resp.json()["balance"] == "120.0000"
    ledger = shop.owner.get(f"/api/v1/suppliers/{resp.json()['id']}/ledger").json()
    assert [e["kind"] for e in ledger] == ["opening_balance"]
    dup = shop.owner.post("/api/v1/suppliers", {"name": "kumasi traders"}, format="json")
    assert dup.json()["code"] == "duplicate_supplier"
    assert_books_balance(shop)


def test_editing_and_archiving_a_supplier(shop):
    resp = shop.owner.patch(
        f"/api/v1/suppliers/{shop.supplier}",
        {"phone": "0200000000", "is_active": False},
        format="json",
    )
    assert resp.json()["is_active"] is False
    assert receive(shop.owner, shop, [(shop.rice, 1, "50.00")]).json()["code"] == (
        "supplier_archived"
    )
    active = shop.owner.get("/api/v1/suppliers?active=true").json()["results"]
    assert shop.supplier not in [s["id"] for s in active]


# ---------------------------------------------------------------- goods received


def test_goods_received_add_stock_and_what_is_owed_linked_both_ways(shop):
    resp = receive(
        shop.owner,
        shop,
        [(shop.rice, 10, "45.50"), (shop.oil, 4, "30.00")],
        supplier_invoice_no="INV-778",
    )
    assert resp.status_code == 201, resp.json()
    receipt = resp.json()
    assert receipt["number"] == "GR-000001"
    assert receipt["total"] == "575.0000"  # 10 x 45.50 + 4 x 30.00
    assert on_hand(shop, shop.rice) == 10 and on_hand(shop, shop.oil) == 4
    assert balance(shop) == Decimal("575")
    with tenant_context(shop.biz.tenant_id):
        gr = GoodsReceipt.objects.get(pk=receipt["id"])
        for line in gr.lines.select_related("stock_movement"):
            movement = line.stock_movement
            assert movement.reason == "receipt"
            assert (movement.source_type, movement.source_id) == ("goods_receipt", gr.id)
            assert movement.unit_cost == line.unit_cost
        entry = gr.ledger_entry
        assert entry.kind == "goods_received" and entry.amount == Decimal("575")
        assert entry.reference == "INV-778"
        assert entry.goods_receipt == gr
        # D11: the cost price becomes the latest received cost.
        assert Variant.objects.get(pk=shop.rice).cost_price == Decimal("45.50")
        assert Variant.objects.get(pk=shop.oil).cost_price == Decimal("30.00")
        assert AuditEvent.objects.filter(action="product.cost_updated").count() == 2
    assert_books_balance(shop)


def test_goods_received_need_a_cost_and_tracked_products(shop):
    assert receive(shop.owner, shop, [(shop.rice, 1, None)]).json()["code"] == "cost_required"
    assert receive(shop.owner, shop, [(shop.rice, 0, "1.00")]).json()["code"] == (
        "invalid_quantity"
    )
    service = shop.owner.post(
        "/api/v1/products",
        {"name": "Delivery", "price": "5.00", "track_stock": False},
        format="json",
    ).json()["variant_id"]
    assert receive(shop.owner, shop, [(service, 1, "1.00")]).json()["code"] == ("stock_not_tracked")
    assert balance(shop) == 0


def test_the_supplier_ledger_cannot_be_changed(shop):
    receive(shop.owner, shop, [(shop.rice, 1, "50.00")])
    with tenant_context(shop.biz.tenant_id):
        entry = SupplierLedgerEntry.objects.get()
        with pytest.raises(Exception):  # noqa: B017, PT011 - the database refuses it
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE purchasing_supplierledgerentry SET amount = 0 WHERE id = %s",
                    [entry.id.hex if connection.vendor == "sqlite" else str(entry.id)],
                )


# ---------------------------------------------------------------- purchase orders


def test_an_order_received_in_two_deliveries(shop):
    po = order(shop.owner, shop, [(shop.rice, 10, "48.00"), (shop.oil, 6, None)])
    assert po["number"] == "PO-000001" and po["status"] == "draft"
    assert po["estimated_total"] == "480.00"
    # A draft cannot receive goods; nothing moved yet.
    early = receive(shop.owner, shop, [(shop.rice, 1, None)], purchase_order=po["id"])
    assert early.json()["code"] == "order_wrong_status"
    assert shop.owner.post(f"/api/v1/purchase-orders/{po['id']}/place").json()["status"] == (
        "ordered"
    )
    assert on_hand(shop, shop.rice) == 0 and balance(shop) == 0

    # First delivery: rice at the agreed cost (none typed), oil needs a cost.
    first = receive(
        shop.owner, shop, [(shop.rice, 6, None), (shop.oil, 6, None)], purchase_order=po["id"]
    )
    assert first.json()["code"] == "cost_required"
    first = receive(
        shop.owner, shop, [(shop.rice, 6, None), (shop.oil, 6, "25.00")], purchase_order=po["id"]
    )
    assert first.status_code == 201, first.json()
    assert first.json()["total"] == "438.0000"  # 6 x 48 + 6 x 25
    po = shop.owner.get(f"/api/v1/purchase-orders/{po['id']}").json()
    assert po["status"] == "partly_received"
    rice_line = next(line for line in po["lines"] if line["variant"] == shop.rice)
    assert rice_line["quantity_outstanding"] == "4.000"

    # Too much, or something not on the order, is refused.
    over = receive(shop.owner, shop, [(shop.rice, 5, None)], purchase_order=po["id"])
    assert over.json()["code"] == "over_receipt"
    other = _product(shop.owner, "Sugar", "SUGAR")
    assert (
        receive(shop.owner, shop, [(other, 1, "9.00")], purchase_order=po["id"]).json()["code"]
        == "not_on_order"
    )

    second = receive(shop.owner, shop, [(shop.rice, 4, "49.00")], purchase_order=po["id"])
    assert second.status_code == 201
    assert shop.owner.get(f"/api/v1/purchase-orders/{po['id']}").json()["status"] == "received"
    assert on_hand(shop, shop.rice) == 10
    assert balance(shop) == Decimal("634")  # 438 + 4 x 49
    received = shop.owner.get(f"/api/v1/goods-receipts?purchase_order={po['id']}").json()
    assert len(received["results"]) == 2
    assert_books_balance(shop)


def test_a_draft_can_be_changed_and_an_order_cancelled_or_closed(shop):
    po = order(shop.owner, shop, [(shop.rice, 10, None)])
    url = f"/api/v1/purchase-orders/{po['id']}"
    changed = shop.owner.patch(
        url,
        {"lines": [{"variant": shop.oil, "quantity": "2"}], "note": "Call first"},
        format="json",
    ).json()
    assert [line["variant"] for line in changed["lines"]] == [shop.oil]
    shop.owner.post(f"{url}/place")
    assert shop.owner.patch(url, {"note": "x"}, format="json").json()["code"] == (
        "order_wrong_status"
    )
    assert shop.owner.post(f"{url}/close", {"reason": "x"}, format="json").json()["code"] == (
        "order_wrong_status"
    )
    assert (
        shop.owner.post(f"{url}/cancel", {"reason": "Found cheaper"}, format="json").json()[
            "status"
        ]
        == "cancelled"
    )

    po = order(shop.owner, shop, [(shop.rice, 10, "40.00")])
    url = f"/api/v1/purchase-orders/{po['id']}"
    shop.owner.post(f"{url}/place")
    receive(shop.owner, shop, [(shop.rice, 3, None)], purchase_order=po["id"])
    assert shop.owner.post(f"{url}/cancel", {}, format="json").json()["code"] == (
        "order_wrong_status"
    )
    assert shop.owner.post(f"{url}/close", {}, format="json").json()["code"] == "note_required"
    closed = shop.owner.post(f"{url}/close", {"reason": "Out of stock"}, format="json").json()
    assert closed["status"] == "closed"
    assert (
        receive(shop.owner, shop, [(shop.rice, 1, None)], purchase_order=po["id"]).json()["code"]
        == "order_wrong_status"
    )


# ---------------------------------------------------------------- payments


def test_payments_reduce_what_is_owed_and_never_go_beyond_it(shop):
    receive(shop.owner, shop, [(shop.rice, 10, "50.00")])
    url = f"/api/v1/suppliers/{shop.supplier}/payments"
    too_much = shop.owner.post(url, {"amount": "500.01", "method": "momo"}, format="json")
    assert too_much.json()["code"] == "overpayment"
    paid = shop.owner.post(
        url, {"amount": "200.00", "method": "momo", "reference": "MP2411"}, format="json"
    )
    assert paid.status_code == 201, paid.json()
    assert paid.json()["amount"] == "-200.0000" and paid.json()["balance_after"] == "300.0000"
    assert (
        shop.owner.post(url, {"amount": "0", "method": "cash"}, format="json").json()["code"]
        == "invalid_amount"
    )
    assert shop.owner.post(url, {"amount": "300", "method": "cash"}, format="json").status_code == (
        201
    )
    assert balance(shop) == 0
    owing = shop.owner.get("/api/v1/suppliers?owing=true").json()["results"]
    assert owing == []
    ledger = shop.owner.get(f"/api/v1/suppliers/{shop.supplier}/ledger").json()
    assert [e["kind"] for e in ledger] == ["payment", "payment", "goods_received"]
    assert ledger[2]["goods_receipt_id"] is not None
    assert_books_balance(shop)


# ---------------------------------------------------------------- roles


def test_who_may_do_what(shop):
    clerk = shop.biz.add_staff("stock_clerk", "branch", [shop.main])
    cashier = shop.biz.add_staff("cashier", "branch", [shop.main])
    inventory = shop.biz.add_staff("inventory_manager", "branch", [shop.main])
    accountant = shop.biz.add_staff("accountant")
    for client in (clerk, cashier):
        assert client.get("/api/v1/suppliers").status_code == 403
        assert receive(client, shop, [(shop.rice, 1, "50.00")]).status_code == 403
    assert receive(inventory, shop, [(shop.rice, 2, "50.00")]).status_code == 201
    url = f"/api/v1/suppliers/{shop.supplier}/payments"
    assert inventory.post(url, {"amount": "10", "method": "cash"}, format="json").status_code == (
        403
    )
    assert accountant.post(url, {"amount": "10", "method": "cash"}, format="json").status_code == (
        201
    )
    assert receive(accountant, shop, [(shop.rice, 1, "50.00")]).status_code == 403


def test_receiving_at_a_branch_outside_ones_scope_is_refused(shop):
    other = shop.owner.post(
        "/api/v1/branches", {"code": "KSI", "name": "Kumasi"}, format="json"
    ).json()["id"]
    manager = shop.biz.add_staff("branch_manager", "branch", [shop.main])
    resp = manager.post(
        "/api/v1/goods-receipts",
        {
            "supplier": shop.supplier,
            "branch": other,
            "lines": [{"variant": shop.rice, "quantity": "1", "unit_cost": "5.00"}],
        },
        format="json",
    )
    assert resp.status_code == 403
    assert manager.get("/api/v1/goods-receipts").status_code == 200
