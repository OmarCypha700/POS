"""Step 3.3: customers and debts (doc 13 §3, §4.1, §4.3; exit criteria 2 and 4).

Everything a device did offline is recorded: an overpayment, a duplicate phone number or a
credit limit becomes a flag for a manager, never a refusal. A customer's balance always
equals the sum of their ledger.
"""

from decimal import Decimal

import pytest

from apps.customers.models import Customer, CustomerLedgerEntry
from apps.platform_core.context import tenant_context
from apps.platform_core.models import AppendOnlyError
from apps.sales.models import Sale
from apps.subscriptions.models import Entitlement

from .sync_helpers import Till, product

pytestmark = pytest.mark.django_db


@pytest.fixture
def shop(make_business):
    biz = make_business()
    milo = product(biz.client, "Milo 400g", "35.00", stock=20, branch=biz.branch_id)
    soap = product(biz.client, "Key Soap", "6.50", stock=30, branch=biz.branch_id)
    return biz, Till(biz.client, biz.register_id), milo, soap


def customer_of(event):
    return event["payload"]["customer"]["id"]


def ledger_sum(tenant_id, customer_id):
    with tenant_context(tenant_id):
        return sum(
            (e.amount for e in CustomerLedgerEntry.objects.filter(customer_id=customer_id)),
            Decimal("0"),
        )


def api_customer(biz, customer_id):
    return biz.client.get(f"/api/v1/customers/{customer_id}").json()


def test_an_offline_day_of_credit_and_payments_syncs_once_and_balances(shop):
    biz, t, milo, soap = shop
    new = t.customer("Ama Serwaa", phone="024 412 3456")
    ama = customer_of(new)
    events = [
        new,
        t.sale([(milo, 1), (soap, 1)], tenders=[("credit", "41.50")], customer_id=ama),
        t.sale([(milo, 1)], tenders=[("cash", "20.00"), ("credit", "15.00")], customer_id=ama),
        t.payment(ama, "30.00", method="cash"),
        t.payment(ama, "10.00", method="momo", reference="MP1234"),
    ]
    results = t.push(*events)["results"]
    assert [r["status"] for r in results] == ["accepted"] * 5, results
    # Every result that changed the customer says which version of them includes it, so
    # the device knows when its pulled balance already counts the entry.
    versions = [r.get("customer_version") for r in results]
    assert None not in versions, results
    assert versions == sorted(versions)

    customer = api_customer(biz, ama)
    assert customer["phone"] == "0244123456"
    assert Decimal(customer["balance"]) == Decimal("16.50")  # 41.50 + 15 - 30 - 10
    assert ledger_sum(biz.tenant_id, ama) == Decimal("16.50")

    statement = biz.client.get(f"/api/v1/customers/{ama}/statement").json()
    assert statement["entry_count"] == 4
    kinds = [(e["kind"], e["amount"], e["method"]) for e in reversed(statement["entries"])]
    assert kinds == [
        ("credit_sale", "41.5000", "credit"),
        ("credit_sale", "15.0000", "credit"),
        ("payment", "-30.0000", "cash"),
        ("payment", "-10.0000", "momo"),
    ]
    momo = statement["entries"][0]
    assert (momo["reference"], momo["verification"]) == ("MP1234", "recorded")
    assert [e["balance_after"] for e in reversed(statement["entries"])] == [
        "41.5000",
        "56.5000",
        "26.5000",
        "16.5000",
    ]

    # Sending the whole batch again changes nothing.
    again = t.push(*events)["results"]
    assert {r["status"] for r in again} == {"duplicate"}
    assert Decimal(api_customer(biz, ama)["balance"]) == Decimal("16.50")


def test_balance_always_equals_the_ledger_sum(shop):
    biz, t, milo, soap = shop
    new = t.customer("Kojo")
    kojo = customer_of(new)
    events = [new]
    for i in range(12):
        if i % 3 == 2:
            events.append(t.payment(kojo, f"{i + 1}.25"))
        else:
            events.append(
                t.sale(
                    [(soap, i % 2 + 1)],
                    tenders=[("credit", str(Decimal("6.50") * (i % 2 + 1)))],
                    customer_id=kojo,
                )
            )
    results = t.push(*events)["results"]
    assert all(r["status"].startswith("accepted") for r in results), results
    with tenant_context(biz.tenant_id):
        balance = Customer.objects.get(pk=kojo).balance
        last = CustomerLedgerEntry.objects.filter(customer_id=kojo).order_by("-seq").first()
    assert balance == ledger_sum(biz.tenant_id, kojo) == last.balance_after


def test_credit_sale_and_ledger_are_written_together_or_not_at_all(shop):
    biz, t, milo, _soap = shop
    ghost = "01a23711-0000-7000-8000-000000000000"
    result = t.push_one(t.sale([(milo, 1)], tenders=[("credit", "35.00")], customer_id=ghost))
    assert result["status"] == "rejected"
    assert result["error_code"] == "unknown_customer"
    with tenant_context(biz.tenant_id):
        assert Sale.objects.count() == 0
        assert CustomerLedgerEntry.objects.count() == 0
    stock = biz.client.get(f"/api/v1/stock-levels?branch={biz.branch_id}").json()["results"]
    assert {s["on_hand"] for s in stock if s["variant"] == milo["variant_id"]} == {"20.000"}


