"""Items whose stock is not counted (doc 27 §5.7, step M.5)."""

import pytest

from apps.inventory.models import StockLevel, StockMovement
from apps.platform_core.context import tenant_context

from .sync_helpers import Till, product

pytestmark = pytest.mark.django_db


@pytest.fixture
def biz(make_business):
    return make_business()


def stock(biz, prod):
    """(on hand or None, number of movements) for the product at the main branch."""
    with tenant_context(biz.tenant_id):
        level = StockLevel.objects.filter(variant_id=prod["variant_id"]).first()
        moves = StockMovement.objects.filter(variant_id=prod["variant_id"]).count()
    return (level.on_hand if level else None), moves


def edit(biz, prod, **changes):
    return biz.client.patch(f"/api/v1/products/{prod['id']}", changes, format="json")


def test_a_non_counted_item_sells_with_no_stock_flag(biz):
    haircut = product(biz.client, "Haircut", "30.00", track_stock=False, unit="each")
    till = Till(biz.client, biz.register_id)
    result = till.push_one(till.sale([(haircut, 3)]))
    assert result["status"] == "accepted", result
    assert not result.get("conflicts")
    assert stock(biz, haircut) == (None, 0)


def test_turning_counting_off_keeps_the_records_and_stops_moving_them(biz):
    rice = product(biz.client, "Rice", "20.00", stock=1, branch=biz.branch_id)
    response = edit(biz, rice, track_stock=False, unit="kg")
    assert response.status_code == 200, response.json()
    assert (response.json()["track_stock"], response.json()["unit"]) == (False, "kg")

    till = Till(biz.client, biz.register_id)
    result = till.push_one(till.sale([(rice, 5)]))
    assert result["status"] == "accepted", result
    assert stock(biz, rice) == (1, 1)


def order(biz, prod, place):
    supplier = biz.client.post("/api/v1/suppliers", {"name": "Wholesale"}, format="json").json()
    response = biz.client.post(
        "/api/v1/purchase-orders",
        {
            "supplier": supplier["id"],
            "branch": biz.branch_id,
            "lines": [{"variant": prod["variant_id"], "quantity": "5", "unit_cost": "1.00"}],
        },
        format="json",
    )
    assert response.status_code == 201, response.json()
    made = response.json()
    if place:
        placed = biz.client.post(f"/api/v1/purchase-orders/{made['id']}/place", format="json")
        assert placed.status_code == 200, placed.json()
    return made


@pytest.mark.parametrize("place", [False, True])
def test_a_product_still_expected_on_an_order_stays_counted(biz, place):
    rice = product(biz.client, "Rice", "20.00")
    made = order(biz, rice, place)

    response = edit(biz, rice, track_stock=False)
    assert response.status_code == 409, response.json()
    assert response.json()["code"] == "product_on_order"
    assert made["number"] in response.json()["detail"]
    assert edit(biz, rice, name="Long grain rice").status_code == 200  # other changes are fine

    cancelled = biz.client.post(f"/api/v1/purchase-orders/{made['id']}/cancel", format="json")
    assert cancelled.status_code == 200, cancelled.json()
    assert edit(biz, rice, track_stock=False).status_code == 200
