"""M1 criterion 2: tenant B can never see or act on tenant A's records.

Routes are discovered from the URL resolver, so endpoints added later are covered without
editing this file. A detail route whose model has no fixture object fails the test, forcing
new resources to be added to the fixture.
"""

import io
import uuid
import zipfile
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.access_control.models import Role, ScopeAssignment
from apps.accounts.models import Device, Membership
from apps.approvals.models import ApprovalDelegation, ApprovalRequest
from apps.audit.models import AuditEvent
from apps.cash_management.models import CashMovement, DrawerOpening, Shift
from apps.catalogue.models import Category, Product
from apps.customers.models import Customer
from apps.expenses.models import Expense, ExpenseCategory
from apps.inventory.models import (
    Batch,
    BatchLevel,
    StockLevel,
    StockMovement,
    Stocktake,
    StockTransfer,
)
from apps.labels.models import LabelPrintJob, LabelTemplate
from apps.migration import report
from apps.migration.models import MoveReport
from apps.migration.package import database_totals
from apps.organisations.models import Branch, DisplaySlide, Organisation, Register
from apps.payments.models import PaymentAttempt, ProviderAccount, ProviderRefund
from apps.platform_core.context import tenant_context
from apps.pricing.models import PaymentFeeSchedule, PriceRecommendationRun
from apps.purchasing.models import GoodsReceipt, PurchaseOrder, Supplier
from apps.sales.models import Sale
from apps.sync.models import ConflictRecord
from conftest import PASSWORD

from .routes import api_routes
from .sync_helpers import Till

pytestmark = pytest.mark.django_db


