"""Cash drawer openings and the label printer test page (step 7.5, doc 22 §5.7, exit
criterion 8: every cash drawer opening is in the audit log)."""

import uuid

import pytest
from django.db import connection
from django.db.utils import DatabaseError

from apps.audit.models import AuditEvent
from apps.cash_management.models import DrawerOpening
from apps.platform_core.context import tenant_context
from apps.sync.models import ConflictRecord

from .sync_helpers import Till, product

pytestmark = pytest.mark.django_db


def _flags(biz, member_id):
    with tenant_context(biz.tenant_id):
        return list(
            ConflictRecord.objects.filter(
                type="permission_changed", details__membership_id=str(member_id)
            ).values_list("details__action", flat=True)
        )


def test_every_opening_is_kept_and_audited(make_business):
    biz = make_business()
    milo = product(biz.client, "Milo", "35.00", stock=10, branch=biz.branch_id)
    till = Till(biz.client, biz.register_id)
    opened = till.open_shift("100.00")
    shift_id = opened["payload"]["shift"]["id"]
    sale = till.sale([(milo, 1)], shift_id=shift_id)
    sale_id = sale["payload"]["sale"]["id"]
    with_sale = till.drawer_opened("cash_sale", shift_id=shift_id, sale_id=sale_id)
    no_sale = till.drawer_opened("no_sale", shift_id=shift_id, note="  Change for a customer ")
    results = till.push(opened, sale, with_sale, no_sale)["results"]
    assert [r["status"] for r in results] == ["accepted"] * 4, results
    assert results[3]["opening_id"] == no_sale["payload"]["opening"]["id"]

    with tenant_context(biz.tenant_id):
        rows = {o.reason: o for o in DrawerOpening.objects.all()}
        assert rows["cash_sale"].sale_id == uuid.UUID(sale_id)
        assert str(rows["no_sale"].shift_id) == shift_id
        assert rows["no_sale"].note == "Change for a customer"
        assert str(rows["no_sale"].register_id) == biz.register_id
        audits = AuditEvent.objects.filter(action="drawer.opened").order_by("occurred_at")
        assert [a.after["reason"] for a in audits] == ["cash_sale", "no_sale"]
        assert all(str(a.target_id) == biz.register_id for a in audits)
        assert audits[1].after["note"] == "Change for a customer"

    # The shift shows its openings to a manager.
    detail = biz.client.get(f"/api/v1/shifts/{shift_id}").json()
    assert [
        o["reason"] for o in sorted(detail["drawer_openings"], key=lambda o: o["occurred_at"])
    ] == [
        "cash_sale",
        "no_sale",
    ]
    # The audit log says it in words.
    log = biz.client.get("/api/v1/audit-events", {"action": "drawer.opened"}).json()
    sentences = [e["sentence"] for e in log["results"]]
    assert any("opened the cash drawer" in s and "no sale" in s for s in sentences), sentences

    # Sent twice (a retry): recorded once.
    again = till.push_one(no_sale)
    assert again["status"] == "duplicate", again
    with tenant_context(biz.tenant_id):
        assert DrawerOpening.objects.count() == 2


def test_openings_cannot_be_changed_or_deleted(make_business):
    biz = make_business()
    till = Till(biz.client, biz.register_id)
    assert till.push_one(till.drawer_opened("no_sale"))["status"] == "accepted"
    with tenant_context(biz.tenant_id):
        opening = DrawerOpening.objects.get()
    for sql in (
        "UPDATE cash_management_draweropening SET note = 'x' WHERE id = %s",
        "DELETE FROM cash_management_draweropening WHERE id = %s",
    ):
        with (
            tenant_context(biz.tenant_id),
            pytest.raises(DatabaseError),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                sql, [opening.id.hex if connection.vendor == "sqlite" else str(opening.id)]
            )


def test_a_cashier_opening_without_a_sale_is_kept_and_flagged(make_business):
    biz = make_business()
    cashier = biz.add_staff("cashier")
    till = Till(cashier, biz.register_id)
    with_sale = till.drawer_opened("cash_sale")
    no_sale = till.drawer_opened("no_sale", note="no reason")
    statuses = [r["status"] for r in till.push(with_sale, no_sale)["results"]]
    assert statuses == ["accepted", "accepted_with_conflict"], statuses
    with tenant_context(biz.tenant_id):
        assert DrawerOpening.objects.count() == 2
    # Selling covers a cash-sale opening; a no-sale opening needs the drawer permission.
    assert _flags(biz, cashier.membership_id) == ["drawer.opened"]

    supervisor = biz.add_staff("supervisor")
    sup_till = Till(supervisor, biz.register_id)
    assert sup_till.push_one(sup_till.drawer_opened("no_sale"))["status"] == "accepted"
    assert _flags(biz, supervisor.membership_id) == []


