"""Step 5.1 (doc 19 §5.3): roles. Built-in roles are read-only (D-P1); custom roles start as a
copy, can be edited within what the editor has, show permissions added since, and can be
deleted only when nobody has them."""

import pytest

from apps.access_control.models import Permission
from apps.audit.models import AuditEvent
from apps.platform_core.context import platform_scope, tenant_context

from .sync_helpers import Till

pytestmark = pytest.mark.django_db


def roles(client):
    return {r["name"]: r for r in client.get("/api/v1/roles").json()}


def copy(client, role_id, name, **extra):
    return client.post(f"/api/v1/roles/{role_id}/copy", {"name": name, **extra}, format="json")


def test_the_list_says_what_each_role_is_and_how_many_have_it(make_business):
    biz = make_business()
    biz.add_staff("cashier", "branch", [biz.branch_id])
    gone = biz.add_staff("cashier", "branch", [biz.branch_id])
    biz.client.patch(
        f"/api/v1/members/{gone.membership_id}", {"status": "suspended"}, format="json"
    )
    listed = roles(biz.client)
    assert len(listed) == 9
    cashier, owner, clerk = listed["Cashier"], listed["Business Owner"], listed["Stock Clerk"]
    assert cashier["is_template"] and cashier["people"] == 1  # access turned off: not counted
    assert (cashier["gives_discount"], cashier["discount_limit"]) == (True, "5")
    assert (owner["gives_discount"], owner["discount_limit"], owner["people"]) == (True, None, 1)
    assert (clerk["gives_discount"], clerk["discount_limit"]) == (False, None)
    assert all(r["new_permissions"] == [] for r in listed.values())


def test_built_in_roles_are_read_only_but_their_discount_limit_can_be_set(make_business):
    biz = make_business()
    cashier = biz.role_id("cashier")
    for change in ({"name": "Till"}, {"description": "x"}, {"permissions": []}):
        resp = biz.client.patch(f"/api/v1/roles/{cashier}", change, format="json")
        assert resp.status_code == 403
        assert resp.json()["code"] == "template_role"
    resp = biz.client.delete(f"/api/v1/roles/{cashier}")
    assert resp.json()["code"] == "template_role"
    ok = biz.client.patch(
        f"/api/v1/approvals/discount-limits/{cashier}", {"max_percent": "7"}, format="json"
    )
    assert ok.status_code == 200


def test_a_copy_has_the_same_permissions_and_limit_and_is_audited(make_business):
    biz = make_business()
    source = roles(biz.client)["Cashier"]
    resp = copy(biz.client, source["id"], "Senior cashier", description="Cashier who can edit")
    assert resp.status_code == 201, resp.json()
    made = resp.json()
    assert made["permissions"] == source["permissions"]
    assert made["discount_limit"] == "5" and not made["is_template"] and made["people"] == 0
    assert made["description"] == "Cashier who can edit"
    with tenant_context(biz.tenant_id):
        event = AuditEvent.objects.get(action="role.created", target_id=made["id"])
    assert event.after["copied_from"] == "Cashier"
    assert copy(biz.client, source["id"], "Senior cashier").json()["code"] == "duplicate_name"
    owner = roles(biz.client)["Business Owner"]["id"]
    assert copy(biz.client, owner, "Co-owner").json()["code"] == "system_role"


def test_a_copy_never_gives_more_than_the_copier_has(make_business):
    biz = make_business()
    counter = biz.client.post(
        "/api/v1/roles",
        {"name": "Counter", "permissions": ["sales.sale.create", "sales.discount.give"]},
        format="json",
    ).json()["id"]
    biz.client.patch(
        f"/api/v1/approvals/discount-limits/{counter}", {"max_percent": "8"}, format="json"
    )
    maker = biz.client.post(
        "/api/v1/roles",
        {
            "name": "Role maker",
            "permissions": [
                "access_control.role.view",
                "access_control.role.create",
                "sales.sale.create",
                "sales.discount.give",
            ],
        },
        format="json",
    ).json()["id"]
    biz.client.patch(
        f"/api/v1/approvals/discount-limits/{maker}", {"max_percent": "3"}, format="json"
    )
    person = biz.add_staff_with_role(maker)
    made = copy(person, counter, "Counter 2")
    assert made.status_code == 201, made.json()
    assert made.json()["discount_limit"] == "3.00"  # 8% lowered to the copier's own 3%
    refused = copy(person, biz.role_id("cashier"), "Cashier 2")
    assert refused.json()["code"] == "privilege_escalation"


