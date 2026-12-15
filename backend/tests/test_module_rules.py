"""Step M.2 (doc 27 §4.2): what stops a module being turned off, and changing the switches."""

import pytest

from apps.accounts.models import Membership
from apps.audit import sentences
from apps.audit.models import AuditEvent
from apps.organisations import modules
from apps.organisations.models import Organisation
from apps.platform_core.context import tenant_context
from apps.platform_core.errors import (
    ConflictError,
    DomainError,
    EntitlementExceeded,
    NotFoundError,
)

from .sync_helpers import Till, product


def switch(business, **changes):
    with tenant_context(business.tenant_id):
        organisation = Organisation.objects.get(pk=business.organisation_id)
        actor = Membership.objects.get(pk=business.membership_id)
        return modules.set_switches(organisation, changes, actor=actor)


def refused(business, **changes):
    """The reasons the change was refused for; nothing of it may have been saved."""
    with tenant_context(business.tenant_id):
        before = Organisation.objects.values("modules", "use_shifts").get(
            pk=business.organisation_id
        )
    with tenant_context(business.tenant_id):
        organisation = Organisation.objects.get(pk=business.organisation_id)
        # What a screen would show for a switch is what the change is refused for.
        shown = [r for key in changes for r in modules.blockers(key, organisation)]
    with pytest.raises(ConflictError) as error:
        switch(business, **changes)
    assert set(error.value.extra["reasons"]) <= set(shown)
    with tenant_context(business.tenant_id):
        after = Organisation.objects.values("modules", "use_shifts").get(
            pk=business.organisation_id
        )
    assert after == before
    assert error.value.code == "module_in_use"
    return error.value.extra["reasons"]


def post(client, url, body=None, expect=201):
    response = client.post(url, body or {}, format="json")
    assert response.status_code == expect, response.json()
    return response.json()


def test_a_switch_is_saved_audited_and_reversible(make_business):
    owner = make_business()
    assert not switch(owner, expenses=False)["expenses"].on
    with tenant_context(owner.tenant_id):
        assert Organisation.objects.get(pk=owner.organisation_id).modules == {"expenses": False}
        event = AuditEvent.objects.filter(action="organisation.updated").latest("occurred_at")
        assert event.after["modules"] == {"expenses": False}
    assert switch(owner, expenses=None)["expenses"].on
    with tenant_context(owner.tenant_id):
        assert Organisation.objects.get(pk=owner.organisation_id).modules == {}


def test_till_shifts_are_kept_in_their_own_column(make_business):
    owner = make_business()
    assert not switch(owner, shifts=False)["shifts"].on
    with tenant_context(owner.tenant_id):
        org = Organisation.objects.get(pk=owner.organisation_id)
        assert org.use_shifts is False and org.modules == {}


def test_only_what_the_plan_includes_can_be_turned_on(make_business):
    free = make_business(plan=None)
    with pytest.raises(EntitlementExceeded):
        switch(free, labels=True)
    switch(free, labels=False)  # choosing it off is always allowed


def test_an_unknown_module_is_refused(make_business):
    with pytest.raises(NotFoundError):
        switch(make_business(), kitchen=True)


@pytest.mark.parametrize("value", ["false", 0, 1])
def test_a_switch_takes_only_on_off_or_default(make_business, value):
    owner = make_business()
    with pytest.raises(DomainError):
        switch(owner, expenses=value)
    with tenant_context(owner.tenant_id):
        assert Organisation.objects.get(pk=owner.organisation_id).modules == {}


def test_customers_and_credit_sales_go_off_in_order_or_together(make_business):
    owner = make_business()
    assert refused(owner, customers=False) == ["Turn off “Credit sales” first."]
    states = switch(owner, customers=False, credit=False)
    assert not states["customers"].on and not states["credit"].on
    with pytest.raises(ConflictError) as error:
        switch(owner, credit=True)
    assert error.value.code == "module_needs"
    switch(owner, credit=True, customers=True)


def test_one_refused_switch_saves_none_of_them(make_business):
    owner = make_business()
    refused(owner, expenses=False, customers=False)


