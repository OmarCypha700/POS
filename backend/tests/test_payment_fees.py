"""Step 6.6 (doc 21 §5.6, doc 05 §9): fee schedules and what payments cost.

Done when fees come only from schedules the business entered, with where they checked them,
and the figures match hand-worked examples, caps and minimums included.

EVERY RATE HERE IS A MADE-UP EXAMPLE, chosen to make the sums easy to check by hand. None is
any provider's real fee.
"""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.payments.models import PaymentAttempt
from apps.platform_core.context import tenant_context
from apps.pricing import calc

from .test_payment_reconciliation import a_sale, paid, report, shop  # noqa: F401
from .test_payments import connect

D = Decimal


def example(rate, fixed="0", cap=None, minimum=None):
    """A made-up example schedule (rate in percent), not any provider's fee."""
    return SimpleNamespace(
        rate=D(rate) / 100,
        fixed=D(fixed),
        cap=None if cap is None else D(cap),
        minimum=None if minimum is None else D(minimum),
    )


EXAMPLE_FLAT = example("1.5")  # 1.5 %
EXAMPLE_CAPPED = example("2", fixed="0.50", cap="5.00")  # 2 % + 0.50, at most 5.00
EXAMPLE_MINIMUM = example("1", minimum="1.00")  # 1 %, at least 1.00


# ---------------------------------------------------------------- the arithmetic (no database)


@pytest.mark.parametrize(
    ("schedule", "gross", "fee"),
    [
        (EXAMPLE_FLAT, "100.00", "1.50"),
        (EXAMPLE_FLAT, "33.33", "0.50"),  # 0.49995 rounds half up
        (EXAMPLE_FLAT, "11.00", "0.17"),  # 0.165: half up, not to even (0.16)
        (EXAMPLE_FLAT, "10.30", "0.15"),  # 0.1545
        (EXAMPLE_CAPPED, "100.00", "2.50"),  # 2.00 + 0.50
        (EXAMPLE_CAPPED, "1000.00", "5.00"),  # 20.50, capped
        (EXAMPLE_CAPPED, "225.00", "5.00"),  # 4.50 + 0.50, exactly the cap
        (EXAMPLE_MINIMUM, "50.00", "1.00"),  # 0.50, raised to the minimum
        (EXAMPLE_MINIMUM, "200.00", "2.00"),
        (None, "75.00", "0.00"),  # no schedule: no fee
    ],
)
def test_fee_matches_hand_worked_examples(schedule, gross, fee):
    assert calc.fee(D(gross), schedule) == D(fee)


@pytest.mark.parametrize(
    ("schedule", "target", "price"),
    [
        # 100 / 0.985 = 101.5228… → 101.53 (keeps 100.007; 101.52 keeps 99.997)
        (EXAMPLE_FLAT, "100.00", "101.53"),
        # (100 + 0.50) / 0.98 = 102.551… → 102.56; fee 2.5512 is under the cap
        (EXAMPLE_CAPPED, "100.00", "102.56"),
        # (1000 + 0.50) / 0.98 gives a fee over the cap, so price = 1000 + 5.00
        (EXAMPLE_CAPPED, "1000.00", "1005.00"),
        # 50 / 0.99 gives a fee under the minimum, so price = 50 + 1.00
        (EXAMPLE_MINIMUM, "50.00", "51.00"),
        # 300 / 0.99 = 303.0303… → 303.04; fee 3.03 is over the minimum
        (EXAMPLE_MINIMUM, "300.00", "303.04"),
    ],
)
def test_gross_up_matches_hand_worked_examples_and_the_closed_form(schedule, target, price):
    assert calc.gross_for_net(D(target), [(D(1), schedule)]) == D(price)
    assert calc.closed_form_gross(D(target), schedule) == D(price)
    # The price keeps at least the target, and one minor unit less does not.
    assert calc.net(D(price), [(D(1), schedule)]) >= D(target)
    assert calc.net(D(price) - D("0.01"), [(D(1), schedule)]) < D(target)


def test_gross_up_with_a_payment_mix():
    # 60 % cash (no fee), 40 % at the 1.5 % example: N(G) = 0.994 G.
    # 100 / 0.994 = 100.6036… → 100.61
    mix = [(D("0.6"), None), (D("0.4"), EXAMPLE_FLAT)]
    assert calc.gross_for_net(D("100.00"), mix) == D("100.61")
    # Half capped example, half minimum example, for a large amount: the cap and the minimum
    # both bite differently. N(G) = 0.5 (G − 5.00) + 0.5 (G − 0.01 G) for G ≥ 225.
    # 1000 = G − 2.50 − 0.005 G → G = 1002.50 / 0.995 = 1007.5376… → 1007.54
    mix = [(D("0.5"), EXAMPLE_CAPPED), (D("0.5"), EXAMPLE_MINIMUM)]
    assert calc.gross_for_net(D("1000.00"), mix) == D("1007.54")
    assert calc.gross_for_net(D("0"), mix) == D("0")


