"""Step 3.2: one level of product categories (doc 13 §3, D10)."""

import pytest

from .sync_helpers import product

pytestmark = pytest.mark.django_db


def make_category(client, name, **extra):
    resp = client.post("/api/v1/categories", {"name": name, **extra}, format="json")
    assert resp.status_code == 201, resp.json()
    return resp.json()


def test_categories_are_listed_in_till_order_and_new_ones_go_last(make_business):
    biz = make_business()
    drinks = make_category(biz.client, "Drinks")
    food = make_category(biz.client, "  Food  ")
    assert (drinks["sort_order"], food["sort_order"]) == (0, 1)
    assert food["name"] == "Food"
    biz.client.patch(f"/api/v1/categories/{food['id']}", {"sort_order": 0}, format="json")
    biz.client.patch(f"/api/v1/categories/{drinks['id']}", {"sort_order": 1}, format="json")
    names = [c["name"] for c in biz.client.get("/api/v1/categories").json()["results"]]
    assert names == ["Food", "Drinks"]


def test_names_are_unique_ignoring_case(make_business):
    biz = make_business()
    make_category(biz.client, "Drinks")
    resp = biz.client.post("/api/v1/categories", {"name": "drinks"}, format="json")
    assert resp.status_code == 409
    assert resp.json()["code"] == "duplicate_category"
    other = make_category(biz.client, "Food")
    resp = biz.client.patch(f"/api/v1/categories/{other['id']}", {"name": "DRINKS"}, format="json")
    assert resp.status_code == 409


def test_blank_name_is_refused(make_business):
    biz = make_business()
    assert biz.client.post("/api/v1/categories", {"name": "   "}, format="json").status_code == 400


def test_products_take_a_category_and_can_be_filtered_by_it(make_business):
    biz = make_business()
    drinks = make_category(biz.client, "Drinks")
    milo = product(biz.client, "Milo", "35.00", category=drinks["id"])
    product(biz.client, "Soap", "6.50")
    assert milo["category"] == drinks["id"]

    in_drinks = biz.client.get(f"/api/v1/products?category={drinks['id']}").json()["results"]
    assert [p["name"] for p in in_drinks] == ["Milo"]
    loose = biz.client.get("/api/v1/products?category=none").json()["results"]
    assert [p["name"] for p in loose] == ["Soap"]

    resp = biz.client.patch(f"/api/v1/products/{milo['id']}", {"category": None}, format="json")
    assert resp.status_code == 200 and resp.json()["category"] is None


def test_archived_category_hides_but_keeps_its_products(make_business):
    biz = make_business()
    drinks = make_category(biz.client, "Drinks")
    milo = product(biz.client, "Milo", "35.00", category=drinks["id"])
    resp = biz.client.patch(
        f"/api/v1/categories/{drinks['id']}", {"is_active": False}, format="json"
    )
    assert resp.status_code == 200 and resp.json()["is_active"] is False

    active = biz.client.get("/api/v1/categories?active=true").json()["results"]
    assert active == []
    # The product keeps its link, and editing other fields does not trip over it...
    resp = biz.client.patch(
        f"/api/v1/products/{milo['id']}",
        {"name": "Milo 400g", "category": drinks["id"]},
        format="json",
    )
    assert resp.status_code == 200 and resp.json()["category"] == drinks["id"]
    # ...but new products cannot be put in an archived category.
    resp = biz.client.post(
        "/api/v1/products",
        {"name": "Malt", "price": "9.00", "category": drinks["id"]},
        format="json",
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "unknown_category"


def test_another_businesss_category_cannot_be_used(make_business):
    a, b = make_business(), make_business()
    theirs = make_category(b.client, "Drinks")
    resp = a.client.post(
        "/api/v1/products",
        {"name": "Milo", "price": "35.00", "category": theirs["id"]},
        format="json",
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "unknown_category"


def test_cashier_can_see_but_not_change_categories(make_business):
    biz = make_business()
    drinks = make_category(biz.client, "Drinks")
    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    assert cashier.get("/api/v1/categories").status_code == 200
    assert cashier.post("/api/v1/categories", {"name": "X"}, format="json").status_code == 403
    resp = cashier.patch(f"/api/v1/categories/{drinks['id']}", {"name": "Y"}, format="json")
    assert resp.status_code == 403


def test_category_changes_are_audited(make_business):
    biz = make_business()
    drinks = make_category(biz.client, "Drinks")
    biz.client.patch(f"/api/v1/categories/{drinks['id']}", {"name": "Cold drinks"}, format="json")
    events = biz.client.get("/api/v1/audit-events?target_type=category").json()["results"]
    actions = sorted(e["action"] for e in events)
    assert actions == ["category.created", "category.updated"]


def test_tills_pull_categories_and_each_products_category(make_business):
    biz = make_business()
    drinks = make_category(biz.client, "Drinks")
    product(biz.client, "Milo", "35.00", category=drinks["id"])
    changes = biz.client.get("/api/v1/sync/bootstrap").json()["changes"]
    assert [(c["name"], c["is_active"]) for c in changes["categories"]] == [("Drinks", True)]
    assert changes["products"][0]["category_id"] == drinks["id"]

    cursor = biz.client.get("/api/v1/sync/bootstrap").json()["cursor"]
    biz.client.patch(f"/api/v1/categories/{drinks['id']}", {"is_active": False}, format="json")
    page = biz.client.get(f"/api/v1/sync/pull?cursor={cursor}").json()
    assert [(c["id"], c["is_active"]) for c in page["changes"]["categories"]] == [
        (drinks["id"], False)
    ]
