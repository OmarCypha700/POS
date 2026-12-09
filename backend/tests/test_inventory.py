"""Step 2.1: stock ledger, stock levels and adjustments."""

import random
from decimal import Decimal

import pytest
from django.db import DatabaseError, connection

from apps.catalogue.models import Variant
from apps.inventory import services
from apps.inventory.models import StockLevel, StockMovement
from apps.organisations.models import Branch
from apps.platform_core.context import tenant_context
from apps.platform_core.models import AppendOnlyError

pytestmark = pytest.mark.django_db


@pytest.fixture
def biz(make_business):
    return make_business()


@pytest.fixture
def product(biz):
    resp = biz.client.post(
        "/api/v1/products",
        {"name": "Rice 5kg", "price": "120.00", "cost_price": "95.00"},
        format="json",
    )
    return resp.json()


def adjust(client, product, branch, **body):
    return client.post(
        "/api/v1/stock-adjustments",
        {"variant": product["variant_id"], "branch": branch, **body},
        format="json",
    )


def test_first_count_is_opening_stock_then_adjustments(biz, product):
    first = adjust(biz.client, product, biz.branch_id, counted_quantity="24")
    assert first.status_code == 201, first.json()
    assert first.json()["movement"]["reason"] == "opening"
    assert first.json()["level"]["on_hand"] == "24.000"

    change = adjust(biz.client, product, biz.branch_id, quantity_change="-2", note="Damaged")
    body = change.json()
    assert body["movement"]["reason"] == "adjustment"
    assert body["movement"]["balance_after"] == "22.000"
    assert body["movement"]["unit_cost"] == "95.0000"
    assert body["level"]["on_hand"] == "22.000"

    actions = [e["action"] for e in biz.client.get("/api/v1/audit-events").json()["results"]]
    assert "stock.adjusted" in actions


def test_adjustment_validation(biz, product):
    adjust(biz.client, product, biz.branch_id, counted_quantity="5")
    same = adjust(biz.client, product, biz.branch_id, counted_quantity="5")
    assert same.status_code == 400 and same.json()["code"] == "no_change"
    both = adjust(biz.client, product, biz.branch_id, counted_quantity="5", quantity_change="1")
    assert both.json()["code"] == "validation_error"
    precise = adjust(biz.client, product, biz.branch_id, quantity_change="0.0001")
    assert precise.status_code == 400


def test_products_without_stock_tracking_cannot_be_adjusted(biz):
    service = biz.client.post(
        "/api/v1/products",
        {"name": "Phone charging", "price": "2.00", "track_stock": False},
        format="json",
    ).json()
    resp = adjust(biz.client, service, biz.branch_id, counted_quantity="1")
    assert resp.json()["code"] == "stock_not_tracked"


def test_branch_scope_applies_to_stock(biz, product):
    other = biz.client.post("/api/v1/branches", {"code": "B2", "name": "Two"}, format="json").json()
    adjust(biz.client, product, biz.branch_id, counted_quantity="3")
    adjust(biz.client, product, other["id"], counted_quantity="7")

    manager = biz.add_staff("branch_manager", "branch", [biz.branch_id])
    levels = manager.get("/api/v1/stock-levels").json()["results"]
    assert {lv["branch"] for lv in levels} == {biz.branch_id}
    assert adjust(manager, product, biz.branch_id, quantity_change="1").status_code == 201
    assert adjust(manager, product, other["id"], quantity_change="1").status_code == 403


def test_cashier_can_view_stock_but_not_adjust_or_see_cost(biz, product):
    adjust(biz.client, product, biz.branch_id, counted_quantity="3")
    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    assert cashier.get("/api/v1/stock-levels").status_code == 200
    movements = cashier.get("/api/v1/stock-movements").json()["results"]
    assert movements and all(m["unit_cost"] is None for m in movements)
    assert adjust(cashier, product, biz.branch_id, quantity_change="1").status_code == 403


def test_stock_ledger_is_append_only(biz, product):
    adjust(biz.client, product, biz.branch_id, counted_quantity="3")
    with tenant_context(biz.tenant_id):
        movement = StockMovement.objects.first()
        with pytest.raises(AppendOnlyError):
            movement.delete()
        with pytest.raises(AppendOnlyError):
            StockMovement.objects.all().update(qty_delta=0)
    for sql in (
        "UPDATE inventory_stockmovement SET qty_delta = 0",
        "DELETE FROM inventory_stockmovement",
    ):
        with (
            tenant_context(biz.tenant_id),
            pytest.raises(DatabaseError),
            connection.cursor() as cursor,
        ):
            cursor.execute(sql)


def test_stock_level_always_equals_the_ledger_sum(biz, product):
    """Property check: any sequence of movements leaves level == sum(ledger), and every
    movement's balance_after is the running total."""
    rng = random.Random(42)
    with tenant_context(biz.tenant_id):
        variant = Variant.objects.get(pk=product["variant_id"])
        branch = Branch.objects.get(pk=biz.branch_id)
        expected = Decimal("0")
        for _ in range(60):
            delta = Decimal(rng.randint(-50, 50) or 1) / Decimal(rng.choice([1, 10, 1000]))
            services.record_movement(
                variant=variant, branch=branch, qty_delta=delta, reason="adjustment"
            )
            expected += delta
        movements = list(StockMovement.objects.filter(variant=variant).order_by("seq"))
        running = Decimal("0")
        for m in movements:
            running += m.qty_delta
            assert m.balance_after == running
        level = StockLevel.objects.get(variant=variant, branch=branch)
        assert level.on_hand == expected == sum(m.qty_delta for m in movements)


def test_stock_level_changes_bump_server_version(biz, product):
    first = adjust(biz.client, product, biz.branch_id, counted_quantity="3").json()["level"]
    second = adjust(biz.client, product, biz.branch_id, quantity_change="1").json()["level"]
    assert second["server_version"] > first["server_version"]