def test_gross_up_refuses_what_cannot_work():
    with pytest.raises(ValueError, match="100 %"):
        calc.gross_for_net(D("10"), [(D("0.5"), None)])
    with pytest.raises(ValueError):
        calc.gross_for_net(D("10"), [(D(1), example("100"))])


# ---------------------------------------------------------------- schedules through the API


def schedule(client, **fields):
    body = {
        "method": "card",
        "rate_percent": "2",
        "fixed": "0.50",
        "cap": "5.00",
        "effective_from": "2026-01-01",
        "source": "Example only: made-up rate for a test",
        "checked_on": "2026-11-01",
        **fields,
    }
    return client.post("/api/v1/fee-schedules", body, format="json")


@pytest.fixture
def biz(make_business):
    return make_business()


def test_the_owner_enters_a_schedule_with_where_it_was_checked(biz):
    resp = schedule(biz.client)
    assert resp.status_code == 201, resp.json()
    body = resp.json()
    assert body["rate_percent"] == "2.0000" and body["cap"] == "5.0000"
    assert body["provider"] == "" and body["currency"] == "GHS"
    with tenant_context(biz.tenant_id):
        event = AuditEvent.objects.get(action="pricing.fee_schedule_created")
    assert event.after["rate_percent"] == "2.0000" and event.after["cap"] == "5.00"
    assert biz.client.get("/api/v1/fee-schedules").json()["results"][0]["id"] == body["id"]


@pytest.mark.parametrize(
    ("fields", "field"),
    [
        ({"source": "  "}, "source"),
        ({"checked_on": (date.today() + timedelta(days=2)).isoformat()}, "checked_on"),
        ({"rate_percent": "100"}, "rate_percent"),
        ({"rate_percent": "-1"}, "rate_percent"),
        ({"minimum": "6.00"}, "minimum"),  # more than the cap of 5.00
        ({"cap": "0"}, "cap"),
        ({"effective_to": "2025-12-31"}, "effective_to"),
        ({"fixed": "0.005"}, "fixed"),
    ],
)
def test_a_schedule_must_make_sense(biz, fields, field):
    resp = schedule(biz.client, **fields)
    assert resp.status_code == 400, resp.json()
    body = resp.json()
    assert (body.get("field") or next(iter(body["errors"]))) == field, body


def test_providers_must_exist_and_take_that_way_of_paying(biz):
    ways = biz.client.get("/api/v1/fee-schedules/ways").json()
    assert ways[0]["provider"] == "" and "cash" in ways[0]["methods"]
    assert {
        "provider": "fake",
        "name": "Fake provider (no real money)",
        "methods": ["momo", "card"],  # card through the checkout page (step 6.3)
    } in ways
    assert schedule(biz.client, provider="nobody").json()["code"] == "unknown_provider"
    assert connect(biz).status_code == 201
    assert schedule(biz.client, provider="fake", method="bank_transfer").json()["code"] == (
        "validation_error"
    )
    assert schedule(biz.client, provider="fake", method="momo").status_code == 201


def test_schedules_never_overlap_and_their_fees_never_change(biz):
    first = schedule(biz.client).json()
    clash = schedule(biz.client, effective_from="2026-06-01")
    assert clash.status_code == 400 and clash.json()["code"] == "fee_schedule_overlap"
    # Another way of paying may cover the same days.
    assert schedule(biz.client, method="momo").status_code == 201

    changed = biz.client.patch(
        f"/api/v1/fee-schedules/{first['id']}", {"rate_percent": "1"}, format="json"
    )
    assert changed.status_code == 400 and changed.json()["code"] == "fee_schedule_fixed"

    ended = biz.client.patch(
        f"/api/v1/fee-schedules/{first['id']}", {"effective_to": "2026-05-31"}, format="json"
    )
    assert ended.status_code == 200 and ended.json()["rate_percent"] == "2.0000"
    assert schedule(biz.client, effective_from="2026-06-01", rate_percent="1.8").status_code == 201
    with tenant_context(biz.tenant_id):
        event = AuditEvent.objects.get(action="pricing.fee_schedule_changed")
    assert event.before["effective_to"] is None and event.after["effective_to"] == "2026-05-31"