def _keep_a_report(tenant_id):
    """A report of that business, as one move would have left it. Returns its package id."""
    migration_id = str(uuid.uuid4())
    with tenant_context(tenant_id):
        totals = database_totals(tenant_id)
        manifest = {
            "tenant_id": str(tenant_id),
            "migration_id": migration_id,
            "exported_at": timezone.now().isoformat(),
            "format_version": "1.6",
            "entities": [],
            "source": {"app_version": "test"},
            "totals": totals,
        }
        result = {"counts": {}, "totals": totals}
        report.save(
            report.build(
                manifest,
                package_sha256="0" * 64,
                result=result,
                differences=[],
                passed=True,
                branches={},
                business=str(tenant_id),
                schema={},
            )
        )
    return migration_id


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
    # Batches (doc 30) are on for both, so their lists answer; only A has a batch.
    for business in (a, b):
        with tenant_context(business.tenant_id):
            Organisation.objects.filter(pk=business.organisation_id).update(
                modules={"batches": True}
            )
    with tenant_context(a.tenant_id):
        batch = Batch.objects.create(
            variant_id=product.json()["variant_id"], number="A-LOT", expiry_date="2030-01-31"
        )
        BatchLevel.objects.create(batch=batch, branch_id=a.branch_id, on_hand=1)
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
    shift = till.open_shift("50.00")
    assert till.push_one(shift)["status"] == "accepted"
    shift_id = shift["payload"]["shift"]["id"]
    movement = till.cash_movement(shift_id, "payout", "5.00", reason="A porter")
    assert till.push_one(movement)["status"] == "accepted"
    # Step 7.5: a cash drawer opening (seen only in shift details and the audit log).
    opening = till.drawer_opened("no_sale", shift_id=shift_id, note="A drawer check")
    assert till.push_one(opening)["status"] == "accepted"
    asked = cashier.post(
        "/api/v1/approvals/requests",
        {"action": "sales.refund", "summary": "Refund A soap", "amount": "5.00"},
        format="json",
    )
    assert asked.status_code == 201, asked.json()
    assert pushed["status"] == "accepted_with_conflict", pushed
    # A transfer to a second branch and a stocktake (step 4.6).
    second = a.client.post("/api/v1/branches", {"code": "B2", "name": "A second"}, format="json")
    assert second.status_code == 201, second.json()
    restock = a.client.post(
        "/api/v1/stock-adjustments",
        {"variant": product.json()["variant_id"], "branch": a.branch_id, "counted_quantity": "9"},
        format="json",
    )
    assert restock.status_code == 201, restock.json()
    transfer = a.client.post(
        "/api/v1/stock-transfers",
        {
            "from_branch": a.branch_id,
            "to_branch": second.json()["id"],
            "lines": [{"variant": product.json()["variant_id"], "quantity": "2"}],
        },
        format="json",
    )
    assert transfer.status_code == 201, transfer.json()
    stocktake = a.client.post("/api/v1/stocktakes", {"branch": a.branch_id}, format="json")
    assert stocktake.status_code == 201, stocktake.json()
    # A supplier, a purchase order and goods received (step 4.7).
    supplier = a.client.post("/api/v1/suppliers", {"name": "A wholesaler"}, format="json")
    assert supplier.status_code == 201, supplier.json()
    order = a.client.post(
        "/api/v1/purchase-orders",
        {
            "supplier": supplier.json()["id"],
            "branch": a.branch_id,
            "lines": [{"variant": product.json()["variant_id"], "quantity": "3"}],
        },
        format="json",
    )
    assert order.status_code == 201, order.json()
    receipt = a.client.post(
        "/api/v1/goods-receipts",
        {
            "supplier": supplier.json()["id"],
            "branch": a.branch_id,
            "lines": [
                {"variant": product.json()["variant_id"], "quantity": "2", "unit_cost": "3.00"}
            ],
        },
        format="json",
    )
    assert receipt.status_code == 201, receipt.json()
    # Step 6.1: a provider account and a payment asked through it.
    account = a.client.post(
        "/api/v1/payment-accounts",
        {
            "provider": "fake",
            "mode": "test",
            "credentials": {"secret_key": "sk_fake_A_1234", "webhook_secret": "whsec_A_1234"},
            "password": PASSWORD,
        },
        format="json",
    )
    assert account.status_code == 201, account.json()
    attempt = a.client.post(
        "/api/v1/payment-attempts",
        {
            "id": "0192f000-0000-7000-8000-00000000a001",
            "register": a.register_id,
            "amount": "11.00",
            "channel": "momo",
            "network": "mtn",
            "phone": "0241234569",
        },
        format="json",
    )
    assert attempt.status_code == 201, attempt.json()
    fees = a.client.post(
        "/api/v1/fee-schedules",
        {
            "method": "card",
            "rate_percent": "1",
            "effective_from": "2026-01-01",
            "source": "Example only",
            "checked_on": "2026-01-01",
        },
        format="json",
    )
    assert fees.status_code == 201, fees.json()
    # Step 7.1: label templates (the starters) and a print job.
    templates = a.client.get("/api/v1/label-templates")
    assert templates.status_code == 200, templates.json()
    template_id = templates.json()["results"][0]["id"]
    job = a.client.post(
        "/api/v1/label-print-jobs",
        {
            "template": template_id,
            "branch": a.branch_id,
            "lines": [{"variant": product.json()["variant_id"], "copies": 2}],
        },
        format="json",
    )
    assert job.status_code == 201, job.json()
    with tenant_context(a.tenant_id):
        # An offline approval key (step 4.5); its public key is never checked here.
        delegation = ApprovalDelegation.objects.create(
            membership_id=a.membership_id,
            device=Device.objects.first(),
            algorithm="Ed25519",
            public_key="A" * 43 + "=",
            actions=["sales.refund"],
            expires_at=timezone.now() + timedelta(days=7),
        )
        objects = {
            Branch: Branch.objects.get(pk=a.branch_id).pk,
            Register: Register.objects.get(pk=a.register_id).pk,
            DisplaySlide: DisplaySlide.objects.create(
                kind="text", headline="Fresh bread"
            ).pk,  # doc 29
            Device: Device.objects.first().pk,
            Membership: Membership.objects.get(pk=cashier.membership_id).pk,
            Role: Role.objects.get(pk=role.json()["id"]).pk,
            AuditEvent: AuditEvent.objects.order_by("-seq").first().pk,
            Product: Product.objects.get(pk=product.json()["id"]).pk,
            Category: Category.objects.get(pk=category.json()["id"]).pk,
            Customer: Customer.objects.get(pk=new_customer["payload"]["customer"]["id"]).pk,
            ExpenseCategory: ExpenseCategory.objects.get(pk=expense_category.json()["id"]).pk,
            Expense: Expense.objects.get(pk=expense["payload"]["expense"]["id"]).pk,
            Shift: Shift.objects.get(pk=shift_id).pk,
            ApprovalRequest: ApprovalRequest.objects.get(pk=asked.json()["request"]["id"]).pk,
            ApprovalDelegation: delegation.pk,
            CashMovement: CashMovement.objects.get(pk=movement["payload"]["movement"]["id"]).pk,
            Batch: batch.pk,
            BatchLevel: BatchLevel.objects.get(batch=batch).pk,
            StockLevel: StockLevel.objects.get(pk=stock.json()["level"]["id"]).pk,
            StockMovement: StockMovement.objects.get(pk=stock.json()["movement"]["id"]).pk,
            Sale: Sale.objects.get(pk=pushed["sale_id"]).pk,
            ConflictRecord: ConflictRecord.objects.get(pk=pushed["conflicts"][0]["id"]).pk,
            StockTransfer: StockTransfer.objects.get(pk=transfer.json()["id"]).pk,
            Stocktake: Stocktake.objects.get(pk=stocktake.json()["id"]).pk,
            Supplier: Supplier.objects.get(pk=supplier.json()["id"]).pk,
            PurchaseOrder: PurchaseOrder.objects.get(pk=order.json()["id"]).pk,
            GoodsReceipt: GoodsReceipt.objects.get(pk=receipt.json()["id"]).pk,
            ProviderAccount: ProviderAccount.objects.get(pk=account.json()["id"]).pk,
            PaymentAttempt: PaymentAttempt.objects.get(pk=attempt.json()["id"]).pk,
            PaymentFeeSchedule: PaymentFeeSchedule.objects.get(pk=fees.json()["id"]).pk,
            LabelTemplate: LabelTemplate.objects.get(pk=template_id).pk,
            LabelPrintJob: LabelPrintJob.objects.get(pk=job.json()["id"]).pk,
            DrawerOpening: DrawerOpening.objects.get(pk=opening["payload"]["opening"]["id"]).pk,
        }
        paid = PaymentAttempt.objects.get(pk=attempt.json()["id"])
        objects[ProviderRefund] = ProviderRefund.objects.create(  # step 6.4
            attempt=paid,
            account_id=paid.account_id,
            provider=paid.provider,
            reference="acr_isolation",
            source="not_used",
            status="awaiting_approval",
            amount=paid.amount,
            currency=paid.currency,
            reason="Isolation check",
            branch_id=paid.branch_id,
            requested_by_id=cashier.membership_id,
            requested_at=timezone.now(),
        ).pk
        objects[PriceRecommendationRun] = PriceRecommendationRun.objects.create(  # step 6.7
            number=1,
            strategy="keep_profit",
            currency="GHS",
            ran_by_id=cashier.membership_id,
            ran_at=timezone.now(),
        ).pk
        assignment_id = (
            ScopeAssignment.objects.filter(membership_id=cashier.membership_id).first().pk
        )
        variant_id = product.json()["variant_id"]
    # Step 9.6: each business has a move report, so the report endpoints answer for both
    # and a leak of A's would show.
    objects[MoveReport] = _keep_a_report(a.tenant_id)
    _keep_a_report(b.tenant_id)
    a.extra.update(objects=objects, assignment_id=assignment_id, variant_id=variant_id)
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
        if "variant_id" in route.kwargs:
            kwargs["variant_id"] = a.extra["variant_id"]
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


