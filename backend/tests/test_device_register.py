"""Step 2.5: a member turns the device they are using into a till for a register."""

import pytest

pytestmark = pytest.mark.django_db

URL = "/api/v1/devices/current/register"


def test_cashier_assigns_this_device_to_a_register_in_their_branch(make_business):
    biz = make_business()
    other = biz.client.post("/api/v1/branches", {"code": "B2", "name": "Two"}, format="json").json()
    other_register = biz.client.post(
        "/api/v1/registers",
        {"branch": other["id"], "code": "R1", "name": "Far till"},
        format="json",
    ).json()
    second = biz.client.post(
        "/api/v1/registers",
        {"branch": biz.branch_id, "code": "R2", "name": "Till 2"},
        format="json",
    ).json()
    cashier = biz.add_staff("cashier", "branch", [biz.branch_id])
    assert cashier.get("/api/v1/auth/me").json()["device"]["register_id"] is None

    resp = cashier.post(URL, {"register": second["id"]}, format="json")
    assert resp.status_code == 200, resp.json()
    me = cashier.get("/api/v1/auth/me").json()["device"]
    assert (me["register_id"], me["register_code"], me["branch_code"]) == (
        second["id"],
        "R2",
        "MAIN",
    )

    denied = cashier.post(URL, {"register": other_register["id"]}, format="json")
    assert denied.status_code == 403

    events = biz.client.get("/api/v1/audit-events?action=device.register_assigned").json()
    assert events["results"][0]["after"]["register_id"] == second["id"]


def test_member_without_sales_permission_cannot_turn_a_device_into_a_till(make_business):
    biz = make_business()
    clerk = biz.add_staff("stock_clerk", "business")
    resp = clerk.post(URL, {"register": biz.register_id}, format="json")
    assert resp.status_code == 403


def test_register_of_another_business_is_unknown(make_business):
    a, b = make_business(), make_business()
    resp = b.client.post(URL, {"register": a.register_id}, format="json")
    assert resp.status_code == 400
