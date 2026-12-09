"""Voids, returns and refunds (step 4.4, doc 16 §3, §4.3, D4, D6, D7; exit criteria 2, 6, 7).

The money maths is in the golden vectors (test_sale_vectors.py). Here: what the server
records, that the sale itself never changes, and that stock, cash expected, customer debt
and the daily summary all agree afterwards. Over-returns, over-refunds and missing approvals
are kept and flagged, never refused."""

from decimal import Decimal

import pytest

from apps.access_control.models import RolePermission
from apps.approvals.models import ApprovalRequest
from apps.audit.models import AuditEvent
from apps.cash_management.models import Shift
from apps.customers.models import Customer, CustomerLedgerEntry
from apps.inventory.models import StockLevel, StockMovement
from apps.platform_core.context import tenant_context
from apps.sales.models import Sale, SaleReversal
from apps.sync.models import ConflictRecord

from .sync_helpers import Till, past, product

pytestmark = pytest.mark.django_db


@pytest.fixture
def shop(make_business):
    biz = make_business()
    biz.cashier = biz.add_staff("cashier", "branch", [biz.branch_id], name="Yaw Cashier")
    biz.supervisor = biz.add_staff("supervisor", "branch", [biz.branch_id], name="Ama Supervisor")
    biz.milo = product(biz.client, "Milo", "35.00", stock=10, branch=biz.branch_id)
    biz.sugar = product(biz.client, "Sugar", "12.00", stock=10, branch=biz.branch_id)
    return biz


def on_hand(shop, prod):
    with tenant_context(shop.tenant_id):
        return StockLevel.objects.get(variant_id=prod["variant_id"]).on_hand


def flags(shop):
    with tenant_context(shop.tenant_id):
        return sorted(ConflictRecord.objects.values_list("type", flat=True))


def approve(shop, *, action, sale_id, amount, by=None):
    asked = shop.cashier.post(
        "/api/v1/approvals/requests",
        {
            "action": action,
            "summary": "Refund",
            "amount": amount,
            "target_type": "sale",
            "target_id": sale_id,
            "reason": "Customer brought it back",
        },
        format="json",
    )
    assert asked.status_code == 201, asked.json()
    request_id = asked.json()["request"]["id"]
    decided = (by or shop.supervisor).post(
        f"/api/v1/approvals/requests/{request_id}/decide", {"decision": "approved"}, format="json"
    )
    assert decided.status_code == 200, decided.json()
    return [{"request_id": request_id, "action": action}]


def test_a_cashier_voids_their_own_sale_within_five_minutes_without_approval(shop):
    till = Till(shop.cashier, shop.register_id)
    sale = till.sale([(shop.milo, 2), (shop.sugar, 1)], created_at=past(2))
    assert till.push_one(sale)["status"] == "accepted"
    assert on_hand(shop, shop.milo) == Decimal("8")

    result = till.push_one(till.void(sale))
    assert result["status"] == "accepted", result
    assert result["refund_total"] == "82.00"
    assert on_hand(shop, shop.milo) == Decimal("10")
    assert on_hand(shop, shop.sugar) == Decimal("10")
    with tenant_context(shop.tenant_id):
        record = Sale.objects.get()
        assert (record.status, record.total) == ("completed", Decimal("82.00"))  # unchanged
        reversal = SaleReversal.objects.get()
        assert (reversal.kind, reversal.refund_total) == ("void", Decimal("82.00"))
        assert [(r.method, r.amount) for r in reversal.refunds.all()] == [
            ("cash", Decimal("82.00"))
        ]
        assert StockMovement.objects.filter(reason="return").count() == 2
        assert AuditEvent.objects.get(action="sale.voided").target_id == str(record.id)

    shown = shop.client.get(f"/api/v1/sales/{record.id}").json()
    assert shown["reversals"][0]["kind"] == "void"
    assert [line["returned_quantity"] for line in shown["lines"]] == ["2.000", "1.000"]


def test_a_late_void_without_approval_is_kept_and_flagged(shop):
    till = Till(shop.cashier, shop.register_id)
    sale = till.sale([(shop.milo, 1)], created_at=past(30))
    till.push_one(sale)
    result = till.push_one(till.void(sale))
    assert result["status"] == "accepted_with_conflict"
    assert [c["type"] for c in result["conflicts"]] == ["reversal_not_approved"]
    assert on_hand(shop, shop.milo) == Decimal("10")  # what really happened
    with tenant_context(shop.tenant_id):
        conflict = ConflictRecord.objects.get(type="reversal_not_approved")
        assert conflict.severity == "high"
        assert conflict.details["reason"] == "no_approval"
        assert str(conflict.sale_id) == sale["payload"]["sale"]["id"]