def test_credit_needs_a_customer(shop):
    _biz, t, milo, _soap = shop
    event = t.sale([(milo, 1)], tenders=[("credit", "35.00")])
    result = t.push_one(event)
    assert result["status"] == "rejected"
    assert result["error_code"] == "invalid_event"


def test_only_the_credit_part_is_owed(shop):
    biz, t, milo, _soap = shop
    new = t.customer("Efua")
    efua = customer_of(new)
    t.push_one(new)
    result = t.push_one(
        t.sale([(milo, 1)], tenders=[("momo", "20.00"), ("credit", "15.00")], customer_id=efua)
    )
    assert result["status"] == "accepted"
    sale = biz.client.get(f"/api/v1/sales/{result['sale_id']}").json()
    credit = next(x for x in sale["tenders"] if x["method"] == "credit")
    assert credit["verification"] == "not_applicable"
    assert Decimal(api_customer(biz, efua)["balance"]) == Decimal("15.00")


def test_a_paid_sale_can_name_a_customer_without_changing_what_they_owe(shop):
    biz, t, milo, _soap = shop
    new = t.customer("Yaw")
    yaw = customer_of(new)
    t.push_one(new)
    result = t.push_one(t.sale([(milo, 1)], tenders=[("cash", "35.00")], customer_id=yaw))
    assert result["status"] == "accepted"
    with tenant_context(biz.tenant_id):
        assert str(Sale.objects.get(pk=result["sale_id"]).customer_id) == yaw
    assert Decimal(api_customer(biz, yaw)["balance"]) == 0


def test_overpayment_is_held_for_the_customer_and_flagged(shop):
    biz, t, milo, _soap = shop
    new = t.customer("Abena")
    abena = customer_of(new)
    t.push(new, t.sale([(milo, 1)], tenders=[("credit", "35.00")], customer_id=abena))
    result = t.push_one(t.payment(abena, "50.00"))
    assert result["status"] == "accepted_with_conflict"
    assert [c["type"] for c in result["conflicts"]] == ["customer_overpaid"]
    assert Decimal(api_customer(biz, abena)["balance"]) == Decimal("-15.00")
    flag = biz.client.get("/api/v1/conflicts?status=open").json()["results"][0]
    assert flag["details"]["held_for_customer"] == "15.00"


def test_same_phone_on_two_devices_keeps_both_and_flags_a_possible_duplicate(shop):
    biz, t, _milo, _soap = shop
    first = t.push_one(t.customer("Ama Serwaa", phone="0244123456"))
    second = t.push_one(t.customer("Ama S.", phone="024-412-3456"))
    assert first["status"] == "accepted"
    assert second["status"] == "accepted_with_conflict"
    assert [c["type"] for c in second["conflicts"]] == ["possible_duplicate_customer"]
    names = sorted(c["name"] for c in biz.client.get("/api/v1/customers").json()["results"])
    assert names == ["Ama S.", "Ama Serwaa"]


def test_going_over_the_credit_limit_warns_but_never_blocks(shop):
    biz, t, milo, _soap = shop
    new = t.customer("Kwame", credit_limit="50.00")
    kwame = customer_of(new)
    results = t.push(
        new,
        t.sale([(milo, 1)], tenders=[("credit", "35.00")], customer_id=kwame),
        t.sale([(milo, 1)], tenders=[("credit", "35.00")], customer_id=kwame),
    )["results"]
    assert [r["status"] for r in results] == ["accepted", "accepted", "accepted_with_conflict"]
    assert [c["type"] for c in results[2]["conflicts"]] == ["credit_limit_exceeded"]
    assert Decimal(api_customer(biz, kwame)["balance"]) == Decimal("70.00")


def test_selling_on_credit_without_the_permission_is_kept_and_flagged(shop):
    biz, _t, milo, _soap = shop
    new = Till(biz.client, biz.register_id).customer("Esi")
    Till(biz.client, biz.register_id).push_one(new)
    accountant = biz.add_staff("accountant")  # may view customers, not sell or give credit
    t = Till(accountant, biz.register_id)
    result = t.push_one(
        t.sale([(milo, 1)], tenders=[("credit", "35.00")], customer_id=customer_of(new))
    )
    assert result["status"] == "accepted_with_conflict"
    assert {"credit_not_allowed", "permission_changed"} <= {c["type"] for c in result["conflicts"]}


def test_payments_are_exactly_once(shop):
    biz, t, milo, _soap = shop
    new = t.customer("Adwoa")
    adwoa = customer_of(new)
    t.push(new, t.sale([(milo, 1)], tenders=[("credit", "35.00")], customer_id=adwoa))
    pay = t.payment(adwoa, "10.00")
    assert t.push_one(pay)["status"] == "accepted"
    assert t.push_one(pay)["status"] == "duplicate"
    # The same payment id in a different event is an app bug: refused, kept for review.
    copy = t.payment(adwoa, "10.00", payment_id=pay["payload"]["payment"]["id"])
    result = t.push_one(copy)
    assert (result["status"], result["error_code"]) == ("rejected", "payment_id_conflict")
    assert Decimal(api_customer(biz, adwoa)["balance"]) == Decimal("25.00")