def test_money_owed_by_a_customer_keeps_customers_on_but_not_credit(make_business):
    owner = make_business()
    till = Till(owner.client, owner.register_id)
    milo = product(owner.client, stock="10", branch=owner.branch_id)
    customer = till.customer("Ama", credit_limit="500")
    customer_id = customer["payload"]["customer"]["id"]
    assert till.push_one(customer)["status"] == "accepted"
    sale = till.sale([(milo, 1)], tenders=[("credit", "35.00")], customer_id=customer_id)
    assert till.push_one(sale)["status"] == "accepted"

    switch(owner, credit=False)  # no new credit; what is owed can still be collected
    assert refused(owner, customers=False) == ["1 customer still owes money."]

    paid = till.payment(customer_id, "40.00", method="cash")  # more than the 35.00 owed
    assert till.push_one(paid)["status"].startswith("accepted")
    assert refused(owner, customers=False) == ["You still hold money for 1 customer."]


def test_an_open_order_or_money_owed_keeps_purchasing_on(make_business):
    owner = make_business()
    client = owner.client
    rice = post(
        client, "/api/v1/products", {"name": "Rice", "price": "20.00", "cost_price": "5.00"}
    )["variant_id"]
    supplier = post(client, "/api/v1/suppliers", {"name": "Accra Wholesale"})["id"]
    order = post(
        client,
        "/api/v1/purchase-orders",
        {
            "supplier": supplier,
            "branch": str(owner.branch_id),
            "lines": [{"variant": rice, "quantity": "2", "unit_cost": "5.00"}],
        },
    )
    switch(owner, purchasing=False)  # a draft is not an order yet
    switch(owner, purchasing=True)

    post(client, f"/api/v1/purchase-orders/{order['id']}/place", expect=200)
    assert refused(owner, purchasing=False) == ["1 purchase order is still open."]
    post(client, f"/api/v1/purchase-orders/{order['id']}/cancel", {"reason": "Not needed"}, 200)

    post(client, "/api/v1/suppliers", {"name": "Kumasi Traders", "opening_balance": "120.00"})
    post(client, "/api/v1/suppliers", {"name": "Tema Stores", "opening_balance": "-30.00"})
    assert refused(owner, purchasing=False) == [
        "You still owe 1 supplier.",
        "1 supplier still holds money of yours.",
    ]


def test_stock_on_the_way_keeps_transfers_on(make_business):
    owner = make_business()
    client = owner.client
    soap = product(client, "Soap", "10.00", stock="20", branch=owner.branch_id)
    second = post(client, "/api/v1/branches", {"code": "KSI", "name": "Kumasi"})["id"]
    transfer = post(
        client,
        "/api/v1/stock-transfers",
        {
            "from_branch": str(owner.branch_id),
            "to_branch": second,
            "lines": [{"variant": soap["variant_id"], "quantity": "2"}],
        },
    )
    assert refused(owner, transfers=False) == ["1 transfer is still in transit."]
    post(client, f"/api/v1/stock-transfers/{transfer['id']}/receive", expect=200)
    assert not switch(owner, transfers=False)["transfers"].on


def test_a_price_change_waiting_keeps_the_assistant_on(make_business):
    owner = make_business()
    planner = owner.add_staff("inventory_manager", name="Esi Stock")
    product(owner.client, "Milo", "10.00", cost_price="7.00")
    run = post(
        planner,
        "/api/v1/price-runs",
        {
            "strategy": "change_percent",
            "change_percent": "10",
            "all_products": True,
            "mix": [{"schedule": None, "share_percent": "100", "label": "Cash"}],
            "mix_source": "Example mix",
        },
    )
    switch(owner, pricing=False)  # suggestions nobody asked about block nothing
    switch(owner, pricing=True)

    chosen = [line["id"] for line in run["lines"] if line["status"] == "change"]
    post(
        planner,
        f"/api/v1/price-runs/{run['id']}/ask",
        {"line_ids": chosen, "reason": "New season"},
        200,
    )
    waiting = ["A price change is waiting to be approved or applied."]
    assert refused(owner, pricing=False) == waiting

    post(planner, f"/api/v1/price-runs/{run['id']}/withdraw", expect=200)
    assert not switch(owner, pricing=False)["pricing"].on


