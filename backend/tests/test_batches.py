"""Doc 30 stage 1: batches and expiry dates on deliveries, the opening batch count and the
list of what is expiring."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.db.models import Sum
from django.utils import timezone

from apps.catalogue.models import Variant
from apps.inventory.models import Batch, BatchLevel, StockLevel, StockMovement
from apps.organisations import modules
from apps.organisations.models import Organisation
from apps.platform_core.context import tenant_context
from tests.sync_helpers import Till

pytestmark = pytest.mark.django_db


class Shop:
    pass


def day(offset):
    return (timezone.localdate() + timedelta(days=offset)).isoformat()


@pytest.fixture
def shop(make_business):
    biz = make_business()
    s = Shop()
    s.biz, s.owner, s.main = biz, biz.client, biz.branch_id
    set_batches(s, True)
    resp = s.owner.post(
        "/api/v1/products",
        {"name": "Paracetamol", "price": "20.00", "sku": "PARA", "track_batches": True},
        format="json",
    )
    assert resp.status_code == 201, resp.json()
    s.product, s.para = resp.json()["id"], resp.json()["variant_id"]
    resp = s.owner.post(
        "/api/v1/suppliers", {"name": "Accra Wholesale", "phone": "0244000111"}, format="json"
    )
    s.supplier = resp.json()["id"]
    return s


def set_batches(s, on):
    with tenant_context(s.biz.tenant_id):
        Organisation.objects.filter(pk=s.biz.organisation_id).update(modules={"batches": on})


def line(variant, quantity, number=None, expires=None):
    body = {"variant": variant, "quantity": str(quantity), "unit_cost": "5.00"}
    if number is not None:
        body["batch_number"] = number
    if expires is not None:
        body["expiry_date"] = expires
    return body


def receive(s, *lines, **extra):
    body = {"supplier": s.supplier, "branch": s.main, "lines": list(lines), **extra}
    return s.owner.post("/api/v1/goods-receipts", body, format="json")


def count(s, *batches):
    return s.owner.post(
        "/api/v1/stock-batches/count",
        {
            "variant": s.para,
            "branch": s.main,
            "batches": [
                {"batch_number": n, "expiry_date": e, "quantity": str(q)} for n, e, q in batches
            ],
        },
        format="json",
    )


def held(s):
    """{batch number: quantity}, and the total stock, checked against the ledger."""
    with tenant_context(s.biz.tenant_id):
        levels = {
            lv.batch.number: lv.on_hand
            for lv in BatchLevel.objects.select_related("batch").filter(branch_id=s.main)
        }
        total = StockLevel.objects.get(variant_id=s.para, branch_id=s.main).on_hand
        moved = StockMovement.objects.filter(variant_id=s.para, branch_id=s.main)
        assert total == moved.aggregate(t=Sum("qty_delta"))["t"]
        for number, quantity in levels.items():
            assert quantity == moved.filter(batch__number=number).aggregate(t=Sum("qty_delta"))["t"]
    return levels, total


def test_one_delivery_with_two_batches_of_a_product(shop):
    resp = receive(
        shop, line(shop.para, 40, "A12", day(60)), line(shop.para, 60, " B07 ", day(300))
    )
    assert resp.status_code == 201, resp.json()
    assert [(row["batch_number"], row["expiry_date"]) for row in resp.json()["lines"]] == [
        ("A12", day(60)),
        ("B07", day(300)),
    ]
    assert held(shop) == ({"A12": Decimal(40), "B07": Decimal(60)}, Decimal(100))


@pytest.mark.parametrize(
    "lines, code",
    [
        ([(10, None, None)], "batch_required"),
        ([(10, "A12", None)], "batch_required"),
        ([(10, "A12", -1)], "batch_expired"),
        ([(10, "A12", 60), (5, "A12", 60)], "duplicate_line"),
    ],
)
def test_bad_delivery_lines_are_refused_whole(shop, lines, code):
    resp = receive(
        shop,
        *[line(shop.para, q, n, day(e) if e is not None else None) for q, n, e in lines],
    )
    assert resp.status_code in (400, 409), resp.json()
    assert resp.json()["code"] == code
    with tenant_context(shop.biz.tenant_id):
        assert not StockMovement.objects.exists()


def test_a_batch_number_with_another_date_is_refused(shop):
    assert receive(shop, line(shop.para, 1, "A12", day(60))).status_code == 201
    resp = receive(shop, line(shop.para, 1, "A12", day(61)))
    assert resp.json()["code"] == "batch_expiry_mismatch"


def test_an_order_cannot_be_over_received_by_splitting_it_into_batches(shop):
    order = shop.owner.post(
        "/api/v1/purchase-orders",
        {"supplier": shop.supplier, "branch": shop.main, "lines": [line(shop.para, 40)]},
        format="json",
    ).json()
    shop.owner.post(f"/api/v1/purchase-orders/{order['id']}/place")
    two = [line(shop.para, 30, "A", day(60)), line(shop.para, 30, "B", day(60))]
    resp = receive(shop, *two, purchase_order=order["id"])
    assert resp.json()["code"] == "over_receipt", resp.json()


def test_with_the_module_off_receiving_is_as_before(shop):
    set_batches(shop, False)
    assert receive(shop, line(shop.para, 5)).status_code == 201
    two = receive(shop, line(shop.para, 1, "A", day(9)), line(shop.para, 1, "B", day(9)))
    assert two.json()["code"] == "duplicate_line"
    with tenant_context(shop.biz.tenant_id):
        assert not BatchLevel.objects.exists()
    resp = shop.owner.get("/api/v1/stock-batches")
    assert resp.status_code == 403 and resp.json()["code"] == "module_off"


def test_the_opening_count_moves_stock_into_batches_without_changing_the_total(shop):
    set_batches(shop, False)
    assert receive(shop, line(shop.para, 100)).status_code == 201
    set_batches(shop, True)
    unbatched = shop.owner.get(f"/api/v1/stock-batches/unbatched?branch={shop.main}").json()
    assert [(r["variant"], Decimal(r["unbatched"])) for r in unbatched] == [(shop.para, 100)]

    resp = count(shop, ("OLD", day(-3), 10), ("A12", day(20), 70))
    assert resp.status_code == 201, resp.json()
    assert Decimal(resp.json()["unbatched"]) == 20
    assert held(shop) == ({"OLD": Decimal(10), "A12": Decimal(70)}, Decimal(100))

    too_many = count(shop, ("A12", day(20), 21))
    assert too_many.json()["code"] == "batch_over_count"
    assert held(shop)[0]["A12"] == 70


def test_the_expiry_list_is_soonest_first_and_filters_by_days(shop):
    set_batches(shop, False)
    receive(shop, line(shop.para, 30))
    set_batches(shop, True)
    count(shop, ("LATE", day(200), 10), ("GONE", day(-1), 10), ("SOON", day(30), 10))

    def numbers(query=""):
        resp = shop.owner.get(f"/api/v1/stock-batches{query}")
        assert resp.status_code == 200, resp.json()
        return [r["batch_number"] for r in resp.json()["results"]]

    assert numbers() == ["GONE", "SOON", "LATE"]
    assert numbers("?within=30") == ["GONE", "SOON"]
    assert numbers("?expired=true") == ["GONE"]
    first = shop.owner.get("/api/v1/stock-batches").json()["results"][0]
    assert first["days_left"] == -1 and first["cost_value"] == "50.00"


def test_batches_need_stock_counting(shop):
    resp = shop.owner.patch(
        f"/api/v1/products/{shop.product}", {"track_stock": False}, format="json"
    )
    assert resp.status_code == 200, resp.json()
    with tenant_context(shop.biz.tenant_id):
        assert Variant.objects.get(pk=shop.para).product.track_batches is False
    resp = shop.owner.patch(
        f"/api/v1/products/{shop.product}", {"track_batches": True}, format="json"
    )
    assert resp.json()["code"] == "batches_need_stock"


def test_the_ledger_is_still_append_only(shop):
    receive(shop, line(shop.para, 1, "A", day(9)))
    with connection.cursor() as cursor, pytest.raises(Exception, match="append-only"):
        cursor.execute("UPDATE inventory_stockmovement SET note = 'x'")


# ---------------------------------------------------------------- stage 2: selling


def stocked(shop, *batches):
    """Receive (number, days until expiry, quantity) batches and give each batch's id."""
    resp = receive(shop, *[line(shop.para, q, n, day(e)) for n, e, q in batches])
    assert resp.status_code == 201, resp.json()
    with tenant_context(shop.biz.tenant_id):
        return {b.number: str(b.id) for b in Batch.objects.all()}


