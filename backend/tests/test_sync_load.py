"""Spike S4 (doc 11 §6, step 2.7): 10,000 queued sales pushed and replayed, on SQLite.

Slow: excluded from the normal run. Run with `pytest -m slow -s` to see the timings.
"""

import time
from decimal import Decimal

import pytest

from apps.inventory.models import StockLevel
from apps.platform_core.context import tenant_context
from apps.sales.models import Sale

from .sync_helpers import Till, product

pytestmark = [pytest.mark.django_db, pytest.mark.slow]

EVENTS = 10_000
BATCH = 200


def test_ten_thousand_queued_sales_sync_once_and_replay_safely(make_business):
    biz = make_business()
    soap = product(biz.client, "Soap", "5.00", stock=EVENTS * 2, branch=biz.branch_id)
    till = Till(biz.client, biz.register_id)
    events = [till.sale([(soap, 1)]) for _ in range(EVENTS)]
    batches = [events[i : i + BATCH] for i in range(0, EVENTS, BATCH)]

    started = time.perf_counter()
    batch_times = []
    for batch in batches:
        t0 = time.perf_counter()
        results = till.push(*batch)["results"]
        batch_times.append(time.perf_counter() - t0)
        assert {r["status"] for r in results} == {"accepted"}
    first_pass = time.perf_counter() - started

    started = time.perf_counter()
    for batch in batches:
        results = till.push(*batch)["results"]
        assert {r["status"] for r in results} == {"duplicate"}
    replay = time.perf_counter() - started

    with tenant_context(biz.tenant_id):
        assert Sale.objects.count() == EVENTS
        level = StockLevel.objects.get(variant_id=soap["variant_id"], branch_id=biz.branch_id)
        assert level.on_hand == Decimal(EVENTS * 2 - EVENTS)

    status = biz.client.get("/api/v1/sync/status").json()
    assert status["highest_seq"] == EVENTS and status["missing_seqs"] == []

    print(
        f"\nS4: {EVENTS} sales in {len(batches)} batches of {BATCH}: "
        f"{first_pass:.1f}s total, {EVENTS / first_pass:.0f} sales/s, "
        f"batch median {sorted(batch_times)[len(batch_times) // 2]:.2f}s, "
        f"slowest {max(batch_times):.2f}s; replay of all {replay:.1f}s"
    )
    # Generous bounds: catch a pathological slowdown, not machine-to-machine variance.
    assert max(batch_times) < 60
    assert replay < first_pass * 2


def test_a_bad_event_inside_a_full_batch_does_not_affect_the_other_199(make_business):
    biz = make_business()
    soap = product(biz.client, "Soap", "5.00", stock=1000, branch=biz.branch_id)
    till = Till(biz.client, biz.register_id)
    batch = [till.sale([(soap, 1)]) for _ in range(BATCH)]
    batch[100]["payload"]["sale"]["lines"][0]["quantity"] = "not-a-number"
    results = till.push(*batch)["results"]
    statuses = [r["status"] for r in results]
    assert statuses.count("accepted") == BATCH - 1
    assert statuses[100] == "rejected"
