"""Concurrency checks that only mean something on PostgreSQL (doc 11 §8).

SQLite serialises all writes, so these races cannot happen there and the tests would prove
nothing. They are written now, marked `postgres`, and skipped until PostgreSQL is introduced
(ADR-036 note). Run with `pytest -m postgres` against a PostgreSQL DATABASE_URL.
"""

import threading
import uuid
from decimal import Decimal

import pytest
from django.db import connection, connections

from apps.inventory import services as inventory
from apps.inventory.models import StockLevel, StockMovement
from apps.platform_core.context import tenant_context
from apps.purchasing.models import GoodsReceipt, Supplier
from apps.sync.models import ConflictRecord

from .sync_helpers import Till, product

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(
        connection.vendor != "postgresql", reason="needs PostgreSQL (development uses SQLite)"
    ),
]


# A race that deadlocks must fail the test, not hang the run (a 2-hour stall in step 4.7).
JOIN_TIMEOUT = 60


def _in_threads(count, target):
    errors = []

    def run(i):
        try:
            target(i)
        except Exception as exc:  # noqa: BLE001 - collected and asserted below
            errors.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=run, args=(i,)) for i in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=JOIN_TIMEOUT)
    assert not any(t.is_alive() for t in threads), "a worker is stuck (lock wait or deadlock)"
    return errors


def test_concurrent_stock_movements_never_lose_an_update(make_business):
    """select_for_update on StockLevel: 20 parallel sales of one unit each leave exactly
    20 fewer, and the ledger's running balances are consistent."""
    biz = make_business()
    soap = product(biz.client, "Soap", "5.00", stock=100, branch=biz.branch_id)
    with tenant_context(biz.tenant_id):
        from apps.catalogue.models import Variant
        from apps.organisations.models import Branch

        variant = Variant.objects.get(pk=soap["variant_id"])
        branch = Branch.objects.get(pk=biz.branch_id)

    def sell(_):
        with tenant_context(biz.tenant_id):
            inventory.record_movement(
                variant=variant, branch=branch, qty_delta=Decimal("-1"), reason="sale"
            )

    assert _in_threads(20, sell) == []
    with tenant_context(biz.tenant_id):
        assert StockLevel.objects.get(variant=variant, branch=branch).on_hand == Decimal("80")
        balances = list(
            StockMovement.objects.filter(variant=variant)
            .order_by("seq")
            .values_list("balance_after", flat=True)
        )
        assert balances[-1] == Decimal("80")
        assert len(set(balances)) == len(balances)  # every movement saw a distinct balance


def test_same_event_pushed_concurrently_is_recorded_once(make_business):
    """Two requests carrying the same idempotency key at the same moment: one wins, the other
    gets "duplicate" (unique constraint + IntegrityError path in sync.services)."""
    biz = make_business()
    soap = product(biz.client, "Soap", "5.00", stock=10, branch=biz.branch_id)
    till = Till(biz.client, biz.register_id)
    event = till.sale([(soap, 1)])
    statuses = []

    def push(_):
        statuses.append(till.push_one(event)["status"])

    assert _in_threads(2, push) == []
    assert sorted(statuses) == ["accepted", "duplicate"]


def test_pull_never_skips_a_change_committed_during_another_pull(make_business):
    """The safe-watermark rule (ADR-049): with writers committing out of order, repeated
    pulls must still see every change. On PostgreSQL this needs the watermark, not just
    "read the head first"; this test is the acceptance check for that work."""
    biz = make_business()
    cursor = biz.client.get("/api/v1/sync/pull").json()["cursor"]

    def create(i):
        product(biz.client, f"Item {i}-{uuid.uuid4().hex[:4]}", "1.00")

    seen = set()
    stop = threading.Event()

    def poll(_):
        nonlocal cursor
        try:
            while not stop.is_set():
                page = biz.client.get(f"/api/v1/sync/pull?cursor={cursor}").json()
                seen.update(p["id"] for p in page["changes"]["products"])
                cursor = page["cursor"]
        finally:
            connections.close_all()  # a thread's connection otherwise outlives the test DB

    poller = threading.Thread(target=poll, args=(0,))
    poller.start()
    assert _in_threads(30, create) == []
    stop.set()
    poller.join(timeout=JOIN_TIMEOUT)
    assert not poller.is_alive()
    final = biz.client.get(f"/api/v1/sync/pull?cursor={cursor}").json()
    seen.update(p["id"] for p in final["changes"]["products"])
    all_products = biz.client.get("/api/v1/products?page_size=200").json()["results"]
    assert {p["id"] for p in all_products} <= seen


# ---------------------------------------------------------------- step 4.10: Phase 4 races