def test_payment_from_unknown_customer_is_refused(shop):
    _biz, t, _milo, _soap = shop
    result = t.push_one(t.payment("01a23711-0000-7000-8000-000000000001", "5.00"))
    assert (result["status"], result["error_code"]) == ("rejected", "unknown_customer")


def test_payment_names_who_took_it(shop):
    biz, t, _milo, _soap = shop
    new = t.customer("Akua")
    t.push_one(new)
    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    # The cashier never signed in on this device, so the claim is not believed (ADR-050).
    result = t.push_one(t.payment(customer_of(new), "5.00", recorded_by=cashier.membership_id))
    assert "seller_unverified" in {c["type"] for c in result["conflicts"]}


def test_the_ledger_cannot_be_edited(shop):
    biz, t, milo, _soap = shop
    new = t.customer("Kofi")
    t.push(new, t.sale([(milo, 1)], tenders=[("credit", "35.00")], customer_id=customer_of(new)))
    with tenant_context(biz.tenant_id):
        entry = CustomerLedgerEntry.objects.get()
        with pytest.raises(AppendOnlyError):
            entry.delete()
        with pytest.raises(AppendOnlyError):
            CustomerLedgerEntry.objects.update(amount=0)


def test_details_are_edited_online_and_stale_edits_are_refused(shop):
    biz, t, milo, _soap = shop
    new = t.customer("Ama")
    ama = customer_of(new)
    t.push_one(new)
    seen = api_customer(biz, ama)["details_version"]
    # A sale on credit changes the balance but not the details: no false conflict.
    t.push_one(t.sale([(milo, 1)], tenders=[("credit", "35.00")], customer_id=ama))
    resp = biz.client.patch(
        f"/api/v1/customers/{ama}",
        {"details_version": seen, "name": "Ama Serwaa", "credit_limit": "100.00"},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    assert (resp.json()["name"], resp.json()["credit_limit"]) == ("Ama Serwaa", "100.0000")
    stale = biz.client.patch(
        f"/api/v1/customers/{ama}", {"details_version": seen, "phone": "020"}, format="json"
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "stale_customer"
    assert api_customer(biz, ama)["phone"] is None


def test_cashier_sees_customers_but_cannot_edit_them(shop):
    biz, t, _milo, _soap = shop
    new = t.customer("Ama")
    t.push_one(new)
    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    assert cashier.get("/api/v1/customers").status_code == 200
    resp = cashier.patch(
        f"/api/v1/customers/{customer_of(new)}", {"details_version": 1, "name": "X"}, format="json"
    )
    assert resp.status_code == 403


def test_owing_filter_and_search(shop):
    biz, t, milo, _soap = shop
    a, b = t.customer("Ama", phone="0244000111"), t.customer("Kojo")
    t.push(a, b, t.sale([(milo, 1)], tenders=[("credit", "35.00")], customer_id=customer_of(a)))
    owing = biz.client.get("/api/v1/customers?owing=true").json()["results"]
    assert [c["name"] for c in owing] == ["Ama"]
    by_phone = biz.client.get("/api/v1/customers?search=000111").json()["results"]
    assert [c["name"] for c in by_phone] == ["Ama"]


def test_tills_pull_customers_with_balances_but_only_if_allowed(shop):
    biz, t, milo, _soap = shop
    new = t.customer("Ama")
    t.push(new, t.sale([(milo, 1)], tenders=[("credit", "35.00")], customer_id=customer_of(new)))
    pulled = biz.client.get("/api/v1/sync/bootstrap").json()["changes"]["customers"]
    assert [(c["name"], c["balance"]) for c in pulled] == [("Ama", "35.0000")]
    clerk = biz.add_staff("stock_clerk")
    assert clerk.get("/api/v1/sync/bootstrap").json()["changes"]["customers"] == []


def test_customers_over_the_plan_limit_are_kept_and_flagged(shop):
    biz, t, _milo, _soap = shop
    biz.set_plan("free_mobile")
    Entitlement.objects.filter(plan__code="free_mobile", key="limits.customers").update(value=1)
    assert t.push_one(t.customer("One"))["status"] == "accepted"
    second = t.push_one(t.customer("Two"))
    assert second["status"] == "accepted_with_conflict"
    assert [c["type"] for c in second["conflicts"]] == ["plan_limit_exceeded"]


def test_customer_changes_are_audited(shop):
    biz, t, milo, _soap = shop
    new = t.customer("Ama")
    ama = customer_of(new)
    t.push(new, t.sale([(milo, 1)], tenders=[("credit", "35.00")], customer_id=ama))
    t.push_one(t.payment(ama, "5.00"))
    events = biz.client.get("/api/v1/audit-events?target_type=customer").json()["results"]
    assert sorted(e["action"] for e in events) == [
        "customer.created",
        "customer.payment_recorded",
    ]