def test_only_the_owner_and_general_manager_manage_fees(biz):
    cashier = biz.add_staff("cashier")
    manager = biz.add_staff("general_manager")
    branch_manager = biz.add_staff("branch_manager", "branch", [biz.branch_id])
    assert schedule(cashier).status_code == 403
    assert branch_manager.get("/api/v1/fee-schedules").status_code == 403
    assert schedule(manager).status_code == 201


def test_a_typed_mix_gives_the_fee_and_the_price_that_keeps_the_amount(biz):
    card = schedule(biz.client, cap=None).json()  # the 2 % + 0.50 example, no cap
    resp = biz.client.post(
        "/api/v1/fee-schedules/estimate",
        {
            "amount": "100.00",
            "mix": [
                {"schedule": None, "share_percent": "50"},
                {"schedule": card["id"], "share_percent": "50"},
            ],
        },
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    body = resp.json()
    assert [line["fee"] for line in body["lines"]] == ["0.00", "2.50"]
    assert body["expected_fee"] == "1.25" and body["expected_fee_percent"] == "1.25"
    # N(G) = 0.5 G + 0.5 (0.98 G − 0.50) = 0.99 G − 0.25 → G = 100.25 / 0.99 = 101.2626… → 101.27
    assert body["price_to_keep_amount"] == "101.27"
    bad = biz.client.post(
        "/api/v1/fee-schedules/estimate",
        {"amount": "100", "mix": [{"schedule": card["id"], "share_percent": "60"}]},
        format="json",
    )
    assert bad.status_code == 400 and bad.json()["field"] == "mix"


# ---------------------------------------------------------------- what payments cost


def test_the_cost_report_uses_reported_fees_then_schedules_and_marks_estimates(shop):  # noqa: F811
    client = shop.client
    today = timezone.localdate().isoformat()
    a_sale(shop)  # cash 46.00: no schedule, no fee
    a_sale(shop, tenders=[("card", "46.00")])  # 2 % + 0.50 = 1.42
    a_sale(shop, tenders=[("card", "46.00")])
    a_sale(shop, tenders=[("momo", "46.00", "REF")])  # recorded momo, no schedule
    assert schedule(client, effective_from=today).status_code == 201
    assert (
        schedule(
            client,
            provider="fake",
            method="momo",
            rate_percent="1",
            cap=None,
            fixed="0",
            minimum="1.00",
            effective_from=today,
        ).status_code
        == 201
    )
    estimated = paid(shop, amount="46.00")  # 1 % = 0.46, raised to the minimum 1.00
    reported = paid(shop, amount="20.00")
    with tenant_context(shop.tenant_id):
        PaymentAttempt.objects.filter(pk=reported["id"]).update(provider_fee=D("0.33"))

    table = report(client, "payment-cost")
    rows = {r["way"]: r for r in table["rows"]}
    cash = rows["Cash"]
    assert cash["amount"] == "46.00" and cash["fees"] is None
    assert "no schedule entered for cash" in cash["note"]
    card = rows["Card (recorded at the till)"]
    assert card["payments"] == 2 and card["amount"] == "92.00"
    assert card["estimated"] == "2.84" and card["reported"] is None and card["fees"] == "2.84"
    assert card["share"] == "3.09 %"  # 2.84 / 92.00
    assert "Example only" in card["schedule"]
    momo = rows["Mobile money (recorded at the till)"]
    assert momo["fees"] is None and "nothing counted" in momo["note"]
    provider = rows["Mobile money through Fake provider (no real money)"]
    assert provider["payments"] == 2 and provider["amount"] == "66.00"
    assert provider["reported"] == "0.33" and provider["estimated"] == "1.00"
    assert provider["fees"] == "1.33"
    assert estimated["status"] == "succeeded"

    totals = table["totals"]
    assert totals["amount"] == "250.00" and totals["fees"] == "4.17"
    assert totals["share"] == "1.67 %"  # 4.17 / 250.00 = 1.668


def test_a_cash_schedule_counts_and_an_old_schedule_is_flagged(shop):  # noqa: F811
    today = timezone.localdate()
    a_sale(shop)
    old = (today - timedelta(days=200)).isoformat()
    assert (
        schedule(
            shop.client,
            method="cash",
            rate_percent="0",
            fixed="0.10",
            cap=None,
            effective_from=old,
            checked_on=old,
        ).status_code
        == 201
    )
    (row,) = report(shop.client, "payment-cost")["rows"]
    assert row["way"] == "Cash" and row["estimated"] == "0.10"
    assert "over 6 months ago" in row["note"]
