"""Step 4.10 review (exit criterion 9): every kind of till event checks the sender's
permissions. Someone who lost a permission while offline still has what they did recorded
(it happened), flagged `permission_changed` for a manager; nothing is refused or lost.
A new event type fails here until it is added."""

import pytest

from apps.platform_core.context import tenant_context
from apps.sync.models import ConflictRecord
from apps.sync.services import HANDLERS

from .sync_helpers import Till, product

pytestmark = pytest.mark.django_db


def test_every_event_type_flags_a_sender_without_the_permission(make_business):
    biz = make_business()
    milo = product(biz.client, "Milo", "35.00", stock=20, branch=biz.branch_id)
    owner_till = Till(biz.client, biz.register_id)
    sale = owner_till.sale([(milo, 2)])
    customer = owner_till.customer("Ama")
    customer_id = customer["payload"]["customer"]["id"]
    credit = owner_till.sale([(milo, 1)], tenders=[("credit", "35.00")], customer_id=customer_id)
    for event in (sale, customer, credit):
        assert owner_till.push_one(event)["status"].startswith("accepted")

    # A stock clerk sells, takes money, opens the till and refunds: none of it is theirs to do.
    clerk = biz.add_staff("stock_clerk", "branch", [biz.branch_id], name="Akosua Clerk")
    till = Till(clerk, biz.register_id)
    opened = till.open_shift("100.00")
    shift_id = opened["payload"]["shift"]["id"]
    events = {
        "shift.opened": opened,
        "sale.completed": till.sale([(milo, 1)], shift_id=shift_id),
        "customer.created": till.customer("Kwame"),
        "customer.payment_recorded": till.payment(customer_id, "5.00", method="cash"),
        "expense.recorded": till.expense("5.00"),
        "cash.movement_recorded": till.cash_movement(shift_id, "payout", "5.00", reason="Porter"),
        "sale.returned": till.return_items(sale, [(0, 1)], shift_id=shift_id),
        "sale.voided": till.void(credit, refunds=[("credit", "35.00")], shift_id=shift_id),
        "drawer.opened": till.drawer_opened("no_sale", shift_id=shift_id, note="Change"),
        "shift.closed": till.close_shift(shift_id, counted="0.00", expected="0.00"),
    }
    assert set(events) == set(HANDLERS), "Add the new event type to this test"

    for event_type, event in events.items():
        result = till.push_one(event)
        assert result["status"].startswith("accepted"), (event_type, result)
    with tenant_context(biz.tenant_id):
        flagged = {
            c.details.get("action")
            for c in ConflictRecord.objects.filter(type="permission_changed")
        }
    assert flagged >= set(HANDLERS), set(HANDLERS) - flagged
