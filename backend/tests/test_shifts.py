"""Till shifts and cash-up (step 4.1, doc 16 §3, §4.3, exit criterion 3)."""

import json
from pathlib import Path

import pytest
from django.conf import settings

from apps.audit.models import AuditEvent
from apps.cash_management import calc
from apps.cash_management.models import CashMovement, Shift
from apps.platform_core.context import tenant_context
from apps.sales.models import Sale
from apps.sync.models import ConflictRecord

from .sync_helpers import Till, product

VECTORS = json.loads(
    (Path(settings.CONTRACTS_DIR) / "test-vectors" / "shift-cash.json").read_text("utf-8")
)


@pytest.mark.parametrize("case", VECTORS["cases"], ids=[c["name"] for c in VECTORS["cases"]])
def test_expected_cash_vector(case):
    assert (
        calc.expected_cash(
            currency=case["currency"],
            opening_float=case["opening_float"],
            sales=case["sales"],
            payments=case["payments"],
            expenses=case["expenses"],
            movements=case["movements"],
            refunds=case.get("refunds", []),
        )
        == case["expected"]
    )


@pytest.mark.parametrize(
    "case", VECTORS["differences"], ids=[c["name"] for c in VECTORS["differences"]]
)
def test_difference_vector(case):
    got = calc.difference(
        currency=case["currency"], counted=case["counted"], expected=case["expected"]
    )
    assert got == case["difference"]


def _shift_day(biz):
    """One offline shift at the till, every kind of cash record in it, pushed in order as
    the device would. Returns (till, shift id, events)."""
    milo = product(biz.client, "Milo", "35.00", stock=20, branch=biz.branch_id)
    till = Till(biz.client, biz.register_id)
    opened = till.open_shift("100.00")
    shift_id = opened["payload"]["shift"]["id"]
    customer = till.customer("Ama", phone="0244000111")
    customer_id = customer["payload"]["customer"]["id"]
    events = [
        opened,
        customer,
        # Cash 50 for 35: change 15, so +35 in the drawer.
        till.sale([(milo, 1)], tenders=[("cash", "50.00")], shift_id=shift_id),
        # Split: MoMo 20 + cash 15 for 35, so +15.
        till.sale(
            [(milo, 1)], tenders=[("momo", "20.00", "MM1"), ("cash", "15.00")], shift_id=shift_id
        ),
        # Credit 35 to Ama: nothing in the drawer.
        till.sale(
            [(milo, 1)], tenders=[("credit", "35.00")], customer_id=customer_id, shift_id=shift_id
        ),
        till.payment(customer_id, "10.00", shift_id=shift_id),  # +10
        till.expense("12.00", shift_id=shift_id),  # -12
        till.cash_movement(shift_id, "pay_in", "20.00", reason="Change from the bank"),  # +20
        till.cash_movement(shift_id, "payout", "5.00", reason="Porter"),  # -5
        till.cash_movement(shift_id, "drop", "100.00", reason="To the safe"),  # -100
    ]
    return till, shift_id, events


EXPECTED = "63.00"  # 100 + 35 + 15 + 10 - 12 + 20 - 5 - 100


def test_an_offline_shift_syncs_once_and_closes_with_the_servers_expected_cash(make_business):
    biz = make_business()
    till, shift_id, events = _shift_day(biz)
    close = till.close_shift(shift_id, counted="63.00", expected=EXPECTED, note="All good")
    results = till.push(*events, close)["results"]
    assert [r["status"] for r in results] == ["accepted"] * len(results), results
    assert results[-1] == {
        **results[-1],
        "expected_cash": "63.00",
        "counted_cash": "63.00",
        "difference": "0.00",
    }
    # Pushed again (a retry): every event is a duplicate, nothing is applied twice.
    again = till.push(*events, close)["results"]
    assert {r["status"] for r in again} == {"duplicate"}

    with tenant_context(biz.tenant_id):
        shift = Shift.objects.get(pk=shift_id)
        assert shift.status == "closed"
        assert (str(shift.expected_cash), str(shift.counted_cash), str(shift.difference)) == (
            "63.0000",
            "63.0000",
            "0.0000",
        )
        assert shift.breakdown["cash_sales"] == "50.00"
        assert shift.breakdown["sales_count"] == 3
        assert Sale.objects.filter(shift_id=shift_id).count() == 3
        assert CashMovement.objects.filter(shift=shift).count() == 3
        assert not ConflictRecord.objects.exists()

    detail = biz.client.get(f"/api/v1/shifts/{shift_id}").json()
    assert detail["figures"]["expected"] == "63.00"
    assert [m["kind"] for m in detail["movements"]] == ["pay_in", "payout", "drop"]
    assert detail["close_note"] == "All good"


