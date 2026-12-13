"""Step 2.2: pushing sales. The Phase 2 exit criteria 2-4 live here (doc 11 §7)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from apps.inventory.models import StockLevel
from apps.organisations.models import Tenant
from apps.platform_core.context import platform_scope, tenant_context
from apps.sales.models import Sale

from .sync_helpers import Till, future, past, product

pytestmark = pytest.mark.django_db


@pytest.fixture
def biz(make_business):
    return make_business()


@pytest.fixture
def till(biz):
    return Till(biz.client, biz.register_id)


@pytest.fixture
def milo(biz):
    return product(biz.client, "Milo 400g", "35.00", stock=10, branch=biz.branch_id)


def on_hand(biz, prod):
    with tenant_context(biz.tenant_id):
        return StockLevel.objects.get(
            variant_id=prod["variant_id"], branch_id=biz.branch_id
        ).on_hand


def sale_count(biz):
    with tenant_context(biz.tenant_id):
        return Sale.objects.count()


def test_sale_is_recorded_with_stock_and_audit(biz, till, milo):
    result = till.push_one(till.sale([(milo, 2)], tendered="100.00"))
    assert result["status"] == "accepted", result
    assert result["server_total"] == "70.00"
    assert on_hand(biz, milo) == 8

    sale = biz.client.get(f"/api/v1/sales/{result['sale_id']}").json()
    assert sale["total"] == "70.0000"
    assert sale["change_total"] == "30.0000"
    assert sale["lines"][0]["quantity"] == "2.000"
    assert sale["tenders"][0]["amount"] == "100.0000"
    movements = biz.client.get(f"/api/v1/stock-movements?variant={milo['variant_id']}").json()
    assert movements["results"][0]["reason"] == "sale"
    actions = [e["action"] for e in biz.client.get("/api/v1/audit-events").json()["results"]]
    assert "sale.recorded" in actions


def test_replaying_a_batch_five_times_records_the_sale_once(biz, till, milo):
    event = till.sale([(milo, 1)])
    first = till.push_one(event)
    for _ in range(5):
        again = till.push_one(event)
        assert again["status"] == "duplicate"
        assert again["original_status"] == "accepted"
        assert again["sale_id"] == first["sale_id"]
    assert sale_count(biz) == 1
    assert on_hand(biz, milo) == 9


def test_lost_response_then_retry_in_a_new_batch_is_a_duplicate(biz, till, milo):
    event = till.sale([(milo, 1)])
    till.push(event)  # pretend the response never arrived
    retry = till.push(till.sale([(milo, 1)]), event)["results"]
    assert [r["status"] for r in retry] == ["accepted", "duplicate"]
    assert sale_count(biz) == 2  # the new sale and the original, once each


def test_one_bad_event_does_not_undo_the_others(biz, till, milo):
    good1 = till.sale([(milo, 1)])
    bad = till.sale([(milo, 1, {"variant_id": str(uuid.uuid4())})])
    good2 = till.sale([(milo, 1)])
    results = till.push(good1, bad, good2)["results"]
    assert [r["status"] for r in results] == ["accepted", "rejected", "accepted"]
    assert results[1]["error_code"] == "unknown_variant"
    assert sale_count(biz) == 2
    assert on_hand(biz, milo) == 8

    # A rejected event is remembered: retrying it gives the same answer, no new attempt.
    retry = till.push_one(bad)
    assert retry["status"] == "duplicate" and retry["original_status"] == "rejected"
    assert retry["error_code"] == "unknown_variant"


def test_malformed_events_are_rejected_with_a_reason(biz, till, milo):
    event = till.sale([(milo, 1)])
    event["payload"]["sale"]["lines"][0]["quantity"] = 1  # a number, not a decimal string
    result = till.push_one(event)
    assert result["status"] == "rejected"
    assert result["error_code"] == "invalid_event"
    assert "quantity" in result["error_detail"]

    no_tz = till.sale([(milo, 1)])
    no_tz["device_created_at"] = "2026-12-01T10:00:00"
    assert till.push_one(no_tz)["error_code"] == "invalid_event"

    unknown = {**till.sale([(milo, 1)]), "type": "sale.teleported"}
    assert till.push_one(unknown)["error_code"] == "unknown_event_type"
    assert sale_count(biz) == 0


def test_two_tills_selling_the_last_unit_offline_both_succeed_with_a_conflict(biz, till):
    last = product(biz.client, "Last tin", "10.00", stock=1, branch=biz.branch_id)
    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    other_till = Till(cashier, biz.register_id)

    first = till.push_one(till.sale([(last, 1)]))
    second = other_till.push_one(other_till.sale([(last, 1)]))
    assert first["status"] == "accepted"
    assert second["status"] == "accepted_with_conflict"
    assert [c["type"] for c in second["conflicts"]] == ["negative_stock"]
    assert on_hand(biz, last) == -1
    assert sale_count(biz) == 2

    open_items = biz.client.get("/api/v1/conflicts?status=open").json()["results"]
    assert [c["type"] for c in open_items] == ["negative_stock"]
    assert open_items[0]["details"]["on_hand"] == "-1.000"


def test_conflicts_are_closed_by_people_allowed_to(biz, till):
    last = product(biz.client, "Last tin", "10.00")  # no stock recorded
    conflict_id = till.push_one(till.sale([(last, 1)]))["conflicts"][0]["id"]

    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    resp = cashier.post(
        f"/api/v1/conflicts/{conflict_id}/close", {"status": "resolved"}, format="json"
    )
    assert resp.status_code == 403

    manager = biz.add_staff("branch_manager", "branch", [biz.branch_id])
    resp = manager.post(
        f"/api/v1/conflicts/{conflict_id}/close",
        {"status": "resolved", "note": "Counted: 3 tins were on the back shelf"},
        format="json",
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "resolved"
    again = manager.post(
        f"/api/v1/conflicts/{conflict_id}/close", {"status": "dismissed"}, format="json"
    )
    assert again.status_code == 409 and again.json()["code"] == "conflict_already_closed"


def test_price_rules(biz, till, milo):
    # Sold offline before the price change, at the old price: fine.
    before = till.sale([(milo, 1)])
    biz.client.post(f"/api/v1/products/{milo['id']}/price", {"amount": "40.00"}, format="json")
    assert till.push_one(before)["status"] == "accepted"

    # Sold well after the change (beyond clock allowance), still at the old price: flagged.
    stale = till.push_one(till.sale([(milo, 1)], created_at=future(10)))
    assert stale["status"] == "accepted_with_conflict"
    mismatch = next(c for c in stale["conflicts"] if c["type"] == "price_mismatch")
    details = biz.client.get(f"/api/v1/conflicts/{mismatch['id']}").json()["details"]
    assert details["sold_at_price"] == "35.00" and details["expected_price"] == "40.00"


def test_small_clock_drift_does_not_raise_price_alarms(biz, till, milo):
    """A till clock a few minutes behind sells a product created moments ago."""
    result = till.push_one(till.sale([(milo, 1)], created_at=past(3)))
    assert result["status"] == "accepted", result


def test_server_recomputes_totals_and_flags_disagreement(biz, till, milo):
    event = till.sale([(milo, 2)], totals={"subtotal": "60.00", "total": "60.00"}, tendered="70.00")
    result = till.push_one(event)
    assert result["server_total"] == "70.00"
    assert [c["type"] for c in result["conflicts"]] == ["totals_mismatch"]


def test_short_payment_is_flagged(biz, till, milo):
    result = till.push_one(till.sale([(milo, 1)], tendered="20.00"))
    assert [c["type"] for c in result["conflicts"]] == ["payment_short"]
    assert result["conflicts"][0]["severity"] == "high"


def test_sale_after_permission_removed_is_kept_and_flagged(biz, milo):
    copy = biz.client.post(
        f"/api/v1/roles/{biz.role_id('cashier')}/copy", {"name": "Till cashier"}, format="json"
    )
    role_id = copy.json()["id"]
    cashier = biz.add_staff_with_role(role_id, "register", [biz.register_id])
    till = Till(cashier, biz.register_id)
    event = till.sale([(milo, 1)], created_at=past(60))  # sold while still allowed
    perms = biz.client.get(f"/api/v1/roles/{role_id}").json()["permissions"]
    biz.client.patch(
        f"/api/v1/roles/{role_id}",
        {"permissions": [p for p in perms if p != "sales.sale.create"]},
        format="json",
    )
    result = till.push_one(event)
    assert result["status"] == "accepted_with_conflict"
    assert "permission_changed" in [c["type"] for c in result["conflicts"]]


def test_future_dated_sale_is_flagged_for_clock_skew(biz, till, milo):
    result = till.push_one(
        till.sale([(milo, 1)], created_at=datetime.now(UTC) + timedelta(hours=3))
    )
    assert "clock_skew" in [c["type"] for c in result["conflicts"]]


def test_sequence_gaps_are_tracked_and_reuse_is_refused(biz, till, milo):
    till.push(till.sale([(milo, 1)], seq=1), till.sale([(milo, 1)], seq=4))
    assert biz.client.get("/api/v1/sync/status").json()["missing_seqs"] == [2, 3]
    till.push(till.sale([(milo, 1)], seq=2))
    status = biz.client.get("/api/v1/sync/status").json()
    assert status["missing_seqs"] == [3] and status["highest_seq"] == 4
    reused = till.push_one(till.sale([(milo, 1)], seq=1))
    assert reused["status"] == "rejected" and reused["error_code"] == "device_seq_reused"


def test_past_the_missing_list_only_a_number_really_used_is_refused(biz, till, milo):
    """A till further behind than the list holds (9.7): a late sale is checked against what
    the server really received, not taken for a repeat because it isn't listed."""
    newest = till.sale([(milo, 1)], seq=1500)
    till.push(newest)
    status = biz.client.get("/api/v1/sync/status").json()
    assert status["gap_overflow"] is True and 1200 not in status["missing_seqs"]

    late = till.sale([(milo, 1)], seq=1200)  # never seen, though not listed
    assert till.push_one(late)["status"] == "accepted"
    assert till.push_one(late)["status"] == "duplicate"
    for used in (1200, 1500):  # another event under a number that was used
        reused = till.push_one(till.sale([(milo, 1)], seq=used))
        assert reused["error_code"] == "device_seq_reused", used
    assert till.push_one(till.sale([(milo, 1)], seq=1199))["status"] == "accepted"


