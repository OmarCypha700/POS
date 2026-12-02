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

from .sync_helpers import Till, product

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(
        connection.vendor != "postgresql", reason="needs PostgreSQL (development uses SQLite)"
    ),
]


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
        t.join()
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
        while not stop.is_set():
            page = biz.client.get(f"/api/v1/sync/pull?cursor={cursor}").json()
            seen.update(p["id"] for p in page["changes"]["products"])
            cursor = page["cursor"]

    poller = threading.Thread(target=poll, args=(0,))
    poller.start()
    assert _in_threads(30, create) == []
    stop.set()
    poller.join()
    final = biz.client.get(f"/api/v1/sync/pull?cursor={cursor}").json()
    seen.update(p["id"] for p in final["changes"]["products"])
    all_products = biz.client.get("/api/v1/products?page_size=200").json()["results"]
    assert {p["id"] for p in all_products} <= seen