def test_a_short_count_is_recorded_flagged_and_audited_never_adjusted(make_business):
    biz = make_business()
    till, shift_id, events = _shift_day(biz)
    till.push(*events)
    result = till.push_one(till.close_shift(shift_id, counted="58.00", expected=EXPECTED))
    assert result["status"] == "accepted_with_conflict"
    assert result["difference"] == "-5.00"
    with tenant_context(biz.tenant_id):
        conflict = ConflictRecord.objects.get(type="cash_difference")
        assert conflict.severity == "warning"
        assert conflict.details["difference"] == "-5.00"
        event = AuditEvent.objects.get(action="shift.closed", target_id=shift_id)
        assert event.before["status"] == "open"
        assert event.after == {
            "status": "closed",
            "counted_cash": "58.00",
            "expected_cash": "63.00",
            "difference": "-5.00",
            "note": "",
        }
        assert str(Shift.objects.get(pk=shift_id).counted_cash) == "58.0000"


def test_an_over_count_is_flagged_for_information(make_business):
    biz = make_business()
    till, shift_id, events = _shift_day(biz)
    till.push(*events)
    till.push_one(till.close_shift(shift_id, counted="64.00", expected=EXPECTED))
    with tenant_context(biz.tenant_id):
        assert ConflictRecord.objects.get(type="cash_difference").severity == "info"


def test_the_till_and_server_disagreeing_on_expected_is_flagged(make_business):
    biz = make_business()
    till, shift_id, events = _shift_day(biz)
    till.push(*events)
    result = till.push_one(till.close_shift(shift_id, counted="63.00", expected="70.00"))
    assert result["expected_cash"] == "63.00"  # the server's figure is the one recorded
    assert [c["type"] for c in result["conflicts"]] == ["shift_total_mismatch"]


def test_a_shift_is_closed_once(make_business):
    biz = make_business()
    till = Till(biz.client, biz.register_id)
    opened = till.open_shift("0.00")
    shift_id = opened["payload"]["shift"]["id"]
    till.push(opened, till.close_shift(shift_id, counted="0.00", expected="0.00"))
    second = till.push_one(till.close_shift(shift_id, counted="5.00", expected="0.00"))
    assert (second["status"], second["error_code"]) == ("rejected", "shift_already_closed")


def test_a_movement_after_close_is_kept_and_flagged_and_an_unknown_shift_is_rejected(
    make_business,
):
    biz = make_business()
    till = Till(biz.client, biz.register_id)
    opened = till.open_shift("10.00")
    shift_id = opened["payload"]["shift"]["id"]
    till.push(opened, till.close_shift(shift_id, counted="10.00", expected="10.00"))
    late = till.push_one(till.cash_movement(shift_id, "payout", "2.00"))
    assert late["status"] == "accepted_with_conflict"
    assert late["conflicts"][0]["type"] == "shift_already_closed"
    unknown = till.push_one(
        till.cash_movement("01a23900-0000-7000-8000-000000000000", "drop", "2.00")
    )
    assert (unknown["status"], unknown["error_code"]) == ("rejected", "unknown_shift")


def test_two_open_shifts_on_one_till_are_both_kept_and_flagged(make_business):
    biz = make_business()
    till = Till(biz.client, biz.register_id)
    assert till.push_one(till.open_shift("10.00"))["status"] == "accepted"
    second = till.push_one(till.open_shift("20.00"))
    assert second["status"] == "accepted_with_conflict"
    assert second["conflicts"][0]["type"] == "shift_overlap"


def test_a_sale_naming_a_shift_the_server_does_not_have_is_kept_without_it(make_business):
    biz = make_business()
    milo = product(biz.client, "Milo", "35.00", stock=10, branch=biz.branch_id)
    till = Till(biz.client, biz.register_id)
    result = till.push_one(
        till.sale(
            [(milo, 1)],
            tenders=[("cash", "35.00")],
            shift_id="01a23900-0000-7000-8000-0000000000aa",
        )
    )
    assert result["status"] == "accepted_with_conflict"
    assert result["conflicts"][0]["type"] == "unknown_shift"
    with tenant_context(biz.tenant_id):
        assert Sale.objects.get(pk=result["sale_id"]).shift_id is None