def test_same_sale_id_under_a_new_key_is_refused(biz, till, milo):
    sale_id = str(uuid.uuid4())
    till.push_one(till.sale([(milo, 1)], sale_id=sale_id))
    result = till.push_one(till.sale([(milo, 1)], sale_id=sale_id))
    assert result["error_code"] == "sale_id_conflict"
    assert sale_count(biz) == 1


def test_frozen_business_refuses_the_whole_batch(biz, till, milo):
    with platform_scope():
        Tenant.objects.filter(pk=biz.tenant_id).update(status=Tenant.Status.WRITE_FROZEN)
    resp = till.client.post(
        "/api/v1/sync/push",
        {
            "batch_id": str(uuid.uuid4()),
            "client_schema_version": 1,
            "events": [till.sale([(milo, 1)])],
        },
        format="json",
    )
    assert resp.status_code == 423
    assert resp.json()["code"] == "tenant_write_frozen"
    assert sale_count(biz) == 0


def test_too_old_app_is_asked_to_upgrade(biz, till, milo):
    body = till.push(till.sale([(milo, 1)]), schema_version=0, expect=426)
    assert body["code"] == "client_upgrade_required"
    assert body["min_client_schema"] == 1
    assert sale_count(biz) == 0


def test_cannot_sell_on_another_businesses_register_or_products(make_business):
    a, b = make_business(), make_business()
    a_product = product(a.client, "A only", "5.00")
    b_till = Till(b.client, b.register_id)
    b_product = product(b.client, "B soap", "5.00")

    foreign_register = b_till.push_one(b_till.sale([(b_product, 1)], register_id=a.register_id))
    assert foreign_register["error_code"] == "unknown_register"
    foreign_product = b_till.push_one(b_till.sale([(a_product, 1)]))
    assert foreign_product["error_code"] == "unknown_variant"


def test_sales_history_respects_register_scope(biz, milo):
    second_register = biz.client.post(
        "/api/v1/registers",
        {"branch": biz.branch_id, "code": "R2", "name": "Till 2"},
        format="json",
    ).json()["id"]
    owner_till = Till(biz.client, biz.register_id)
    owner_till.push_one(owner_till.sale([(milo, 1)]))
    owner_till.push_one(owner_till.sale([(milo, 1)], register_id=second_register))

    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    registers = {s["register"] for s in cashier.get("/api/v1/sales").json()["results"]}
    assert registers == {biz.register_id}
    manager = biz.add_staff("branch_manager", "branch", [biz.branch_id])
    assert len(manager.get("/api/v1/sales").json()["results"]) == 2