# Downloads that need a period: today's (the audit export is unpacked and searched too).
def _required_query(name):
    today = str(timezone.localdate())
    return {"audit-event-export": {"from": today, "to": today}}.get(name, {})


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
        resp = b.client.get(reverse(route.name), _required_query(route.name))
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


# Routes keyed by something other than a record id (step 4.10 review). The detail and list
# tests above skip them, so each is checked here; a new one must be added.
OTHER_KEYED_ROUTES = {
    "api/v1/approvals/policies/<str:action_code>",
    "api/v1/approvals/discount-limits/<uuid:role_id>",
    "api/v1/reports/sales/<str:key>",
    "api/v1/reports/stock/<str:key>",
    "api/v1/reports/payments/<str:key>",
    "api/v1/payments/webhooks/<str:provider>/<uuid:account_id>",
}


def test_routes_keyed_by_a_name_stay_inside_the_business(two_tenants):
    from apps.reporting.payment_reports import PAYMENT_REPORTS
    from apps.reporting.reports import SALES_REPORTS, STOCK_REPORTS

    a, b = two_tenants
    found = {r.path for r in api_routes() if r.kwargs and "pk" not in r.kwargs}
    assert found == OTHER_KEYED_ROUTES, "Check the new route for isolation, then list it here"

    # A provider webhook for A's account, signed with B's secret, is refused and changes
    # nothing (it is public: the signature is the only key; test_payments covers the rest).
    from apps.payments.providers.fake import sign

    body = b'{"id": "evt_b", "event": "charge.success", "data": {"reference": "acp_x"}}'
    hook = b.client.post(
        f"/api/v1/payments/webhooks/fake/{a.extra['objects'][ProviderAccount]}",
        body,
        content_type="application/json",
        HTTP_X_FAKE_SIGNATURE=sign(body, "whsec_B_1234"),
    )
    assert hook.status_code == 401

    # A role of another business cannot be given a discount limit.
    url = f"/api/v1/approvals/discount-limits/{a.role_id('cashier')}"
    assert b.client.patch(url, {"max_percent": "7.5"}, format="json").status_code == 404

    # Changing an approval rule changes it in one's own business only.
    before = a.client.get("/api/v1/approvals/policies").json()
    changed = b.client.patch(
        "/api/v1/approvals/policies/sales.refund", {"threshold_amount": "50.00"}, format="json"
    )
    assert changed.status_code == 200, changed.json()
    assert a.client.get("/api/v1/approvals/policies").json() == before

    # Reports: A's figures exist; B sees none of them and cannot ask for A's branch.
    assert a.client.get("/api/v1/reports/stock/on-hand").json()["rows"]
    assert a.client.get("/api/v1/reports/sales/by-product").json()["rows"]
    reports = (("sales", SALES_REPORTS), ("stock", STOCK_REPORTS), ("payments", PAYMENT_REPORTS))
    for kind, catalogue in reports:
        for key in catalogue:
            resp = b.client.get(f"/api/v1/reports/{kind}/{key}")
            assert resp.status_code == 200, f"{kind}/{key} -> {resp.status_code}"
            shown = [r for r in resp.json()["rows"] if _has_figures(r)]
            assert shown == [], f"{kind}/{key} shows another business's rows"
            other = b.client.get(f"/api/v1/reports/{kind}/{key}?branch={a.branch_id}")
            assert other.status_code == 404, f"{kind}/{key}?branch=A -> {other.status_code}"


def _has_figures(row):
    """Some reports list every day or payment method, with zeros when nothing happened: a
    row counts only if it has a figure other than zero."""
    from decimal import Decimal, InvalidOperation

    for value in row.values():
        try:
            if value not in (None, "") and Decimal(str(value)) != 0:
                return True
        except InvalidOperation:
            continue  # a label (date, method, name)
    return False