def test_a_return_with_an_approval_is_accepted_and_the_approval_is_used_once(shop):
    till = Till(shop.cashier, shop.register_id)
    sale = till.sale([(shop.milo, 2), (shop.sugar, 1)])
    sale_id = till.push_one(sale)["sale_id"]
    refs = approve(shop, action="sales.refund", sale_id=sale_id, amount="35.00")

    result = till.push_one(till.return_items(sale, [(0, 1)], approvals=refs))
    assert result["status"] == "accepted", result
    with tenant_context(shop.tenant_id):
        request = ApprovalRequest.objects.get(pk=refs[0]["request_id"])
        assert (request.status, request.target_id) == ("used", sale_id)
        assert SaleReversal.objects.get().approval_ids == [refs[0]["request_id"]]
    again = till.push_one(till.return_items(sale, [(1, 1)], approvals=refs))
    assert again["status"] == "accepted_with_conflict"
    with tenant_context(shop.tenant_id):
        assert ConflictRecord.objects.get().details["reason"] == "approval_used"


def test_an_approval_for_one_sale_does_not_cover_another(shop):
    till = Till(shop.cashier, shop.register_id)
    first, second = till.sale([(shop.milo, 1)]), till.sale([(shop.milo, 1)])
    till.push(first, second)
    refs = approve(
        shop, action="sales.refund", sale_id=first["payload"]["sale"]["id"], amount="35.00"
    )
    result = till.push_one(till.return_items(second, [(0, 1)], approvals=refs))
    assert result["status"] == "accepted_with_conflict"
    with tenant_context(shop.tenant_id):
        assert ConflictRecord.objects.get().details["reason"] == "approval_mismatch"


def test_a_supervisor_takes_a_return_without_asking(shop):
    till = Till(shop.supervisor, shop.register_id)
    sale = till.sale([(shop.milo, 1)])
    till.push_one(sale)
    assert till.push_one(till.return_items(sale, [(0, 1)]))["status"] == "accepted"


def test_a_return_of_a_discounted_line_refunds_what_it_cost_restocked_or_written_off(shop):
    till = Till(shop.supervisor, shop.register_id)
    sale = till.sale(
        [(shop.milo, 3, {"discount": {"type": "percent", "value": "10"}}), (shop.sugar, 2)]
    )
    till.push_one(sale)  # Milo 105.00 - 10.50 = 94.50; Sugar 24.00
    first = till.push_one(till.return_items(sale, [(0, 1, True), (1, 1, False)]))
    assert first["status"] == "accepted", first
    assert first["refund_total"] == "43.50"  # 94.50 / 3 = 31.50, + 12.00
    second = till.push_one(till.return_items(sale, [(0, 1)], refunds=[("cash", "31.50")]))
    assert second["refund_total"] == "31.50"

    assert on_hand(shop, shop.milo) == Decimal("9")  # 10 - 3 + 2
    assert on_hand(shop, shop.sugar) == Decimal("8")  # written off: back, then out
    with tenant_context(shop.tenant_id):
        reasons = list(
            StockMovement.objects.filter(variant_id=shop.sugar["variant_id"])
            .order_by("seq")
            .values_list("reason", "qty_delta")
        )
        assert reasons[-2:] == [("return", Decimal("1")), ("write_off", Decimal("-1"))]
    shown = shop.client.get(f"/api/v1/sales/{sale['payload']['sale']['id']}").json()
    assert [line["returned_quantity"] for line in shown["lines"]] == ["2.000", "1.000"]


def test_the_same_items_returned_on_two_offline_tills_are_both_kept_and_flagged(shop):
    till = Till(shop.supervisor, shop.register_id)
    sale = till.sale([(shop.milo, 1)])
    till.push_one(sale)
    first = till.push_one(till.return_items(sale, [(0, 1)]))
    second = till.push_one(till.return_items(sale, [(0, 1)]))
    assert first["status"] == "accepted"
    assert second["status"] == "accepted_with_conflict"
    assert flags(shop) == ["over_refund", "over_return"]
    assert on_hand(shop, shop.milo) == Decimal("11")  # as it really moved; a manager counts it
    with tenant_context(shop.tenant_id):
        assert SaleReversal.objects.count() == 2


def test_refunding_by_momo_a_sale_paid_in_cash_is_flagged(shop):
    till = Till(shop.supervisor, shop.register_id)
    sale = till.sale([(shop.milo, 1)])
    till.push_one(sale)
    result = till.push_one(till.return_items(sale, [(0, 1)], refunds=[("momo", "35.00", "MP1")]))
    assert result["status"] == "accepted_with_conflict"
    with tenant_context(shop.tenant_id):
        conflict = ConflictRecord.objects.get(type="over_refund")
        assert conflict.details["over"] == ["momo"]
        refund = SaleReversal.objects.get().refunds.get()
        assert (refund.verification, refund.reference) == ("recorded", "MP1")


def test_refunds_that_do_not_add_up_are_kept_and_flagged(shop):
    till = Till(shop.supervisor, shop.register_id)
    sale = till.sale([(shop.milo, 1)])
    till.push_one(sale)
    result = till.push_one(till.return_items(sale, [(0, 1)], refunds=[("cash", "30.00")]))
    assert result["status"] == "accepted_with_conflict"
    assert flags(shop) == ["refund_mismatch"]