def test_one_business_is_not_held_back_by_another(make_business):
    busy, idle = make_business(), make_business()
    post(busy.client, "/api/v1/suppliers", {"name": "Owed", "opening_balance": "10.00"})
    refused(busy, purchasing=False)
    assert not switch(idle, purchasing=False)["purchasing"].on


# ------------------------------------------------------------ the API (step M.3)

FEATURES = "/api/v1/organisation/features"


def rows(response):
    assert response.status_code == 200, response.json()
    return {row["key"]: row for row in response.json()}


def test_the_owner_reads_and_changes_the_switches(make_business):
    owner = make_business()
    found = rows(owner.client.get(FEATURES))
    assert list(found) == [module.key for module in modules.MODULES]
    assert found["customers"]["blockers"] == ["Turn off \u201cCredit sales\u201d first."]
    assert found["expenses"]["on"] and found["expenses"]["choice"] is None

    changed = rows(owner.client.patch(FEATURES, {"changes": {"expenses": False}}, format="json"))
    assert not changed["expenses"]["on"] and changed["expenses"]["choice"] is False
    assert owner.client.get("/api/v1/expenses").json()["code"] == "module_off"
    changed = rows(owner.client.patch(FEATURES, {"changes": {"expenses": True}}, format="json"))
    assert owner.client.get("/api/v1/expenses").status_code == 200


def test_a_refused_change_says_why(make_business):
    owner = make_business()
    response = owner.client.patch(FEATURES, {"changes": {"customers": False}}, format="json")
    assert response.status_code == 409
    assert response.json()["code"] == "module_in_use"
    assert response.json()["reasons"] == ["Turn off \u201cCredit sales\u201d first."]
    bad = owner.client.patch(FEATURES, {"changes": {"expenses": "no"}}, format="json")
    assert bad.status_code == 400 and bad.json()["code"] == "validation_error"


def test_the_plan_is_named_for_a_module_it_lacks(make_business):
    found = rows(make_business(plan=None).client.get(FEATURES))
    assert not found["labels"]["allowed"]
    assert found["labels"]["plan_needed"] == "Paid Mobile POS"
    assert found["shifts"]["default_on"] is False and found["shifts"]["choice"] is None


def test_only_those_who_edit_the_business_see_or_change_them(make_business):
    owner = make_business()
    cashier = owner.add_staff("cashier", "branch", [owner.branch_id])
    assert cashier.get(FEATURES).status_code == 403
    response = cashier.patch(FEATURES, {"changes": {"expenses": False}}, format="json")
    assert response.status_code == 403


def test_the_role_screen_is_told_what_is_switched_off(make_business):
    owner = make_business()
    owner.client.patch(FEATURES, {"changes": {"expenses": False}}, format="json")
    found = {p["code"]: p for p in owner.client.get("/api/v1/permissions").json()}
    assert found["expenses.expense.view"]["switched_off"] == "Expenses"
    assert found["expenses.expense.view"]["held_while_off"]
    assert found["sales.sale.create"]["switched_off"] is None
    assert not found["sales.sale.create"]["held_while_off"]


def test_the_audit_log_words_the_switches_as_the_screen_does(make_business):
    assert sentences.MODULE_NAMES == {module.key: module.name for module in modules.MODULES}
    owner = make_business()
    owner.client.patch(FEATURES, {"changes": {"expenses": False}}, format="json")
    events = owner.client.get("/api/v1/audit-events?action=organisation.updated").json()
    words = str(events["results"][0])
    assert "Expenses off" in words and "the defaults" in words


def test_a_role_can_be_given_a_permission_while_its_module_is_off(make_business):
    owner = make_business()
    role = post(
        owner.client,
        f"/api/v1/roles/{owner.role_id('cashier')}/copy",
        {"name": "Till and expenses"},
    )
    owner.client.patch(FEATURES, {"changes": {"expenses": False}}, format="json")

    wanted = sorted({*role["permissions"], "expenses.expense.view"})
    response = owner.client.patch(
        f"/api/v1/roles/{role['id']}", {"permissions": wanted}, format="json"
    )
    assert response.status_code == 200, response.json()
    assert "expenses.expense.view" in response.json()["permissions"]