def test_two_tills_returning_the_same_sale_at_once_flag_the_second(make_business):
    """The sale row is locked while a return is recorded, so two tills returning everything
    at the same moment cannot both see "nothing returned yet": both are kept (they happened)
    and exactly one is flagged as an over-return for a manager."""
    biz = make_business()
    milo = product(biz.client, "Milo", "35.00", stock=10, branch=biz.branch_id)
    till = Till(biz.client, biz.register_id)
    sale = till.sale([(milo, 2)])
    assert till.push_one(sale)["status"] == "accepted"
    returns = [till.return_items(sale, [(0, "2")]) for _ in range(2)]
    statuses = []

    def push(i):
        statuses.append(till.push_one(returns[i])["status"])

    assert _in_threads(2, push) == []
    assert all(s.startswith("accepted") for s in statuses), statuses
    with tenant_context(biz.tenant_id):
        kinds = list(ConflictRecord.objects.values_list("type", flat=True))
        assert kinds.count("over_return") == 1, kinds
        level = StockLevel.objects.get(variant_id=milo["variant_id"])
        moved = sum(
            StockMovement.objects.filter(variant_id=milo["variant_id"]).values_list(
                "qty_delta", flat=True
            )
        )
        assert level.on_hand == moved  # shown as it really moved, never silently corrected


def test_parallel_supplier_payments_never_pay_more_than_is_owed(make_business):
    """The supplier row is locked: two payments of 70 against 100 owed, at once, leave one
    refused as an overpayment and 30 owed."""
    biz = make_business()
    rice = product(biz.client, "Rice", "20.00")
    supplier = biz.client.post("/api/v1/suppliers", {"name": "Tema Wholesale"}, format="json")
    supplier_id = supplier.json()["id"]
    got = biz.client.post(
        "/api/v1/goods-receipts",
        {
            "supplier": supplier_id,
            "branch": biz.branch_id,
            "lines": [{"variant": rice["variant_id"], "quantity": "10", "unit_cost": "10.00"}],
        },
        format="json",
    )
    assert got.status_code == 201, got.json()
    answers = []

    def pay(_):
        resp = biz.client.post(
            f"/api/v1/suppliers/{supplier_id}/payments",
            {"amount": "70.00", "method": "cash"},
            format="json",
        )
        answers.append(resp.json().get("code") or resp.status_code)

    assert _in_threads(2, pay) == []
    assert sorted(map(str, answers)) == ["201", "overpayment"]
    with tenant_context(biz.tenant_id):
        assert Supplier.objects.get(pk=supplier_id).balance == Decimal("30")


def test_parallel_deliveries_never_receive_more_than_was_ordered(make_business):
    """The order and its lines are locked: two deliveries of 6 against an order for 10 leave
    one refused (receive the extra without the order), and receipt numbers stay unique."""
    biz = make_business()
    rice = product(biz.client, "Rice", "20.00")
    supplier_id = biz.client.post(
        "/api/v1/suppliers", {"name": "Accra Wholesale"}, format="json"
    ).json()["id"]
    order = biz.client.post(
        "/api/v1/purchase-orders",
        {
            "supplier": supplier_id,
            "branch": biz.branch_id,
            "lines": [{"variant": rice["variant_id"], "quantity": "10", "unit_cost": "10.00"}],
        },
        format="json",
    ).json()
    placed = biz.client.post(f"/api/v1/purchase-orders/{order['id']}/place", format="json")
    assert placed.status_code == 200, placed.json()
    answers = []

    def deliver(_):
        resp = biz.client.post(
            "/api/v1/goods-receipts",
            {
                "purchase_order": order["id"],
                "lines": [{"variant": rice["variant_id"], "quantity": "6"}],
            },
            format="json",
        )
        answers.append(resp.json().get("code") or resp.status_code)

    assert _in_threads(2, deliver) == []
    assert sorted(map(str, answers)) == ["201", "over_receipt"]

    def receive_unordered(_):
        resp = biz.client.post(
            "/api/v1/goods-receipts",
            {
                "supplier": supplier_id,
                "branch": biz.branch_id,
                "lines": [{"variant": rice["variant_id"], "quantity": "1", "unit_cost": "10"}],
            },
            format="json",
        )
        assert resp.status_code == 201, resp.json()

    assert _in_threads(8, receive_unordered) == []
    with tenant_context(biz.tenant_id):
        numbers = list(GoodsReceipt.objects.values_list("number", flat=True))
        assert len(numbers) == 9 and len(set(numbers)) == 9
        assert StockLevel.objects.get(variant_id=rice["variant_id"]).on_hand == Decimal("14")


def test_two_tills_selling_the_same_items_in_opposite_order_never_deadlock(make_business):
    """Found by spike S7 (step 4B): till A sells X then Y while till B sells Y then X. If each
    locked stock in line order, PostgreSQL would cancel one with a deadlock. Stock is locked
    in one fixed order, so every sale goes through."""
    biz = make_business()
    x = product(biz.client, "Item X", "5.00", stock=500, branch=biz.branch_id)
    y = product(biz.client, "Item Y", "5.00", stock=500, branch=biz.branch_id)
    statuses = []
    cashiers = [
        biz.add_staff("cashier", "branch", [biz.branch_id], name=f"Cashier {i}") for i in range(4)
    ]

    def sell(i):
        till = Till(cashiers[i], biz.register_id)  # each its own device
        items = [(x, 1), (y, 1)] if i % 2 == 0 else [(y, 1), (x, 1)]
        for _ in range(15):
            statuses.append(till.push_one(till.sale(items))["status"])

    assert _in_threads(4, sell) == []
    assert statuses == ["accepted"] * 60
    with tenant_context(biz.tenant_id):
        levels = StockLevel.objects.filter(branch_id=biz.branch_id)
        assert sorted(level.on_hand for level in levels) == [Decimal("440"), Decimal("440")]
