"""Step 6.7 (doc 21 §5.7, doc 05 §9): the pricing assistant.

Done when a run's prices match hand-worked examples, nothing applies before approval,
self-approval is refused and tills get the new prices.

EVERY RATE HERE IS A MADE-UP EXAMPLE, chosen to make the sums easy to check by hand. None is
any provider's real fee. The example mix: half paid by card at an example 2 %, half in cash
with no fee, so on average 1 % of the price goes in fees (net(P) = 0.99·P).
"""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from apps.audit.models import AuditEvent
from apps.catalogue.models import Variant
from apps.platform_core.context import tenant_context
from apps.pricing import calc

from .sync_helpers import Till, product

pytestmark = pytest.mark.django_db
D = Decimal

EXAMPLE_2 = SimpleNamespace(rate=D("0.02"), fixed=D(0), cap=None, minimum=None)
HALF_CARD = [(D("0.5"), EXAMPLE_2), (D("0.5"), None)]


# ---------------------------------------------------------------- the arithmetic, by hand


@pytest.mark.parametrize(
    ("old", "cost", "strategy", "extra", "expected"),
    [
        # 0.99·P ≥ 10.00 → P ≥ 10.1010 → 10.11, up to the next 0.10
        ("10.00", "7.00", "keep_profit", {}, "10.20"),
        # 0.99·P − 7 ≥ 0.30·P → 0.69·P ≥ 7 → P ≥ 10.1449 → 10.15 → 10.20
        ("10.00", "7.00", "keep_margin", {}, "10.20"),
        # 0.99·P ≥ 46.00 → 46.4646 → 46.47 → 46.50
        ("46.00", "40.00", "keep_profit", {}, "46.50"),
        # margin now 6/46; (0.99 − 0.130435)·P ≥ 40 → P ≥ 46.5352 → 46.54 → 46.60
        ("46.00", "40.00", "keep_margin", {}, "46.60"),
        # a target margin of 40 %: 0.59·P ≥ 7 → 11.8644 → 11.87 → 11.90
        ("10.00", "7.00", "keep_margin", {"target_margin_percent": D("40")}, "11.90"),
        # at least 35 % after fees: 0.64·P ≥ 7 → 10.9375 → 10.94 → 11.00
        ("10.00", "7.00", "keep_profit", {"min_margin_percent": D("35")}, "11.00"),
        # +5 % is 10.50; the largest increase of 3 % holds it at 10.30
        (
            "10.00",
            "7.00",
            "change_percent",
            {"change_percent": D("5"), "max_increase_percent": D("3")},
            "10.30",
        ),
        # rounded to 0.50 instead: 10.11 → 10.50
        ("10.00", "7.00", "keep_profit", {"step": D("0.50")}, "10.50"),
    ],
)
def test_suggested_prices_match_hand_worked_examples(old, cost, strategy, extra, expected):
    result = calc.suggest(old=D(old), cost=D(cost), mix=HALF_CARD, strategy=strategy, **extra)
    assert result["status"] == "change", result
    assert result["price"] == D(expected)


def test_products_it_cannot_price_are_left_out_with_the_reason():
    no_cost = calc.suggest(old=D("10"), cost=None, mix=HALF_CARD, strategy="keep_profit")
    assert no_cost["status"] == "left_out" and "cost" in no_cost["why"][0]
    below = calc.suggest(
        old=D("10"), cost=D("9.95"), mix=HALF_CARD, strategy="change_percent", change_percent=-5
    )
    assert below["status"] == "left_out" and "below cost" in below["why"][-1]
    same = calc.suggest(old=D("10.20"), cost=D("7"), mix=[(D(1), None)], strategy="keep_profit")
    assert same["status"] == "same"


def test_margins_are_after_the_expected_fees():
    # (0.99 · 10.00 − 7.00) / 10.00 = 29.00 %; at 10.20: (10.098 − 7) / 10.20 = 30.37 %
    assert calc.margin_after_fees(D("10.00"), D("7.00"), HALF_CARD) == D("29.00")
    assert calc.margin_after_fees(D("10.20"), D("7.00"), HALF_CARD) == D("30.37")


# ---------------------------------------------------------------- through the API


