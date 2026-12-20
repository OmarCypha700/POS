"""Step M.1 (doc 27 §5.2): a module that is off is refused by the API and absent from `/me`,
while roles keep their permissions and nothing done offline is refused or flagged."""

import uuid

import pytest
from django.urls import reverse

from apps.access_control.models import RolePermission
from apps.organisations import modules
from apps.organisations.models import Organisation
from apps.platform_core.context import tenant_context
from apps.sync.models import ConflictRecord

from .routes import api_routes
from .sync_helpers import Till, product

WITH_PERMISSIONS = [module for module in modules.MODULES if module.permissions]

# No API view asks for these: what they allow reaches the server through sync, so only the
# screens and tills (which go by `/me`) stop it.
NOT_ON_AN_ENDPOINT = {
    "sales.credit.give",
    "customers.customer.create",
    "customers.payment.record",
    "expenses.expense.record",
}


def set_modules(business, **choices):
    with tenant_context(business.tenant_id):
        Organisation.objects.filter(pk=business.organisation_id).update(modules=choices)


def permissions(client):
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 200, response.json()
    return set(response.json()["permissions"])


def endpoints(codes):
    """(method, url, code) for every API action that asks for one of `codes`."""
    for route in api_routes():
        declared = getattr(route.view_class, "required_permissions", None) or {}
        for method, action in route.methods.items():
            code = declared.get(action, declared.get(method.upper()))
            if code in codes:
                kwargs = {name: str(uuid.uuid4()) for name in route.kwargs}
                yield method, reverse(route.name, kwargs=kwargs), code


def call(client, method, url):
    return getattr(client, method)(url, {}, format="json")


@pytest.mark.parametrize("module", WITH_PERMISSIONS, ids=lambda m: m.key)
def test_a_module_that_is_off_is_refused_and_absent(make_business, module):
    owner = make_business()  # the owner holds every permission
    codes = set(module.permissions)
    assert codes <= permissions(owner.client)

    set_modules(owner, **{module.key: False})

    assert not codes & permissions(owner.client)
    found = list(endpoints(codes))
    assert codes - {code for _m, _u, code in found} == codes & NOT_ON_AN_ENDPOINT
    for method, url, code in found:
        response = call(owner.client, method, url)
        assert response.status_code == 403, (method, url, code, response.status_code)
        assert response.json()["code"] == "module_off", (method, url, response.json())
        assert module.name in response.json()["detail"]


def test_me_names_the_modules_that_are_off(make_business):
    owner = make_business()

    def off():
        return owner.client.get("/api/v1/auth/me").json()["organisation"]["modules_off"]

    assert off() == ["batches", "customer_display"]  # both start off (docs 30, 29)
    set_modules(owner, transfers=False, customers=False)
    assert off() == ["customers", "credit", "transfers", "batches", "customer_display"]
    set_modules(owner, transfers=False, customers=False, customer_display=True, batches=True)
    assert off() == ["customers", "credit", "transfers"]


def test_a_module_that_needs_another_goes_off_with_it(make_business):
    owner = make_business()
    set_modules(owner, customers=False, credit=True)
    assert "sales.credit.give" not in permissions(owner.client)


def test_turning_it_on_again_gives_back_what_each_person_had(make_business):
    owner = make_business()
    cashier = owner.add_staff("cashier", "branch", [owner.branch_id])
    with tenant_context(owner.tenant_id):
        roles = set(RolePermission.objects.values_list("role_id", "permission_id"))
    before = permissions(cashier)

    set_modules(owner, customers=False)
    assert not {c for c in permissions(cashier) if c.startswith("customers.")}
    with tenant_context(owner.tenant_id):
        assert set(RolePermission.objects.values_list("role_id", "permission_id")) == roles

    set_modules(owner)
    assert permissions(cashier) == before


def test_one_business_turning_a_module_off_leaves_another_alone(make_business):
    mine, other = make_business(), make_business()
    set_modules(mine, expenses=False)
    assert other.client.get("/api/v1/expenses").status_code == 200
    assert "expenses.expense.view" in permissions(other.client)


def test_someone_without_the_permission_is_told_that_not_that_it_is_off(make_business):
    owner = make_business()
    clerk = owner.add_staff("stock_clerk", "branch", [owner.branch_id])
    set_modules(owner, expenses=False)
    response = clerk.get("/api/v1/expenses")
    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"


def test_a_plan_without_a_module_still_answers_for_the_plan(make_business):
    """The free plan has no labels: the screen keeps saying so, as before this step."""
    free = make_business(plan=None)
    assert "labels.label.print" in permissions(free.client)
    response = free.client.post("/api/v1/labels/jobs", {}, format="json")
    assert response.json().get("code") != "module_off", response.json()


def test_a_business_that_chose_nothing_loses_no_permission(make_business):
    for plan in (None, "business"):
        owner = make_business(plan=plan)
        with tenant_context(owner.tenant_id):
            assert modules.hidden_permissions() == set()


def test_what_a_till_recorded_offline_is_kept_and_not_flagged(make_business):
    owner = make_business()
    till = Till(owner.client, owner.register_id)
    milo = product(owner.client, stock="10", branch=owner.branch_id)
    customer = till.customer("Ama", credit_limit="500")
    customer_id = customer["payload"]["customer"]["id"]
    events = [
        customer,
        till.sale([(milo, 1)], tenders=[("credit", "35.00")], customer_id=customer_id),
        till.payment(customer_id, "5.00", method="cash"),
        till.expense("5.00"),
    ]

    set_modules(owner, customers=False, credit=False, expenses=False)

    for event in events:
        result = till.push_one(event)
        assert result["status"] == "accepted", (event["type"], result)
    with tenant_context(owner.tenant_id):
        assert not list(ConflictRecord.objects.values_list("type", flat=True))
