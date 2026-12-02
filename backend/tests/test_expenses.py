"""Step 3.4: expenses (doc 13 §3, D9; exit criterion 2).

An expense recorded on a device, possibly offline, is recorded on the server exactly once
and never edited. An unknown category or a missing permission is a flag for a manager,
never a refusal.
"""

from datetime import UTC, datetime, timedelta

import pytest

from apps.audit.models import AuditEvent
from apps.expenses.models import Expense
from apps.platform_core.context import tenant_context
from apps.platform_core.models import AppendOnlyError

from .sync_helpers import Till

pytestmark = pytest.mark.django_db


@pytest.fixture
def shop(make_business):
    biz = make_business()
    return biz, Till(biz.client, biz.register_id)


def categories(biz):
    return {
        c["name"]: c["id"] for c in biz.client.get("/api/v1/expense-categories").json()["results"]
    }


def expense_id(event):
    return event["payload"]["expense"]["id"]


def test_a_new_business_starts_with_everyday_categories(shop):
    biz, _t = shop
    assert list(categories(biz)) == [
        "Transport",
        "Utilities",
        "Rent",
        "Shop supplies",
        "Wages",
        "Other",
    ]


def test_an_offline_day_of_expenses_syncs_once(shop):
    biz, t = shop
    cats = categories(biz)
    events = [
        t.expense("15.00", category_id=cats["Transport"], note="Trotro to the market"),
        t.expense("120.00", method="momo", category_id=cats["Utilities"], reference="ECG-778"),
        t.expense("8.50"),
    ]
    results = t.push(*events)["results"]
    assert [r["status"] for r in results] == ["accepted"] * 3, results
    assert [r["expense_id"] for r in results] == [expense_id(e) for e in events]
    # Sent again (lost response): nothing is recorded twice.
    again = t.push(*events)["results"]
    assert [r["status"] for r in again] == ["duplicate"] * 3
    listed = biz.client.get("/api/v1/expenses").json()["results"]
    assert len(listed) == 3
    momo = next(e for e in listed if e["method"] == "momo")
    assert (momo["verification"], momo["reference"], momo["category_name"]) == (
        "recorded",
        "ECG-778",
        "Utilities",
    )
    cash = next(e for e in listed if e["note"] == "Trotro to the market")
    assert (cash["verification"], cash["amount"], cash["branch"]) == (
        "not_required",
        "15.0000",
        biz.branch_id,
    )
    totals = biz.client.get("/api/v1/expenses/totals").json()
    assert totals == {
        "count": 3,
        "total": "143.50",
        "by_method": {"cash": "23.50", "momo": "120.00"},
    }