@pytest.fixture
def shop(make_business):
    biz = make_business()
    biz.planner = biz.add_staff("inventory_manager", name="Esi Stock")
    biz.gm = biz.add_staff("general_manager", name="Kwame GM")
    biz.cashier = biz.add_staff("cashier", "branch", [biz.branch_id])
    card = biz.client.post(
        "/api/v1/fee-schedules",
        {
            "method": "card",
            "rate_percent": "2",
            "effective_from": "2026-01-01",
            "source": "Example only: made-up rate for a test",
            "checked_on": "2026-11-01",
        },
        format="json",
    )
    assert card.status_code == 201, card.json()
    biz.card = card.json()["id"]
    biz.milo = product(biz.client, "Milo", "10.00", cost_price="7.00")
    biz.sugar = product(biz.client, "Sugar", "46.00", cost_price="40.00")
    biz.salt = product(biz.client, "Salt", "3.00")  # no cost price
    return biz


def run(shop, client=None, **fields):
    body = {
        "strategy": "keep_profit",
        "all_products": True,
        "mix": [
            {"schedule": shop.card, "share_percent": "50", "label": "Card"},
            {"schedule": None, "share_percent": "50", "label": "Cash"},
        ],
        "mix_source": "Example mix",
        **fields,
    }
    resp = (client or shop.planner).post("/api/v1/price-runs", body, format="json")
    assert resp.status_code == 201, resp.json()
    return resp.json()


def lines(found):
    return {line["name"]: line for line in found["lines"]}


def price_of(shop, item):
    return shop.client.get(f"/api/v1/products/{item['id']}").json()["price"]