def product_of(shop):
    return shop.owner.get(f"/api/v1/products/{shop.product}").json()


def sell(till, shop, quantity, batches=None, **kwargs):
    event = till.sale([(product_of(shop), quantity)], seller=till.member_id(), **kwargs)
    if batches:
        event["schema"] = 9
        event["payload"]["sale"]["lines"][0]["batches"] = [
            {"batch_id": b, "quantity": str(q)} for b, q in batches
        ]
    return event


def pushed(till, event):
    result = till.push_one(event)
    assert result["status"] in ("accepted", "accepted_with_conflict"), result
    return {c["type"] for c in result.get("conflicts", [])}


@pytest.fixture
def till(shop):
    return Till(shop.owner, shop.biz.register_id)


def test_a_sale_without_batches_takes_the_earliest_and_splits(shop, till):
    stocked(shop, ("LATE", 300, 10), ("SOON", 30, 4))
    assert pushed(till, sell(till, shop, 6)) == set()
    assert held(shop) == ({"SOON": Decimal(0), "LATE": Decimal(8)}, Decimal(8))


def test_the_named_batch_is_believed(shop, till):
    ids = stocked(shop, ("LATE", 300, 10), ("SOON", 30, 4))
    assert pushed(till, sell(till, shop, 3, [(ids["LATE"], 3)])) == set()
    assert held(shop)[0] == {"SOON": Decimal(4), "LATE": Decimal(7)}


