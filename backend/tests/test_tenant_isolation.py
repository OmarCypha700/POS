"""M1 criterion 2: tenant B can never see or act on tenant A's records.

Routes are discovered from the URL resolver, so endpoints added later are covered without
editing this file. A detail route whose model has no fixture object fails the test, forcing
new resources to be added to the fixture.
"""

import io
import zipfile

import pytest
from django.urls import reverse

from apps.access_control.models import Role, ScopeAssignment
from apps.accounts.models import Device, Membership
from apps.audit.models import AuditEvent
from apps.catalogue.models import Category, Product
from apps.customers.models import Customer
from apps.expenses.models import Expense, ExpenseCategory
from apps.inventory.models import StockLevel, StockMovement
from apps.organisations.models import Branch, Register
from apps.platform_core.context import tenant_context
from apps.sales.models import Sale
from apps.sync.models import ConflictRecord

from .routes import api_routes
from .sync_helpers import Till

pytestmark = pytest.mark.django_db


@pytest.fixture
def two_tenants(make_business):
    a = make_business("Tenant A")
    b = make_business("Tenant B")
    cashier = a.add_staff("cashier", "branch", [a.branch_id])
    role = a.client.post(
        "/api/v1/roles",
        {"name": "A custom", "permissions": ["organisations.branch.view"]},
        format="json",
    )
    assert role.status_code == 201
    category = a.client.post("/api/v1/categories", {"name": "A household"}, format="json")
    assert category.status_code == 201, category.json()
    product = a.client.post(
        "/api/v1/products",
        {"name": "A soap", "price": "5.00", "sku": "A-SOAP", "category": category.json()["id"]},
        format="json",
    )
    assert product.status_code == 201, product.json()
    stock = a.client.post(
        "/api/v1/stock-adjustments",
        {"variant": product.json()["variant_id"], "branch": a.branch_id, "counted_quantity": "10"},
        format="json",
    )
    assert stock.status_code == 201, stock.json()
    till = Till(a.client, a.register_id)
    # Sell more than the 10 in stock so the sale also raises a conflict record.
    pushed = till.push_one(till.sale([(product.json(), 11)]))
    new_customer = till.customer("A customer", phone="0244000999")
    assert till.push_one(new_customer)["status"] == "accepted"
    expense_category = a.client.post(
        "/api/v1/expense-categories", {"name": "A fuel"}, format="json"
    )
    assert expense_category.status_code == 201, expense_category.json()
    expense = till.expense("12.00", category_id=expense_category.json()["id"])
    assert till.push_one(expense)["status"] == "accepted"
    assert pushed["status"] == "accepted_with_conflict", pushed
    with tenant_context(a.tenant_id):
        objects = {
            Branch: Branch.objects.get(pk=a.branch_id).pk,
            Register: Register.objects.get(pk=a.register_id).pk,
            Device: Device.objects.first().pk,
            Membership: Membership.objects.get(pk=cashier.membership_id).pk,
            Role: Role.objects.get(pk=role.json()["id"]).pk,
            AuditEvent: AuditEvent.objects.order_by("-seq").first().pk,
            Product: Product.objects.get(pk=product.json()["id"]).pk,
            Category: Category.objects.get(pk=category.json()["id"]).pk,
            Customer: Customer.objects.get(pk=new_customer["payload"]["customer"]["id"]).pk,
            ExpenseCategory: ExpenseCategory.objects.get(pk=expense_category.json()["id"]).pk,
            Expense: Expense.objects.get(pk=expense["payload"]["expense"]["id"]).pk,
            StockLevel: StockLevel.objects.get(pk=stock.json()["level"]["id"]).pk,
            StockMovement: StockMovement.objects.get(pk=stock.json()["movement"]["id"]).pk,
            Sale: Sale.objects.get(pk=pushed["sale_id"]).pk,
            ConflictRecord: ConflictRecord.objects.get(pk=pushed["conflicts"][0]["id"]).pk,
        }
        assignment_id = (
            ScopeAssignment.objects.filter(membership_id=cashier.membership_id).first().pk
        )
    a.extra.update(objects=objects, assignment_id=assignment_id)
    return a, b


def test_every_detail_route_returns_404_for_another_tenants_ids(two_tenants):
    a, b = two_tenants
    tested = []
    for route in api_routes():
        if "pk" not in route.kwargs:
            continue
        model = getattr(route.view_class, "isolation_model", None)
        assert model is not None, f"{route.path}: detail view must declare isolation_model"
        assert model in a.extra["objects"], f"Add a {model.__name__} to the isolation fixture"
        kwargs = {"pk": a.extra["objects"][model]}
        if "assignment_id" in route.kwargs:
            kwargs["assignment_id"] = a.extra["assignment_id"]
        url = reverse(route.name, kwargs=kwargs)
        for method in route.methods:
            resp = getattr(b.client, method)(url, {}, format="json")
            assert resp.status_code == 404, f"{method.upper()} {url} -> {resp.status_code}"
            tested.append(f"{method.upper()} {route.path}")
    assert len(tested) >= 10, tested


def _readable_body(resp):
    """The response as text; a zip download (data export) is unpacked so ids can be found."""
    if not getattr(resp, "streaming", False):
        return resp.content.decode()
    data = b"".join(resp.streaming_content)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return b"".join(zf.read(name) for name in zf.namelist()).decode()


def test_no_list_endpoint_returns_another_tenants_records(two_tenants):
    a, b = two_tenants
    a_ids = {str(v) for v in a.extra["objects"].values()} | {
        a.tenant_id,
        a.organisation_id,
        a.membership_id,
    }
    checked = 0
    for route in api_routes():
        if route.kwargs or "get" not in route.methods:
            continue
        resp = b.client.get(reverse(route.name))
        assert resp.status_code == 200, f"GET {route.path} -> {resp.status_code}"
        body = _readable_body(resp)
        leaked = [i for i in a_ids if i in body]
        assert not leaked, f"GET {route.path} leaked tenant A ids {leaked}"
        checked += 1
    assert checked >= 8


def test_cannot_reference_another_tenants_branch_when_creating(two_tenants):
    a, b = two_tenants
    resp = b.client.post(
        "/api/v1/registers", {"branch": a.branch_id, "code": "X1", "name": "Sneaky"}, format="json"
    )
    assert resp.status_code == 400
    assert "branch" in resp.json()["errors"]


def test_cannot_assign_another_tenants_role_or_scope(two_tenants):
    a, b = two_tenants
    member = b.add_staff("cashier", "business")
    a_role = str(a.extra["objects"][Role])
    resp = b.client.post(
        f"/api/v1/members/{member.membership_id}/assignments",
        {"role": a_role, "scope_type": "business"},
        format="json",
    )
    assert resp.status_code == 400
    resp = b.client.post(
        f"/api/v1/members/{member.membership_id}/assignments",
        {"role": b.role_id("supervisor"), "scope_type": "branch", "scope_ids": [a.branch_id]},
        format="json",
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "unknown_scope"


def test_login_selects_only_the_users_own_business(two_tenants):
    a, b = two_tenants
    me = b.client.get("/api/v1/auth/me").json()
    assert me["tenant_id"] == b.tenant_id
    assert me["organisation"]["id"] != a.organisation_id