def test_bad_openings_are_rejected(make_business):
    biz = make_business()
    till = Till(biz.client, biz.register_id)
    unknown_till = till.drawer_opened("no_sale")
    unknown_till["payload"]["opening"]["register_id"] = str(uuid.uuid4())
    result = till.push_one(unknown_till)
    assert (result["status"], result["error_code"]) == ("rejected", "unknown_register")
    bad_reason = till.drawer_opened("no_sale")
    bad_reason["payload"]["opening"]["reason"] = "because"
    assert till.push_one(bad_reason)["status"] == "rejected"
    # A shift the server doesn't know: kept, not linked, and a manager is told.
    stray = till.drawer_opened("no_sale", shift_id=uuid.uuid4())
    result = till.push_one(stray)
    assert result["status"].startswith("accepted"), result
    with tenant_context(biz.tenant_id):
        assert DrawerOpening.objects.get().shift_id is None


def test_another_business_cannot_see_the_openings(make_business):
    biz = make_business()
    other = make_business()
    till = Till(biz.client, biz.register_id)
    opened = till.open_shift("10.00")
    shift_id = opened["payload"]["shift"]["id"]
    till.push(opened, till.drawer_opened("no_sale", shift_id=shift_id))
    assert other.client.get(f"/api/v1/shifts/{shift_id}").status_code == 404
    with tenant_context(other.tenant_id):
        assert DrawerOpening.objects.count() == 0


def test_a_sale_this_business_does_not_have_is_not_linked(make_business):
    """Step 7.7: the till's sale id is a claim. Another business's sale, or one the server
    never got, is not linked to the opening; the opening itself is kept and audited."""
    biz = make_business()
    other = make_business()
    other_till = Till(other.client, other.register_id)
    milo_elsewhere = product(other.client, "Milo", "35.00")
    theirs = other_till.push_one(other_till.sale([(milo_elsewhere, 1)]))["sale_id"]
    till = Till(biz.client, biz.register_id)
    for claimed in (theirs, str(uuid.uuid4())):
        result = till.push_one(till.drawer_opened("cash_sale", sale_id=claimed))
        assert result["status"].startswith("accepted"), result
    with tenant_context(biz.tenant_id):
        assert list(DrawerOpening.objects.values_list("sale_id", flat=True)) == [None, None]
        audits = AuditEvent.objects.filter(action="drawer.opened")
        assert [a.after.get("sale_not_found") for a in audits] == [True, True]
        assert all("sale_id" not in a.after for a in audits)


# ---------------------------------------------------------------- label printer test page


def _template(biz, name):
    templates = biz.client.get("/api/v1/label-templates").json()
    rows = templates["results"] if isinstance(templates, dict) else templates
    return next(t for t in rows if name in t["name"])


def test_the_label_test_page_has_every_barcode_type_that_fits(make_business):
    biz = make_business()
    sheet = _template(biz, "A4")
    resp = biz.client.get(f"/api/v1/label-templates/{sheet['id']}/test-page")
    assert resp.status_code == 200, resp.content[:200]
    assert resp["Content-Type"] == "application/pdf"
    assert resp.content.startswith(b"%PDF")
    assert resp["X-Left-Out"] == ""

    small = _template(biz, "40 × 25")
    resp = biz.client.get(f"/api/v1/label-templates/{small['id']}/test-page")
    assert resp.status_code == 200
    left_out = [n for n in resp["X-Left-Out"].split(", ") if n]
    assert set(left_out) <= {"EAN-13", "EAN-8", "UPC-A", "Code 128", "QR"}
    assert len(left_out) < 5


def test_the_label_test_page_needs_label_printing(make_business):
    biz = make_business()
    sheet = _template(biz, "A4")
    cashier = biz.add_staff("cashier")
    assert cashier.get(f"/api/v1/label-templates/{sheet['id']}/test-page").status_code == 403
    other = make_business()
    assert other.client.get(f"/api/v1/label-templates/{sheet['id']}/test-page").status_code == 404