def test_a_custom_role_is_deleted_only_when_nobody_has_it(make_business):
    biz = make_business()
    made = copy(biz.client, biz.role_id("cashier"), "Weekend cashier").json()
    person = biz.add_staff_with_role(made["id"], "branch", [biz.branch_id])
    resp = biz.client.delete(f"/api/v1/roles/{made['id']}")
    assert resp.status_code == 409
    assert resp.json()["code"] == "role_in_use"
    # Access turned off still counts: their records name the role.
    biz.client.patch(
        f"/api/v1/members/{person.membership_id}", {"status": "suspended"}, format="json"
    )
    assert biz.client.delete(f"/api/v1/roles/{made['id']}").status_code == 409
    member = next(
        m for m in biz.client.get("/api/v1/members").json() if m["id"] == person.membership_id
    )
    assignment = member["assignments"][0]["id"]
    biz.client.delete(f"/api/v1/members/{person.membership_id}/assignments/{assignment}")
    assert biz.client.delete(f"/api/v1/roles/{made['id']}").status_code == 204
    assert "Weekend cashier" not in roles(biz.client)
    with tenant_context(biz.tenant_id):
        event = AuditEvent.objects.get(action="role.deleted")
    assert event.before["name"] == "Weekend cashier"


def test_permissions_added_later_are_marked_new_until_the_role_is_edited(make_business):
    biz = make_business()
    made = copy(biz.client, biz.role_id("cashier"), "Senior cashier").json()
    with platform_scope():
        Permission.objects.create(code="test.thing.do", module="test", description="Do a thing")
    listed = roles(biz.client)
    assert listed["Senior cashier"]["new_permissions"] == ["test.thing.do"]
    assert listed["Cashier"]["new_permissions"] == []  # built-in roles get them by themselves
    biz.client.patch(
        f"/api/v1/roles/{made['id']}", {"permissions": made["permissions"]}, format="json"
    )
    assert roles(biz.client)["Senior cashier"]["new_permissions"] == []
    # Renaming is audited with before and after.
    biz.client.patch(f"/api/v1/roles/{made['id']}", {"name": "Lead cashier"}, format="json")
    with tenant_context(biz.tenant_id):
        event = AuditEvent.objects.filter(action="role.updated").latest("seq")
    assert (event.before["name"], event.after["name"]) == ("Senior cashier", "Lead cashier")


def test_senior_cashier_end_to_end(make_business):
    """Doc 19 5.1 'done when': the person sees and can do exactly what the role allows."""
    biz = make_business()
    cashier = roles(biz.client)["Cashier"]
    made = copy(biz.client, cashier["id"], "Senior cashier").json()
    wanted = sorted(
        {*cashier["permissions"], "customers.customer.edit"} - {"customers.payment.record"}
    )
    resp = biz.client.patch(f"/api/v1/roles/{made['id']}", {"permissions": wanted}, format="json")
    assert resp.status_code == 200, resp.json()
    person = biz.add_staff_with_role(made["id"], "branch", [biz.branch_id], name="Efua Senior")
    assert sorted(person.get("/api/v1/auth/me").json()["permissions"]) == wanted
    owner_till = Till(biz.client, biz.register_id)
    event = owner_till.customer("Ama")
    owner_till.push_one(event)
    url = f"/api/v1/customers/{event['payload']['customer']['id']}"
    version = biz.client.get(url).json()["details_version"]
    change = {"name": "Ama Serwaa", "details_version": version}
    plain = biz.add_staff("cashier", "branch", [biz.branch_id])
    assert plain.patch(url, change, format="json").status_code == 403
    edited = person.patch(url, change, format="json")
    assert edited.status_code == 200, edited.json()
    assert person.get("/api/v1/expenses").status_code == 403  # not in the role
    assert person.post("/api/v1/stock-adjustments", {}, format="json").status_code == 403
