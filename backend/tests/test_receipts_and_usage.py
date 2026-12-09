"""Step 3.6: receipt details and plan usage (doc 13 §3, D3; exit criterion 6)."""

import importlib

import pytest
from django.apps import apps

from apps.subscriptions.models import Entitlement

from .sync_helpers import product

pytestmark = pytest.mark.django_db

d3 = importlib.import_module("apps.subscriptions.migrations.0002_product_limits_d3")


def test_receipt_details_are_edited_and_reach_the_device(make_business):
    biz = make_business()
    resp = biz.client.patch(
        "/api/v1/organisation",
        {"phone": "024 000 1111", "tin": "C0001234567", "receipt_footer": "Thank you!"},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    branch = biz.client.patch(
        f"/api/v1/branches/{biz.branch_id}", {"address": "Market Road, Accra"}, format="json"
    )
    assert branch.status_code == 200, branch.json()
    me = biz.client.get("/api/v1/auth/me").json()
    assert {k: me["organisation"][k] for k in ("phone", "tin", "receipt_footer")} == {
        "phone": "024 000 1111",
        "tin": "C0001234567",
        "receipt_footer": "Thank you!",
    }
    assert me["device"]["branch_address"] == "Market Road, Accra"
    assert me["device"]["branch_name"]
    rows = biz.client.get("/api/v1/audit-events").json()["results"]
    updated = [r for r in rows if r["action"] == "organisation.updated"]
    assert updated and updated[0]["after"]["phone"] == "024 000 1111"


def test_receipt_details_have_limits(make_business):
    biz = make_business()
    resp = biz.client.patch("/api/v1/organisation", {"receipt_footer": "x" * 121}, format="json")
    assert resp.status_code == 400
    resp = biz.client.patch("/api/v1/organisation", {"phone": "1" * 31}, format="json")
    assert resp.status_code == 400


def test_only_editors_change_receipt_details(make_business):
    biz = make_business()
    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    resp = cashier.patch("/api/v1/organisation", {"phone": "1"}, format="json")
    assert resp.status_code == 403


def usage(client):
    resp = client.get("/api/v1/reports/plan-usage")
    assert resp.status_code == 200, resp.json()
    data = resp.json()
    return data, {item["key"]: (item["used"], item["limit"]) for item in data["items"]}


def test_plan_usage_counts_what_the_limits_count(make_business):
    biz = make_business(plan=None)  # Free Mobile
    product(biz.client, "Milo 400g", "35.00")
    product(biz.client, "Key Soap", "6.50")
    data, items = usage(biz.client)
    assert (data["plan_code"], data["plan_name"]) == ("free_mobile", "Free Mobile POS")
    assert items["limits.products"] == (2, 300)
    assert items["limits.branches"] == (1, 1)
    assert items["limits.registers"] == (1, 1)
    assert items["limits.staff"] == (1, 2)
    assert items["limits.devices"] == (1, 2)
    assert items["limits.customers"] == (0, 200)


def test_plan_usage_follows_plan_data(make_business):
    biz = make_business(plan=None)
    Entitlement.objects.filter(plan__code="free_mobile", key="limits.products").update(value=5)
    assert usage(biz.client)[1]["limits.products"] == (0, 5)
    biz.set_plan("enterprise")
    assert usage(biz.client)[1]["limits.products"] == (0, None)


def test_plan_usage_is_for_those_who_see_the_plan(make_business):
    biz = make_business()
    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    assert cashier.get("/api/v1/reports/plan-usage").status_code == 403


def test_product_limits_move_to_d3_unless_edited():
    def value(plan):
        return Entitlement.objects.get(plan__code=plan, key="limits.products").value

    Entitlement.objects.filter(plan__code="free_mobile", key="limits.products").update(value=100)
    Entitlement.objects.filter(plan__code="paid_mobile", key="limits.products").update(value=1500)
    d3.forward(apps, None)
    assert (value("free_mobile"), value("paid_mobile")) == (300, 1500)
    d3.backward(apps, None)
    assert value("free_mobile") == 100


# Step 7.3: receipt paper per till (doc 22 §5.5).


def test_receipt_paper_is_set_per_till_and_reaches_the_device(make_business):
    biz = make_business()
    assert biz.client.get("/api/v1/auth/me").json()["device"]["receipt_paper"] == "80mm"
    resp = biz.client.patch(
        f"/api/v1/registers/{biz.register_id}", {"receipt_paper": "58mm"}, format="json"
    )
    assert resp.status_code == 200, resp.json()
    assert resp.json()["receipt_paper"] == "58mm"
    assert biz.client.get("/api/v1/auth/me").json()["device"]["receipt_paper"] == "58mm"
    rows = biz.client.get("/api/v1/audit-events").json()["results"]
    changed = [r for r in rows if r["action"] == "register.updated"]
    assert changed[0]["before"]["receipt_paper"] == "80mm"
    assert changed[0]["after"]["receipt_paper"] == "58mm"


def test_receipt_paper_has_two_widths_and_only_managers_change_it(make_business):
    biz = make_business()
    url = f"/api/v1/registers/{biz.register_id}"
    assert biz.client.patch(url, {"receipt_paper": "110mm"}, format="json").status_code == 400
    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    assert cashier.patch(url, {"receipt_paper": "58mm"}, format="json").status_code == 403