def test_a_shift_from_another_device_is_not_linked(make_business):
    biz = make_business()
    till = Till(biz.client, biz.register_id)
    opened = till.open_shift("10.00")
    till.push_one(opened)
    other_device = biz.add_staff("general_manager")
    other_till = Till(other_device, biz.register_id)
    result = other_till.push_one(
        other_till.expense("5.00", shift_id=opened["payload"]["shift"]["id"])
    )
    assert result["conflicts"][0]["type"] == "unknown_shift"


def test_older_events_without_a_shift_are_still_accepted(make_business):
    biz = make_business()
    milo = product(biz.client, "Milo", "35.00", stock=10, branch=biz.branch_id)
    till = Till(biz.client, biz.register_id)
    assert (
        till.push_one(till.sale([(milo, 1)], tenders=[("cash", "35.00")]))["status"] == "accepted"
    )
    assert till.push_one(till.expense("3.00"))["status"] == "accepted"


def test_the_float_cannot_be_negative_and_currency_must_match(make_business):
    biz = make_business()
    till = Till(biz.client, biz.register_id)
    bad = till.open_shift("-1.00")
    assert till.push_one(bad)["error_code"] == "invalid_event"  # the schema refuses it
    till.currency = "USD"
    assert till.push_one(till.open_shift("1.00"))["error_code"] == "currency_mismatch"


def test_a_cashier_records_shifts_but_only_managers_see_them(make_business):
    biz = make_business()
    cashier = biz.add_staff("cashier", scope_type="register", scope_ids=[biz.register_id])
    till = Till(cashier, biz.register_id)
    opened = till.open_shift("50.00")
    assert till.push_one(opened)["status"] == "accepted"  # no permission flag
    assert cashier.get("/api/v1/shifts").status_code == 403
    listed = biz.client.get("/api/v1/shifts").json()["results"]
    assert [s["id"] for s in listed] == [opened["payload"]["shift"]["id"]]
    assert listed[0]["opening_float"] == "50.0000"
    assert listed[0]["opened_by_name"] is not None


def test_someone_without_the_shift_permission_is_flagged_not_refused(make_business):
    biz = make_business()
    clerk = biz.add_staff("stock_clerk")
    till = Till(clerk, biz.register_id)
    result = till.push_one(till.open_shift("5.00"))
    assert result["status"] == "accepted_with_conflict"
    assert result["conflicts"][0]["type"] == "permission_changed"


def test_branch_managers_see_only_their_branches_shifts(make_business):
    biz = make_business()
    till = Till(biz.client, biz.register_id)
    opened = till.open_shift("5.00")
    till.push_one(opened)
    other_branch = biz.client.post(
        "/api/v1/branches", {"code": "KSI", "name": "Kumasi"}, format="json"
    ).json()
    manager = biz.add_staff("branch_manager", scope_type="branch", scope_ids=[other_branch["id"]])
    assert manager.get("/api/v1/shifts").json()["results"] == []
    shift_id = opened["payload"]["shift"]["id"]
    assert manager.get(f"/api/v1/shifts/{shift_id}").status_code == 404


def test_shifts_follow_the_plan_until_the_owner_chooses(make_business):
    biz = make_business(plan="free_mobile")
    me = biz.client.get("/api/v1/auth/me").json()
    assert me["organisation"]["shifts_on"] is False
    biz.set_plan("business")
    assert biz.client.get("/api/v1/auth/me").json()["organisation"]["shifts_on"] is True
    changed = biz.client.patch("/api/v1/organisation", {"use_shifts": False}, format="json")
    assert changed.status_code == 200, changed.json()
    assert (changed.json()["use_shifts"], changed.json()["shifts_on"]) == (False, False)
    assert biz.client.get("/api/v1/auth/me").json()["organisation"]["shifts_on"] is False
    with tenant_context(biz.tenant_id):
        event = AuditEvent.objects.filter(action="organisation.updated").latest("seq")
        assert event.after["use_shifts"] is False


def test_cash_sales_need_a_shift_is_on_until_the_owner_turns_it_off(make_business):
    biz = make_business(plan="business")
    me = biz.client.get("/api/v1/auth/me").json()
    assert me["organisation"]["require_shift_for_cash"] is True
    changed = biz.client.patch(
        "/api/v1/organisation", {"require_shift_for_cash": False}, format="json"
    )
    assert changed.status_code == 200, changed.json()
    assert changed.json()["require_shift_for_cash"] is False
    assert (
        biz.client.get("/api/v1/auth/me").json()["organisation"]["require_shift_for_cash"] is False
    )
