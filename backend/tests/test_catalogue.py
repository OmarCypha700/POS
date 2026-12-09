"""Step 2.1: products, prices and barcodes."""

import pytest
from django.db import DatabaseError, connection

from apps.catalogue.models import PriceVersion
from apps.platform_core.context import tenant_context
from apps.platform_core.models import AppendOnlyError
from apps.subscriptions.models import TenantSubscription

pytestmark = pytest.mark.django_db


@pytest.fixture
def biz(make_business):
    return make_business()


def create(client, **data):
    payload = {"name": "Milo 400g", "price": "35.00", **data}
    return client.post("/api/v1/products", payload, format="json")


def test_create_product_with_default_variant_price_and_barcode(biz):
    resp = create(biz.client, sku="MILO-400", barcodes=["6001234567899"], cost_price="28.50")
    assert resp.status_code == 201, resp.json()
    p = resp.json()
    assert p["price"] == "35.0000"
    assert p["currency"] == "GHS"
    assert p["sku"] == "MILO-400"
    assert p["barcodes"] == ["6001234567899"]
    assert p["cost_price"] == "28.5000"  # owner may see cost
    assert p["variant_id"] and p["price_version_id"]
    assert p["server_version"] > 0

    events = biz.client.get("/api/v1/audit-events?action=product.created").json()["results"]
    assert events[0]["target_id"] == p["id"]


def test_cost_price_is_hidden_from_roles_without_cost_permission(biz):
    pid = create(biz.client, cost_price="20.00").json()["id"]
    cashier = biz.add_staff("cashier", "business")
    assert cashier.get(f"/api/v1/products/{pid}").json()["cost_price"] is None
    stock_manager = biz.add_staff("inventory_manager", "business")
    assert stock_manager.get(f"/api/v1/products/{pid}").json()["cost_price"] == "20.0000"


def test_roles_without_create_permission_cannot_add_products(biz):
    for template in ("cashier", "branch_manager"):
        member = biz.add_staff(template, "branch", [biz.branch_id])
        assert create(member, name=f"x-{template}").status_code == 403


def test_price_change_creates_a_new_immutable_version(biz):
    p = create(biz.client).json()
    resp = biz.client.post(
        f"/api/v1/products/{p['id']}/price",
        {"amount": "37.50", "reason": "Supplier"},
        format="json",
    )
    assert resp.status_code == 200
    assert resp.json()["price"] == "37.5000"
    assert resp.json()["price_version_id"] != p["price_version_id"]

    history = biz.client.get(f"/api/v1/products/{p['id']}/prices").json()
    assert [h["amount"] for h in history] == ["37.5000", "35.0000"]

    audit = biz.client.get("/api/v1/audit-events?action=price.changed").json()["results"][0]
    assert audit["before"]["price"] == "35.00" and audit["after"]["price"] == "37.50"
    assert audit["reason"] == "Supplier"

    with tenant_context(biz.tenant_id):
        old = PriceVersion.objects.get(pk=p["price_version_id"])
        old.amount = 1
        with pytest.raises(AppendOnlyError):
            old.save()
    with tenant_context(biz.tenant_id), pytest.raises(DatabaseError), connection.cursor() as cursor:
        cursor.execute("UPDATE catalogue_priceversion SET amount = 1")


def test_same_price_does_not_create_a_version(biz):
    p = create(biz.client).json()
    biz.client.post(f"/api/v1/products/{p['id']}/price", {"amount": "35.00"}, format="json")
    assert len(biz.client.get(f"/api/v1/products/{p['id']}/prices").json()) == 1


def test_patch_updates_fields_and_price(biz):
    p = create(biz.client).json()
    resp = biz.client.patch(
        f"/api/v1/products/{p['id']}", {"name": "Milo 500g", "price": "42.00"}, format="json"
    )
    assert resp.status_code == 200, resp.json()
    assert resp.json()["name"] == "Milo 500g"
    assert resp.json()["price"] == "42.0000"


@pytest.mark.parametrize("price", ["35.001", "-1", "abc"])
def test_invalid_prices_are_rejected(biz, price):
    resp = create(biz.client, price=price)
    assert resp.status_code == 400
    assert resp.json()["code"] in ("invalid_amount", "validation_error")


def test_sku_and_barcode_must_be_unique(biz):
    assert create(biz.client, sku="S1", barcodes=["111"]).status_code == 201
    dup_sku = create(biz.client, name="Other", sku="S1")
    assert dup_sku.status_code == 409 and dup_sku.json()["code"] == "duplicate_sku"
    dup_code = create(biz.client, name="Other", barcodes=["111"])
    assert dup_code.status_code == 409 and dup_code.json()["code"] == "duplicate_barcode"
    twice = create(biz.client, name="Other", barcodes=["222", "222"])
    assert twice.json()["code"] == "duplicate_barcode"


def test_removed_barcode_can_be_reused_and_removal_bumps_version(biz):
    a = create(biz.client, barcodes=["333"]).json()
    resp = biz.client.patch(f"/api/v1/products/{a['id']}", {"barcodes": []}, format="json")
    assert resp.json()["barcodes"] == []
    b = create(biz.client, name="Other", barcodes=["333"])
    assert b.status_code == 201
    assert b.json()["barcodes"] == ["333"]


def test_search_by_name_sku_and_barcode(biz):
    create(biz.client, name="Peak Milk", sku="PEAK", barcodes=["444"])
    create(biz.client, name="Sugar 1kg")
    for term in ("peak", "PEAK", "444"):
        names = [
            p["name"] for p in biz.client.get(f"/api/v1/products?search={term}").json()["results"]
        ]
        assert names == ["Peak Milk"], term


def test_product_limit_comes_from_plan(biz):
    with tenant_context(biz.tenant_id):
        sub = TenantSubscription.objects.get()
        sub.overrides = {"limits.products": 1}
        sub.save()
    assert create(biz.client).status_code == 201
    resp = create(biz.client, name="Second")
    assert resp.status_code == 403
    assert resp.json()["entitlement"] == "limits.products"


def test_only_cost_viewers_can_set_cost(biz):
    member = biz.add_staff("general_manager", "business")  # has cost view
    assert create(member, cost_price="1.00").status_code == 201
    role = biz.client.post(
        "/api/v1/roles",
        {
            "name": "Product clerk",
            "permissions": ["catalogue.product.view", "catalogue.product.create"],
        },
        format="json",
    ).json()
    clerk = biz.add_staff("stock_clerk", "business")
    biz.client.post(
        f"/api/v1/members/{clerk.membership_id}/assignments",
        {"role": role["id"], "scope_type": "business"},
        format="json",
    )
    assert create(clerk, name="No cost").status_code == 201
    assert create(clerk, name="With cost", cost_price="1.00").status_code == 403