def test_a_credit_return_takes_the_items_off_what_the_customer_owes(shop):
    till = Till(shop.supervisor, shop.register_id)
    created = till.customer("Akosua")
    customer_id = created["payload"]["customer"]["id"]
    sale = till.sale(
        [(shop.milo, 2)], tenders=[("cash", "20.00"), ("credit", "50.00")], customer_id=customer_id
    )
    till.push(created, sale)
    result = till.push_one(till.return_items(sale, [(0, 1)], refunds=[("credit", "35.00")]))
    assert result["status"] == "accepted", result
    assert result["customer_id"] == customer_id and result["customer_version"] > 0
    with tenant_context(shop.tenant_id):
        customer = Customer.objects.get(pk=customer_id)
        assert customer.balance == Decimal("15.00")
        ledger = list(customer.ledger.order_by("seq").values_list("kind", "amount"))
        assert ledger == [("credit_sale", Decimal("50.00")), ("refund", Decimal("-35.00"))]
        assert customer.balance == sum(e.amount for e in CustomerLedgerEntry.objects.all())


def test_a_cash_refund_comes_out_of_the_shifts_expected_cash(shop):
    till = Till(shop.supervisor, shop.register_id)
    opened = till.open_shift("100.00")
    shift_id = opened["payload"]["shift"]["id"]
    sale = till.sale([(shop.milo, 1)], tendered="50.00", shift_id=shift_id)
    refund = till.return_items(sale, [(0, 1)], shift_id=shift_id)
    close = till.close_shift(shift_id, counted="100.00", expected="100.00")
    results = till.push(opened, sale, refund, close)["results"]
    assert [r["status"] for r in results] == ["accepted"] * 4, results
    assert results[-1]["expected_cash"] == "100.00"  # 100 + 35 - 35
    with tenant_context(shop.tenant_id):
        assert Shift.objects.get().breakdown["cash_refunds"] == "35.00"


def test_the_daily_summary_shows_discounts_refunds_and_net_sales(shop):
    till = Till(shop.supervisor, shop.register_id)
    sale = till.sale([(shop.milo, 2, {"discount": {"type": "amount", "value": "5.00"}})])
    till.push_one(sale)  # 70.00 - 5.00 = 65.00
    till.push_one(till.return_items(sale, [(0, 1)]))  # 32.50 back in cash
    summary = shop.client.get("/api/v1/reports/daily-summary").json()
    assert summary["sales"]["total"] == "65.00"
    assert summary["discounts"] == "5.00"
    assert summary["refunds"]["total"] == "32.50"
    assert summary["refunds"]["by_method"]["cash"] == "32.50"
    assert summary["net_sales"] == "32.50"
    assert summary["cash_expected"] == "32.50"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("unknown_sale", "unknown_sale"),
        ("foreign_line", "invalid_return"),
        ("too_many", "invalid_return"),
        ("credit_without_customer", "invalid_refund"),
    ],
)
def test_malformed_reversals_are_refused_and_kept_on_the_device(shop, change, code):
    till = Till(shop.supervisor, shop.register_id)
    sale = till.sale([(shop.milo, 2)])
    till.push_one(sale)
    event = till.return_items(sale, [(0, 1)])
    data = event["payload"]["return"]
    if change == "unknown_sale":
        data["sale_id"] = "00000000-0000-7000-8000-000000000001"
    elif change == "foreign_line":
        data["lines"][0]["sale_line_id"] = "00000000-0000-7000-8000-000000000002"
    elif change == "too_many":
        data["lines"][0]["quantity"] = "3"
    else:
        data["refunds"][0]["method"] = "credit"
    result = till.push_one(event)
    assert (result["status"], result["error_code"]) == ("rejected", code)
    assert on_hand(shop, shop.milo) == Decimal("8")


def test_the_till_is_told_when_voids_and_refunds_need_approval(shop):
    rules = shop.cashier.get("/api/v1/auth/me").json()["approval_rules"]
    common = {"is_active": True, "allow_offline": True}
    assert rules == {
        "sales.refund": {**common, "threshold_amount": "0.00", "grace_minutes": None},
        "sales.void": {**common, "threshold_amount": "0.00", "grace_minutes": 5},
        # Step 5.2: the discount rule too (the limit itself is per role, in `limits`).
        "sales.discount": {**common, "threshold_amount": None, "grace_minutes": None},
    }


def test_existing_businesses_get_the_return_permission(shop):
    with tenant_context(shop.tenant_id):
        assert RolePermission.objects.filter(
            role__template_code="cashier",
            role__tenant_id=shop.tenant_id,
            permission__code="sales.return.create",
        ).exists()


def test_a_sale_can_be_found_by_its_receipt_number(shop):
    till = Till(shop.cashier, shop.register_id)
    sale = till.sale([(shop.milo, 1)])
    till.push_one(sale)
    receipt = sale["payload"]["sale"]["receipt_no"]
    found = shop.cashier.get(f"/api/v1/sales?receipt_no={receipt}").json()["results"]
    assert [s["receipt_no"] for s in found] == [receipt]
