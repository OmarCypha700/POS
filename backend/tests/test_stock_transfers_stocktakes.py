"""Step 4.6: adjustment reasons, transfers between branches and stocktakes.

Exit criterion: every stock level stays equal to the sum of its movements; large stocktake
differences need a branch manager's approval (D12)."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.db.models import Sum
from django.utils import timezone

from apps.approvals.models import ApprovalRequest
from apps.audit.models import AuditEvent
from apps.inventory import services
from apps.inventory.models import Batch, BatchLevel, StockLevel, StockMovement
from apps.organisations.models import Organisation
from apps.platform_core.context import tenant_context
from tests.sync_helpers import Till

pytestmark = pytest.mark.django_db


class Shop:
    pass


def _product(client, name, sku, cost="10.00"):
    resp = client.post(
        "/api/v1/products",
        {"name": name, "price": "20.00", "sku": sku, "cost_price": cost},
        format="json",
    )
    assert resp.status_code == 201, resp.json()
    return resp.json()["variant_id"]


def _count(client, variant, branch, quantity):
    resp = client.post(
        "/api/v1/stock-adjustments",
        {"variant": variant, "branch": branch, "counted_quantity": str(quantity)},
        format="json",
    )
    assert resp.status_code == 201, resp.json()


@pytest.fixture
def shop(make_business):
    biz = make_business()
    s = Shop()
    s.biz, s.owner = biz, biz.client
    s.main = biz.branch_id
    s.second = biz.client.post(
        "/api/v1/branches", {"code": "KSI", "name": "Kumasi"}, format="json"
    ).json()["id"]
    s.soap = _product(biz.client, "Soap", "SOAP", "10.00")
    s.rice = _product(biz.client, "Rice", "RICE", "50.00")
    _count(biz.client, s.soap, s.main, 20)
    _count(biz.client, s.rice, s.main, 10)
    return s


def on_hand(shop, variant, branch):
    with tenant_context(shop.biz.tenant_id):
        level = StockLevel.objects.filter(variant_id=variant, branch_id=branch).first()
        return level.on_hand if level else Decimal("0")


def assert_levels_match_ledger(shop):
    """Exit criterion 8: stock level = sum of movements, always."""
    with tenant_context(shop.biz.tenant_id):
        for level in StockLevel.objects.all():
            total = StockMovement.objects.filter(
                variant_id=level.variant_id, branch_id=level.branch_id
            ).aggregate(t=Sum("qty_delta"))["t"]
            assert level.on_hand == (total or 0), level


def send(client, shop, lines, **extra):
    return client.post(
        "/api/v1/stock-transfers",
        {
            "from_branch": shop.main,
            "to_branch": shop.second,
            "lines": [
                x if isinstance(x, dict) else {"variant": x[0], "quantity": str(x[1])}
                for x in lines
            ],
            **extra,
        },
        format="json",
    )


# ---------------------------------------------------------------- reasons


def adjust(client, shop, change, reason, **extra):
    return client.post(
        "/api/v1/stock-adjustments",
        {
            "variant": shop.soap,
            "branch": shop.main,
            "quantity_change": str(change),
            "reason": reason,
            **extra,
        },
        format="json",
    )


@pytest.mark.parametrize("reason", ["damaged", "expired", "theft"])
def test_loss_reasons_only_remove_stock(shop, reason):
    assert adjust(shop.owner, shop, 2, reason).json()["code"] == "reason_direction"
    resp = adjust(shop.owner, shop, -2, reason, note="Water leak")
    assert resp.status_code == 201, resp.json()
    assert resp.json()["movement"]["reason"] == reason
    assert on_hand(shop, shop.soap, shop.main) == 18


def test_found_only_adds_stock_and_correction_goes_either_way(shop):
    assert adjust(shop.owner, shop, -1, "found").json()["code"] == "reason_direction"
    assert adjust(shop.owner, shop, 1, "found").status_code == 201
    assert adjust(shop.owner, shop, -3, "correction").status_code == 201
    assert adjust(shop.owner, shop, 1, "correction").status_code == 201
    assert on_hand(shop, shop.soap, shop.main) == 19
    assert adjust(shop.owner, shop, 1, "sale").status_code == 400
    assert_levels_match_ledger(shop)


# ---------------------------------------------------------------- transfers


def test_a_transfer_leaves_when_sent_and_arrives_when_received(shop):
    resp = send(shop.owner, shop, [(shop.soap, 5), (shop.rice, 2)], note="Weekly top-up")
    assert resp.status_code == 201, resp.json()
    transfer = resp.json()
    assert transfer["number"] == "TR-000001" and transfer["status"] == "sent"
    assert on_hand(shop, shop.soap, shop.main) == 15
    assert on_hand(shop, shop.soap, shop.second) == 0  # in transit
    in_transit = shop.owner.get("/api/v1/stock-transfers?status=sent").json()["results"]
    assert [t["id"] for t in in_transit] == [transfer["id"]]

    resp = shop.owner.post(f"/api/v1/stock-transfers/{transfer['id']}/receive", {}, format="json")
    assert resp.status_code == 200, resp.json()
    assert resp.json()["status"] == "received"
    assert on_hand(shop, shop.soap, shop.second) == 5
    assert on_hand(shop, shop.rice, shop.second) == 2
    assert send(shop.owner, shop, [(shop.soap, 1)]).json()["number"] == "TR-000002"
    assert_levels_match_ledger(shop)


def test_a_shortfall_on_receipt_is_recorded_and_needs_a_note(shop):
    transfer = send(shop.owner, shop, [(shop.soap, 5)]).json()
    line = transfer["lines"][0]["id"]
    url = f"/api/v1/stock-transfers/{transfer['id']}/receive"
    body = {"lines": [{"line": line, "quantity_received": "4"}]}
    assert shop.owner.post(url, body, format="json").json()["code"] == "note_required"
    resp = shop.owner.post(url, {**body, "note": "One box crushed"}, format="json")
    assert resp.status_code == 200, resp.json()
    assert resp.json()["lines"][0]["shortfall"] == "1.000"
    assert on_hand(shop, shop.soap, shop.second) == 4
    assert on_hand(shop, shop.soap, shop.main) == 15  # the missing one is not returned
    with tenant_context(shop.biz.tenant_id):
        event = AuditEvent.objects.get(action="stock_transfer.received")
        assert event.after["short"][0]["received"] == "4.000"
    assert_levels_match_ledger(shop)


def test_receiving_more_than_was_sent_is_refused(shop):
    transfer = send(shop.owner, shop, [(shop.soap, 5)]).json()
    resp = shop.owner.post(
        f"/api/v1/stock-transfers/{transfer['id']}/receive",
        {"lines": [{"line": transfer["lines"][0]["id"], "quantity_received": "6"}]},
        format="json",
    )
    assert resp.json()["code"] == "over_receipt"
    assert on_hand(shop, shop.soap, shop.second) == 0


def test_cannot_send_more_than_in_stock_or_to_the_same_branch(shop):
    assert send(shop.owner, shop, [(shop.soap, 21)]).json()["code"] == "not_enough_stock"
    resp = shop.owner.post(
        "/api/v1/stock-transfers",
        {
            "from_branch": shop.main,
            "to_branch": shop.main,
            "lines": [{"variant": shop.soap, "quantity": "1"}],
        },
        format="json",
    )
    assert resp.json()["code"] == "same_branch"
    assert send(shop.owner, shop, [(shop.soap, 1), (shop.soap, 2)]).json()["code"] == (
        "duplicate_line"
    )
    assert on_hand(shop, shop.soap, shop.main) == 20


def test_cancelling_returns_the_stock_and_it_cannot_then_be_received(shop):
    transfer = send(shop.owner, shop, [(shop.soap, 5)]).json()
    url = f"/api/v1/stock-transfers/{transfer['id']}"
    assert shop.owner.post(f"{url}/cancel", {}, format="json").json()["code"] == "note_required"
    resp = shop.owner.post(f"{url}/cancel", {"reason": "Wrong branch"}, format="json")
    assert resp.json()["status"] == "cancelled"
    assert on_hand(shop, shop.soap, shop.main) == 20
    assert (
        shop.owner.post(f"{url}/receive", {}, format="json").json()["code"]
        == "transfer_not_in_transit"
    )
    assert_levels_match_ledger(shop)


def test_only_the_receiving_branch_receives(shop):
    """A stock clerk at the sending branch cannot receive; one at the other branch can."""
    here = shop.biz.add_staff("stock_clerk", "branch", [shop.main])
    there = shop.biz.add_staff("stock_clerk", "branch", [shop.second])
    assert send(here, shop, [(shop.soap, 1)]).status_code == 403  # clerks do not send
    transfer = send(shop.owner, shop, [(shop.soap, 2)]).json()
    url = f"/api/v1/stock-transfers/{transfer['id']}/receive"
    assert here.post(url, {}, format="json").status_code == 403
    assert there.post(url, {}, format="json").status_code == 200
    assert on_hand(shop, shop.soap, shop.second) == 2


# ---------------------------------------------------------------- stocktakes


def start(client, shop, **extra):
    resp = client.post("/api/v1/stocktakes", {"branch": shop.main, **extra}, format="json")
    assert resp.status_code == 201, resp.json()
    return resp.json()


def count(client, stocktake, variant, counted):
    return client.post(
        f"/api/v1/stocktakes/{stocktake['id']}/count",
        {"variant": variant, "counted": None if counted is None else str(counted)},
        format="json",
    )


def act(client, stocktake, verb, **body):
    return client.post(f"/api/v1/stocktakes/{stocktake['id']}/{verb}", body, format="json")


def test_a_small_value_still_needs_approval_when_many_items_differ(shop):
    """D12: both the value and the share must be within the limits."""
    clerk = shop.biz.add_staff("stock_clerk", "branch", [shop.main])
    take = start(clerk, shop)
    assert take["number"] == "ST-000001"
    assert take["totals"]["lines_total"] == 2
    assert take["totals"]["difference_value"] is None  # a clerk does not see cost
    assert count(clerk, take, shop.soap, 19).status_code == 200  # 1 x 10.00 = GHS 10
    # GHS 10 is small, but 1 of 1 counted items (100%) differ: over the 10% share.
    resp = act(clerk, take, "submit")
    assert resp.json()["status"] == "waiting_approval"


def test_within_both_thresholds_applies_without_approval(shop):
    clerk = shop.biz.add_staff("stock_clerk", "branch", [shop.main])
    # Twelve more products counted correctly: 1 of 13 differ = 7.7%, value GHS 10.
    variants = [_product(shop.owner, f"Item {i}", f"IT{i}") for i in range(11)]
    for v in variants:
        _count(shop.owner, v, shop.main, 3)
    take = start(clerk, shop)
    for v in variants:
        assert count(clerk, take, v, 3).status_code == 200
    count(clerk, take, shop.rice, 10)
    count(clerk, take, shop.soap, 19)
    resp = act(clerk, take, "submit")
    assert resp.status_code == 200, resp.json()
    assert resp.json()["status"] == "applied"
    assert on_hand(shop, shop.soap, shop.main) == 19
    with tenant_context(shop.biz.tenant_id):
        movement = StockMovement.objects.get(reason="stocktake")
        assert movement.qty_delta == -1 and movement.source_id is not None
        assert not ApprovalRequest.objects.filter(action="inventory.stocktake").exists()
    assert_levels_match_ledger(shop)


def test_a_large_difference_waits_for_a_branch_manager(shop):
    """D12: more than GHS 200 at cost needs approval; a branch manager approves and it is
    applied; the clerk cannot approve it."""
    clerk = shop.biz.add_staff("stock_clerk", "branch", [shop.main])
    manager = shop.biz.add_staff("branch_manager", "branch", [shop.main])
    take = start(clerk, shop)
    count(clerk, take, shop.rice, 4)  # 6 x 50.00 = GHS 300
    resp = act(clerk, take, "submit")
    assert resp.json()["status"] == "waiting_approval"
    assert resp.json()["approval_status"] == "pending"
    assert on_hand(shop, shop.rice, shop.main) == 10  # nothing applied yet
    assert count(clerk, take, shop.soap, 1).json()["code"] == "stocktake_wrong_status"
    assert act(clerk, take, "approve").status_code == 403
    with tenant_context(shop.biz.tenant_id):
        request = ApprovalRequest.objects.get(action="inventory.stocktake")
        assert request.amount == Decimal("300") and request.target_type == "stocktake"
        assert (request.expires_at - request.created_at).days >= 6  # waits days, not minutes

    resp = act(manager, take, "approve", reason="Checked the shelf")
    assert resp.status_code == 200, resp.json()
    assert resp.json()["status"] == "applied"
    assert on_hand(shop, shop.rice, shop.main) == 4
    with tenant_context(shop.biz.tenant_id):
        assert ApprovalRequest.objects.get(action="inventory.stocktake").status == "used"
    assert_levels_match_ledger(shop)


def test_approved_on_the_approvals_screen_then_applied_by_the_counter(shop):
    clerk = shop.biz.add_staff("stock_clerk", "branch", [shop.main])
    manager = shop.biz.add_staff("branch_manager", "branch", [shop.main])
    take = start(clerk, shop)
    count(clerk, take, shop.rice, 4)
    take = act(clerk, take, "submit").json()
    decided = manager.post(
        f"/api/v1/approvals/requests/{take['approval_request_id']}/decide",
        {"decision": "approved"},
        format="json",
    )
    assert decided.status_code == 200, decided.json()
    assert shop.owner.get(f"/api/v1/stocktakes/{take['id']}").json()["approval_status"] == (
        "approved"
    )
    assert act(clerk, take, "reopen").json()["code"] == "stocktake_approved"
    assert act(clerk, take, "apply").json()["status"] == "applied"
    assert on_hand(shop, shop.rice, shop.main) == 4


def test_a_declined_stocktake_goes_back_to_counting(shop):
    clerk = shop.biz.add_staff("stock_clerk", "branch", [shop.main])
    manager = shop.biz.add_staff("branch_manager", "branch", [shop.main])
    take = start(clerk, shop)
    count(clerk, take, shop.rice, 4)
    act(clerk, take, "submit")
    resp = act(manager, take, "decline", reason="Count the back store too")
    assert resp.json()["status"] == "counting"
    assert count(clerk, take, shop.rice, 10).status_code == 200
    assert act(clerk, take, "submit").json()["status"] == "applied"  # no difference now
    assert on_hand(shop, shop.rice, shop.main) == 10


def test_reopening_withdraws_the_pending_request(shop):
    clerk = shop.biz.add_staff("stock_clerk", "branch", [shop.main])
    take = start(clerk, shop)
    count(clerk, take, shop.rice, 4)
    take = act(clerk, take, "submit").json()
    assert act(clerk, take, "reopen").json()["status"] == "counting"
    with tenant_context(shop.biz.tenant_id):
        assert ApprovalRequest.objects.get(pk=take["approval_request_id"]).status == "cancelled"


def test_a_manager_who_may_approve_applies_their_own_count_at_once(shop):
    manager = shop.biz.add_staff("branch_manager", "branch", [shop.main])
    take = start(manager, shop)
    count(manager, take, shop.rice, 4)
    assert act(manager, take, "submit").json()["status"] == "applied"


def test_sales_during_the_count_are_not_differences(shop):
    """Each line is compared with the stock when it was counted: stock that moves later
    (a sale, a transfer) is not counted as a difference."""
    manager = shop.biz.add_staff("branch_manager", "branch", [shop.main])
    take = start(manager, shop)
    count(manager, take, shop.soap, 20)  # matches
    send(shop.owner, shop, [(shop.soap, 5)])  # stock moves after the count
    take = act(manager, take, "submit").json()
    assert take["status"] == "applied" and take["totals"]["lines_different"] == 0
    assert on_hand(shop, shop.soap, shop.main) == 15
    assert_levels_match_ledger(shop)


def test_one_open_stocktake_per_branch_and_cancel(shop):
    take = start(shop.owner, shop)
    resp = shop.owner.post("/api/v1/stocktakes", {"branch": shop.main}, format="json")
    assert resp.json()["code"] == "stocktake_open"
    assert act(shop.owner, take, "submit").json()["code"] == "nothing_counted"
    count(shop.owner, take, shop.soap, 3)
    assert act(shop.owner, take, "cancel").json()["status"] == "cancelled"
    assert on_hand(shop, shop.soap, shop.main) == 20  # nothing posted
    start(shop.owner, shop)


def test_the_share_threshold_can_be_changed(shop):
    resp = shop.owner.patch(
        "/api/v1/approvals/policies/inventory.stocktake",
        {"threshold_percent": "100"},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    assert resp.json()["threshold_percent"] == "100.00"
    assert resp.json()["offline_possible"] is False
    bad = shop.owner.patch(
        "/api/v1/approvals/policies/inventory.stocktake", {"allow_offline": True}, format="json"
    )
    assert bad.json()["code"] == "invalid_value"
    clerk = shop.biz.add_staff("stock_clerk", "branch", [shop.main])
    take = start(clerk, shop)
    count(clerk, take, shop.soap, 19)  # GHS 10, 100% of counted, within both now
    assert act(clerk, take, "submit").json()["status"] == "applied"


# ---------------------------------------------------------------- batches (doc 30, stage 3)


def _batches_on(shop, on=True):
    with tenant_context(shop.biz.tenant_id):
        org = Organisation.objects.get()
        org.modules = {**(org.modules or {}), "batches": on}
        org.save()


def _batched(shop, stock=()):
    """A product that records batches, with (number, days until expiry, quantity) at Main."""
    _batches_on(shop)
    resp = shop.owner.post(
        "/api/v1/products",
        {"name": "Paracetamol", "price": "20.00", "sku": "PARA", "track_batches": True},
        format="json",
    )
    assert resp.status_code == 201, resp.json()
    variant = resp.json()["variant_id"]
    if not stock:
        return variant, {}
    _count(shop.owner, variant, shop.main, sum(q for _n, _d, q in stock))
    counted = shop.owner.post(
        "/api/v1/stock-batches/count",
        {
            "variant": variant,
            "branch": shop.main,
            "batches": [
                {"batch_number": n, "expiry_date": _day(d), "quantity": str(q)}
                for n, d, q in stock
            ],
        },
        format="json",
    )
    assert counted.status_code == 201, counted.json()
    with tenant_context(shop.biz.tenant_id):
        return variant, {b.number: str(b.id) for b in Batch.objects.all()}


def _day(days):
    return (timezone.localdate() + timedelta(days=days)).isoformat()


def _held(shop, branch):
    with tenant_context(shop.biz.tenant_id):
        rows = BatchLevel.objects.filter(branch_id=branch).select_related("batch")
        return {r.batch.number: r.on_hand for r in rows}


def _adjust(shop, variant, **body):
    return shop.owner.post(
        "/api/v1/stock-adjustments",
        {"variant": variant, "branch": shop.main, **body},
        format="json",
    )


def test_an_adjustment_counts_one_batch_and_cannot_take_more_than_it_holds(shop):
    para, ids = _batched(shop, [("A", 30, 5), ("B", 90, 5)])
    resp = _adjust(shop, para, batch=ids["A"], counted_quantity="3", reason="correction")
    assert resp.status_code == 201, resp.json()
    over = _adjust(shop, para, batch=ids["B"], quantity_change="-6", reason="expired")
    assert over.json()["code"] == "not_enough_stock"
    loose = _adjust(shop, para, quantity_change="-1", reason="damaged")
    assert loose.json()["code"] == "not_enough_stock"  # nothing is outside a batch
    assert _held(shop, shop.main) == {"A": 3, "B": 5}
    assert on_hand(shop, para, shop.main) == 8


def test_a_batch_travels_between_branches(shop):
    para, ids = _batched(shop, [("A", 30, 5), ("B", 90, 5)])
    resp = send(
        shop.owner,
        shop,
        [
            {"variant": para, "batch": ids["A"], "quantity": "2"},
            {"variant": para, "batch": ids["B"], "quantity": "1"},
        ],
    )
    assert resp.status_code == 201, resp.json()
    transfer = resp.json()
    assert {(x["batch_number"], x["expiry_date"]) for x in transfer["lines"]} == {
        ("A", _day(30)),
        ("B", _day(90)),
    }
    got = shop.owner.post(f"/api/v1/stock-transfers/{transfer['id']}/receive", {}, format="json")
    assert got.status_code == 200, got.json()
    assert _held(shop, shop.main) == {"A": 3, "B": 4}
    assert _held(shop, shop.second) == {"A": 2, "B": 1}
    too_many = send(shop.owner, shop, [{"variant": para, "batch": ids["A"], "quantity": "4"}])
    assert too_many.json()["code"] == "not_enough_stock"
    back = send(shop.owner, shop, [{"variant": para, "batch": ids["A"], "quantity": "1"}]).json()
    shop.owner.post(
        f"/api/v1/stock-transfers/{back['id']}/cancel", {"reason": "no van"}, format="json"
    )
    assert _held(shop, shop.main) == {"A": 3, "B": 4}
    assert_levels_match_ledger(shop)


def _start(shop, branch):
    resp = shop.owner.post("/api/v1/stocktakes", {"branch": branch}, format="json")
    assert resp.status_code == 201, resp.json()
    return resp.json()


def _tally(shop, take, variant, counted, **batch):
    resp = shop.owner.post(
        f"/api/v1/stocktakes/{take['id']}/count",
        {"variant": variant, "counted": str(counted), **batch},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    return shop.owner.get(f"/api/v1/stocktakes/{take['id']}").json()


def test_a_stocktake_counts_each_batch_and_one_found_on_the_shelf(shop):
    para, ids = _batched(shop, [("B", 90, 5), ("A", 30, 5)])
    _adjust(shop, para, quantity_change="2", reason="found")  # two in no batch
    take = _start(shop, shop.main)
    rows = [x["batch_number"] for x in take["lines"] if x["variant"] == para]
    assert rows == ["A", "B", None]
    _tally(shop, take, para, 4, batch=ids["A"])
    _tally(shop, take, para, 5, batch=ids["B"])
    _tally(shop, take, para, 0)
    take = _tally(shop, take, para, 3, batch_number="C", expiry_date=_day(200))
    # Three found under C, two fewer loose and one fewer of A: nothing differs in total.
    assert take["totals"]["lines_counted"] == 1
    assert take["totals"]["lines_different"] == 0
    done = shop.owner.post(f"/api/v1/stocktakes/{take['id']}/submit", {}, format="json")
    assert done.json()["status"] == "applied", done.json()
    assert _held(shop, shop.main) == {"A": 4, "B": 5, "C": 3}
    assert on_hand(shop, para, shop.main) == 12
    assert_levels_match_ledger(shop)


def test_with_the_module_off_stock_work_ignores_batches(shop):
    para, ids = _batched(shop, [("A", 30, 5)])
    _batches_on(shop, False)
    ignored = _adjust(shop, para, batch=ids["A"], quantity_change="-1", reason="damaged")
    assert ignored.status_code == 201
    resp = send(shop.owner, shop, [{"variant": para, "batch": ids["A"], "quantity": "1"}])
    assert resp.json()["lines"][0]["batch"] is None
    take = _start(shop, shop.main)
    assert [x["batch"] for x in take["lines"] if x["variant"] == para] == [None]
    assert _held(shop, shop.main) == {"A": 5}


def test_a_batch_can_be_followed_from_delivery_to_count_and_recalled(shop):
    para, _ = _batched(shop)
    supplier = shop.owner.post("/api/v1/suppliers", {"name": "Maker"}, format="json").json()
    got = shop.owner.post(
        "/api/v1/goods-receipts",
        {
            "supplier": supplier["id"],
            "branch": shop.main,
            "lines": [
                {
                    "variant": para,
                    "quantity": "10",
                    "unit_cost": "5.00",
                    "batch_number": "B07",
                    "expiry_date": _day(300),
                }
            ],
        },
        format="json",
    )
    assert got.status_code == 201, got.json()
    till = Till(shop.owner, shop.biz.register_id)
    listed = shop.owner.get("/api/v1/products?search=Paracetamol").json()["results"]
    product = shop.owner.get(f"/api/v1/products/{listed[0]['id']}").json()
    sale = till.sale([(product, 3)])
    assert till.push_one(sale)["status"] == "accepted"
    with tenant_context(shop.biz.tenant_id):
        b07 = str(Batch.objects.get().id)
    moved = send(shop.owner, shop, [{"variant": para, "batch": b07, "quantity": "4"}]).json()
    shop.owner.post(f"/api/v1/stock-transfers/{moved['id']}/receive", {}, format="json")
    take = _start(shop, shop.second)
    _tally(shop, take, para, 3, batch=b07)
    submitted = shop.owner.post(f"/api/v1/stocktakes/{take['id']}/submit", {}, format="json")
    if submitted.json()["status"] != "applied":  # a big difference waits for approval
        shop.owner.post(f"/api/v1/stocktakes/{take['id']}/approve", {}, format="json")

    held = shop.owner.get("/api/v1/stock-batches?batch_number=b07").json()["results"]
    assert {(r["branch"], Decimal(r["on_hand"])) for r in held} == {
        (str(shop.main), 3),
        (shop.second, 3),
    }
    moves = shop.owner.get("/api/v1/stock-movements?batch_number=b07").json()["results"]
    assert sorted(m["reason"] for m in moves) == [
        "receipt",
        "sale",
        "stocktake",
        "transfer_in",
        "transfer_out",
    ]
    assert any(sale["payload"]["sale"]["receipt_no"] in m["note"] for m in moves)
    assert shop.owner.get("/api/v1/stock-movements?batch_number=nope").json()["results"] == []
    with tenant_context(shop.biz.tenant_id):
        assert services.batch_problems() == []


def test_a_count_of_a_batched_product_has_to_say_which_batch(shop):
    para, _ids = _batched(shop, [("A", 30, 5)])
    resp = _adjust(shop, para, counted_quantity="5")
    assert resp.json()["code"] == "batch_required"
    assert on_hand(shop, para, shop.main) == 5
    loose = _adjust(shop, para, batch=None, counted_quantity="2", reason="found")
    assert loose.status_code == 201, loose.json()
    assert _held(shop, shop.main) == {"A": 5}
    assert on_hand(shop, para, shop.main) == 7