def ask(shop, found, names=None, client=None):
    chosen = [
        line["id"]
        for line in found["lines"]
        if line["status"] == "change" and (names is None or line["name"] in names)
    ]
    resp = (client or shop.planner).post(
        f"/api/v1/price-runs/{found['id']}/ask",
        {"line_ids": chosen, "reason": "Card fees since we took card payments"},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    return resp.json()


def test_a_run_previews_prices_and_nothing_changes_until_a_manager_approves(shop):
    found = run(shop)
    assert found["number"] == 1 and found["status"] == "ready"
    shown = lines(found)
    assert shown["Milo"]["new_price"] == "10.2000" and shown["Sugar"]["new_price"] == "46.5000"
    assert shown["Milo"]["margin_before"] == "29.00" and shown["Milo"]["margin_after"] == "30.37"
    assert shown["Salt"]["status"] == "left_out" and shown["Salt"]["new_price"] is None
    assert found["counts"] == {"change": 2, "same": 0, "left_out": 1}
    assert found["mix"][0]["fees"] == "2 % + 0.00"

    waiting = ask(shop, found)
    assert waiting["status"] == "waiting_approval"
    assert price_of(shop, shop.milo) == "10.0000"  # nothing applied before approval

    cursor = shop.client.get("/api/v1/sync/pull?cursor=0").json()["cursor"]
    done = shop.gm.post(f"/api/v1/price-runs/{found['id']}/approve", {}, format="json")
    assert done.status_code == 200, done.json()
    assert done.json()["status"] == "applied" and done.json()["applied_count"] == 2
    assert price_of(shop, shop.milo) == "10.2000" and price_of(shop, shop.sugar) == "46.5000"
    # Tills get the new prices at their next sync.
    pulled = shop.client.get(f"/api/v1/sync/pull?cursor={cursor}").json()["changes"]["variants"]
    assert sorted(v["price"] for v in pulled) == ["10.2000", "46.5000"]
    with tenant_context(shop.tenant_id):
        changed = AuditEvent.objects.filter(action="price.changed").order_by("-seq").first()
    assert changed.after["price_run"] == 1 and changed.approval_request_id is not None
    assert changed.reason.startswith("Suggested by the pricing assistant, run 1")


def test_nobody_approves_prices_from_their_own_run(shop):
    found = run(shop, client=shop.gm)
    ask(shop, found, client=shop.gm)
    own = shop.gm.post(f"/api/v1/price-runs/{found['id']}/approve", {}, format="json")
    assert own.status_code == 400 and own.json()["code"] == "self_approval"
    # The person who ran it cannot approve on the approvals screen either.
    request_id = (
        found and shop.gm.get(f"/api/v1/price-runs/{found['id']}").json()["approval_request_id"]
    )
    other = shop.gm.post(
        f"/api/v1/approvals/requests/{request_id}/decide", {"decision": "approved"}, format="json"
    )
    assert other.status_code in (400, 403)
    assert price_of(shop, shop.milo) == "10.0000"
    # The owner may.
    assert shop.client.post(f"/api/v1/price-runs/{found['id']}/approve").status_code == 200


def test_only_owners_and_general_managers_approve(shop):
    found = run(shop)
    ask(shop, found)
    assert shop.planner.post(f"/api/v1/price-runs/{found['id']}/approve").status_code == 403
    assert shop.cashier.get("/api/v1/price-runs").status_code == 403
    assert shop.cashier.post("/api/v1/price-runs", {}, format="json").status_code == 403


def test_a_price_changed_by_hand_since_the_run_is_left_as_it_is(shop):
    found = run(shop)
    ask(shop, found)
    shop.client.post(
        f"/api/v1/products/{shop.milo['id']}/price", {"amount": "11.00"}, format="json"
    )
    done = shop.gm.post(f"/api/v1/price-runs/{found['id']}/approve").json()
    assert done["applied_count"] == 1
    assert price_of(shop, shop.milo) == "11.0000"  # not overwritten
    assert "changed since the run" in lines(done)["Milo"]["apply_note"]


def test_only_the_chosen_changes_are_asked_for(shop):
    found = run(shop)
    ask(shop, found, names={"Sugar"})
    shop.gm.post(f"/api/v1/price-runs/{found['id']}/approve")
    assert price_of(shop, shop.milo) == "10.0000" and price_of(shop, shop.sugar) == "46.5000"


def test_declined_and_withdrawn_runs_change_nothing(shop):
    found = run(shop)
    ask(shop, found)
    no_reason = shop.gm.post(f"/api/v1/price-runs/{found['id']}/decline", {}, format="json")
    assert no_reason.status_code == 400
    declined = shop.gm.post(
        f"/api/v1/price-runs/{found['id']}/decline", {"reason": "Not this month"}, format="json"
    )
    assert declined.json()["status"] == "declined"

    second = run(shop)
    assert second["number"] == 2
    ask(shop, second)
    back = shop.planner.post(f"/api/v1/price-runs/{second['id']}/withdraw").json()
    assert back["status"] == "ready" and not any(line["selected"] for line in back["lines"])
    assert price_of(shop, shop.milo) == "10.0000"
    with tenant_context(shop.tenant_id):
        assert Variant.objects.get(pk=shop.milo["variant_id"]).current_price.amount == D("10.00")


def test_the_price_change_rule_cannot_be_turned_off(shop):
    resp = shop.client.patch(
        "/api/v1/approvals/policies/pricing.price_change", {"is_active": False}, format="json"
    )
    assert resp.status_code == 400


def test_runs_check_what_they_are_given(shop):
    body = {"strategy": "keep_profit", "all_products": True}
    bad_mix = [{"schedule": shop.card, "share_percent": "60"}, {"share_percent": "30"}]
    resp = shop.planner.post("/api/v1/price-runs", {**body, "mix": bad_mix}, format="json")
    assert resp.status_code == 400
    mix = [{"share_percent": "100"}]
    resp = shop.planner.post(
        "/api/v1/price-runs", {**body, "mix": mix, "strategy": "change_percent"}, format="json"
    )
    assert resp.status_code == 400 and resp.json()["field"] == "change_percent"
    resp = shop.planner.post(
        "/api/v1/price-runs", {**body, "mix": mix, "rounding": "0.20"}, format="json"
    )
    assert resp.status_code == 400 and resp.json()["field"] == "rounding"


def test_the_payment_mix_comes_from_real_sales(shop):
    till = Till(shop.client, shop.register_id)
    item = product(shop.client, "Rice", "30.00", stock=10, branch=shop.branch_id)
    till.push_one(till.sale([(item, 1)], tenders=[("card", "30.00", "C1")]))
    till.push_one(till.sale([(item, 1)], tenders=[("cash", "10.00"), ("card", "20.00", "C2")]))
    mix = shop.planner.get("/api/v1/reports/payment-mix?days=30").json()
    shares = {line["method"]: line for line in mix["lines"]}
    assert shares["card"]["share_percent"] == "83.33" and shares["card"]["schedule"] == shop.card
    assert shares["cash"]["share_percent"] == "16.67" and shares["cash"]["schedule"] is None
    assert shop.cashier.get("/api/v1/reports/payment-mix").status_code == 403


def test_a_mix_of_one_way_of_paying_is_all_of_it(shop):
    # Found on the demo: a share of 100 % was refused as if it were a fee rate.
    found = run(shop, mix=[{"schedule": None, "share_percent": "100"}])
    assert lines(found)["Milo"]["status"] == "same"  # no fees: nothing to cover
    estimate = shop.client.post(
        "/api/v1/fee-schedules/estimate",
        {"amount": "10.00", "mix": [{"schedule": shop.card, "share_percent": "100"}]},
        format="json",
    )
    assert estimate.status_code == 200, estimate.json()
    assert estimate.json()["price_to_keep_amount"] == "10.21"  # 10 / 0.98 = 10.2041