def test_short_and_unknown_batches_keep_the_sale_and_are_flagged(shop, till):
    ids = stocked(shop, ("A", 30, 2), ("B", 60, 10))
    assert pushed(till, sell(till, shop, 3, [(ids["A"], 3)])) == {"batch_short"}
    assert held(shop)[0] == {"A": Decimal(-1), "B": Decimal(10)}
    unknown = sell(till, shop, 1, [("01a00000-0000-7000-8000-000000000000", 1)])
    assert pushed(till, unknown) == {"batch_unknown"}
    assert held(shop)[0]["B"] == 9


def test_expiry_is_judged_on_the_day_of_the_sale(shop, till):
    ids = stocked(shop, ("A", 0, 5))
    with tenant_context(shop.biz.tenant_id):
        Batch.objects.update(expiry_date=timezone.localdate() - timedelta(days=1))
    two_days_ago = timezone.now() - timedelta(days=2)
    early = sell(till, shop, 1, [(ids["A"], 1)], created_at=two_days_ago)
    assert "expired_batch_sold" not in pushed(till, early)
    assert "expired_batch_sold" in pushed(till, sell(till, shop, 1, [(ids["A"], 1)]))
    # A sale that names nothing is never given an expired batch.
    assert "expired_batch_sold" not in pushed(till, sell(till, shop, 1))
    assert held(shop) == ({"A": Decimal(3)}, Decimal(2))


def test_returns_go_back_to_the_batch_and_only_once(shop, till):
    stocked(shop, ("SOON", 30, 4), ("LATE", 300, 10))
    sale = sell(till, shop, 6)
    pushed(till, sale)
    pushed(till, till.return_items(sale, [(0, "3")]))
    assert held(shop)[0] == {"SOON": Decimal(1), "LATE": Decimal(10)}
    pushed(till, till.return_items(sale, [(0, "3")]))
    assert held(shop) == ({"SOON": Decimal(4), "LATE": Decimal(10)}, Decimal(14))


def test_an_expired_return_is_written_off(shop, till):
    stocked(shop, ("A", 30, 5))
    sale = sell(till, shop, 2)
    pushed(till, sale)
    with tenant_context(shop.biz.tenant_id):
        Batch.objects.update(expiry_date=timezone.localdate() - timedelta(days=1))
    pushed(till, till.return_items(sale, [(0, "2", True)]))
    assert held(shop) == ({"A": Decimal(3)}, Decimal(3))


def test_with_the_module_off_a_sale_ignores_batches(shop, till):
    ids = stocked(shop, ("A", 30, 5))
    set_batches(shop, False)
    assert pushed(till, sell(till, shop, 2, [(ids["A"], 2)])) == set()
    assert held(shop) == ({"A": Decimal(5)}, Decimal(3))


def test_tills_receive_batch_quantities(shop):
    ids = stocked(shop, ("A", 30, 5))
    page = shop.owner.get("/api/v1/sync/bootstrap").json()["changes"]
    assert [
        (r["batch_id"], r["number"], r["expiry_date"], r["variant_id"], Decimal(r["on_hand"]))
        for r in page["batch_levels"]
    ] == [(ids["A"], "A", day(30), shop.para, 5)]
    assert page["products"][0]["track_batches"] is True


def test_the_expiry_notice_counts_what_is_held(shop):
    assert shop.owner.get("/api/v1/auth/me").json()["expiry_notice"] is None
    stocked(shop, ("A", 5, 1), ("B", 40, 1), ("C", 400, 1))
    with tenant_context(shop.biz.tenant_id):
        Batch.objects.filter(number="A").update(
            expiry_date=timezone.localdate() - timedelta(days=1)
        )
    me = shop.owner.get("/api/v1/auth/me").json()
    assert me["expiry_notice"] == {"expired": 1, "soon": 1, "days": 90}
    resp = shop.owner.patch("/api/v1/organisation", {"expiring_soon_days": 30}, format="json")
    assert resp.status_code == 200, resp.json()
    assert shop.owner.get("/api/v1/auth/me").json()["expiry_notice"]["soon"] == 0
    set_batches(shop, False)
    assert shop.owner.get("/api/v1/auth/me").json()["expiry_notice"] is None


def test_a_change_in_quantity_reaches_the_next_pull(shop, till):
    stocked(shop, ("A", 30, 5))
    cursor = shop.owner.get("/api/v1/sync/bootstrap").json()["cursor"]

    def pulled():
        nonlocal cursor
        page = shop.owner.get(f"/api/v1/sync/pull?cursor={cursor}").json()
        cursor = page["cursor"]
        return [(r["number"], Decimal(r["on_hand"])) for r in page["changes"]["batch_levels"]]

    sale = sell(till, shop, 2)
    pushed(till, sale)
    assert pulled() == [("A", 3)]
    pushed(till, till.return_items(sale, [(0, "1")]))
    assert pulled() == [("A", 4)]


def test_a_new_pharmacy_starts_with_batches_on(db):
    assert modules.starting_switches("pharmacy")["batches"] is True
    assert "batches" not in modules.starting_switches("shop")