def test_filters_by_time_category_and_method(shop):
    biz, t = shop
    cats = categories(biz)
    yesterday = datetime.now(UTC) - timedelta(days=1)
    t.push(
        t.expense("10.00", category_id=cats["Rent"], created_at=yesterday),
        t.expense("5.00"),
        t.expense("7.00", method="card", category_id=cats["Rent"]),
    )
    start = (datetime.now(UTC) - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    today = biz.client.get("/api/v1/expenses/totals", {"from": start}).json()
    assert (today["count"], today["total"]) == (2, "12.00")
    rent = biz.client.get("/api/v1/expenses", {"category": cats["Rent"]}).json()["results"]
    assert sorted(e["amount"] for e in rent) == ["10.0000", "7.0000"]
    none = biz.client.get("/api/v1/expenses", {"category": "none"}).json()["results"]
    assert [e["amount"] for e in none] == ["5.0000"]
    card = biz.client.get("/api/v1/expenses", {"method": "card"}).json()["results"]
    assert [e["amount"] for e in card] == ["7.0000"]
    bad = biz.client.get("/api/v1/expenses", {"from": "yesterday"})
    assert bad.status_code == 400


def test_unknown_category_is_kept_without_it_and_flagged(shop):
    biz, t = shop
    result = t.push_one(t.expense("9.00", category_id="01a23711-0000-7000-8000-000000000009"))
    assert result["status"] == "accepted_with_conflict"
    assert [c["type"] for c in result["conflicts"]] == ["unknown_expense_category"]
    [listed] = biz.client.get("/api/v1/expenses").json()["results"]
    assert listed["category"] is None


def test_archived_category_chosen_offline_is_kept(shop):
    biz, t = shop
    rent = categories(biz)["Rent"]
    biz.client.patch(f"/api/v1/expense-categories/{rent}", {"is_active": False}, format="json")
    assert t.push_one(t.expense("300.00", category_id=rent))["status"] == "accepted"


def test_expense_without_permission_is_kept_and_flagged(shop):
    biz, _t = shop
    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    t = Till(cashier, biz.register_id)
    result = t.push_one(t.expense("4.00"))
    assert result["status"] == "accepted_with_conflict"
    assert "permission_changed" in {c["type"] for c in result["conflicts"]}
    assert biz.client.get("/api/v1/expenses/totals").json()["count"] == 1


def test_who_recorded_it_is_shown(shop):
    biz, t = shop
    t.push_one(t.expense("4.00"))
    [listed] = biz.client.get("/api/v1/expenses").json()["results"]
    assert listed["membership"] == t.member_id()
    assert listed["recorded_by"]


def test_contradictory_events_are_refused_and_kept_for_review(shop):
    _biz, t = shop
    first = t.expense("4.00")
    t.push_one(first)
    copy = t.expense("6.00", expense_id=expense_id(first))
    result = t.push_one(copy)
    assert (result["status"], result["error_code"]) == ("rejected", "expense_id_conflict")
    wrong = t.expense("4.00")
    wrong["payload"]["expense"]["currency"] = "USD"
    result = t.push_one(wrong)
    assert (result["status"], result["error_code"]) == ("rejected", "currency_mismatch")


def test_an_expense_id_used_by_another_business_is_refused(make_business):
    a, b = make_business("A"), make_business("B")
    ta, tb = Till(a.client, a.register_id), Till(b.client, b.register_id)
    first = ta.expense("4.00")
    ta.push_one(first)
    result = tb.push_one(tb.expense("4.00", expense_id=expense_id(first)))
    assert (result["status"], result["error_code"]) == ("rejected", "expense_id_conflict")


def test_expenses_cannot_be_edited(shop):
    biz, t = shop
    t.push_one(t.expense("4.00"))
    with tenant_context(biz.tenant_id):
        expense = Expense.objects.get()
        with pytest.raises(AppendOnlyError):
            expense.delete()
        with pytest.raises(AppendOnlyError):
            Expense.objects.update(amount=0)


def test_categories_are_managed_online_by_managers(shop):
    biz, _t = shop
    created = biz.client.post("/api/v1/expense-categories", {"name": " Fuel  "}, format="json")
    assert created.status_code == 201, created.json()
    assert created.json()["name"] == "Fuel"
    duplicate = biz.client.post("/api/v1/expense-categories", {"name": "fuel"}, format="json")
    assert (duplicate.status_code, duplicate.json()["code"]) == (409, "duplicate_category")
    supervisor = biz.add_staff("supervisor", "branch", [biz.branch_id])
    assert supervisor.get("/api/v1/expense-categories").status_code == 200
    denied = supervisor.post("/api/v1/expense-categories", {"name": "Snacks"}, format="json")
    assert denied.status_code == 403
    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    assert cashier.get("/api/v1/expenses").status_code == 403


def test_branch_scoped_staff_see_only_their_branches(shop):
    biz, t = shop
    t.push_one(t.expense("4.00"))
    other = biz.client.post(
        "/api/v1/branches", {"code": "KSI", "name": "Kumasi"}, format="json"
    ).json()
    manager = biz.add_staff("branch_manager", "branch", [other["id"]])
    assert manager.get("/api/v1/expenses").json()["results"] == []
    assert manager.get("/api/v1/expenses/totals").json()["count"] == 0


def test_devices_pull_expense_categories(shop):
    biz, _t = shop
    pulled = biz.client.get("/api/v1/sync/bootstrap").json()["changes"]["expense_categories"]
    assert [c["name"] for c in pulled][:2] == ["Transport", "Utilities"]


def test_expenses_and_categories_are_audited(shop):
    biz, t = shop
    event = t.expense("15.00", note="Trotro")
    t.push_one(event)
    with tenant_context(biz.tenant_id):
        audit = AuditEvent.objects.get(action="expense.recorded")
        assert str(audit.target_id) == expense_id(event)
        assert audit.after["amount"] == "15.00"
        assert AuditEvent.objects.filter(action="expense_category.created").count() == 6
