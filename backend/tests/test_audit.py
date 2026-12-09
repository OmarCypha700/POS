"""M1 criterion 4: audited changes, append-only storage and an intact hash chain."""

import pytest
from django.db import DatabaseError, connection

from apps.audit.models import AppendOnlyError, AuditEvent
from apps.audit.services import verify_chain
from apps.platform_core.context import tenant_context

pytestmark = pytest.mark.django_db


def _actions(biz):
    return [
        e["action"] for e in biz.client.get("/api/v1/audit-events?page_size=200").json()["results"]
    ]


def test_signup_is_fully_audited(make_business):
    biz = make_business()
    actions = _actions(biz)
    for expected in (
        "organisation.created",
        "membership.created",
        "tenant.created",
        "role.assigned",
        "branch.created",
        "register.created",
        "device.registered",
    ):
        assert expected in actions


def test_every_administrative_change_writes_an_audit_event(make_business):
    biz = make_business()
    c = biz.client
    assert (
        c.patch("/api/v1/organisation", {"trading_name": "Ama's Shop"}, format="json").status_code
        == 200
    )
    branch = c.post("/api/v1/branches", {"code": "B2", "name": "Kumasi"}, format="json").json()
    assert (
        c.patch(
            f"/api/v1/branches/{branch['id']}", {"name": "Kumasi Central"}, format="json"
        ).status_code
        == 200
    )
    reg = c.post(
        "/api/v1/registers", {"branch": branch["id"], "code": "R1", "name": "Till"}, format="json"
    ).json()
    assert (
        c.patch(f"/api/v1/registers/{reg['id']}", {"name": "Till A"}, format="json").status_code
        == 200
    )
    role = c.post(
        "/api/v1/roles",
        {"name": "Viewer", "permissions": ["organisations.branch.view"]},
        format="json",
    ).json()
    assert (
        c.patch(
            f"/api/v1/roles/{role['id']}", {"description": "Read only"}, format="json"
        ).status_code
        == 200
    )
    member = biz.add_staff("cashier", "business")
    assert (
        c.patch(
            f"/api/v1/members/{member.membership_id}", {"status": "suspended"}, format="json"
        ).status_code
        == 200
    )

    actions = _actions(biz)
    for expected in (
        "organisation.updated",
        "branch.created",
        "branch.updated",
        "register.created",
        "register.updated",
        "role.created",
        "role.updated",
        "membership.created",
        "role.assigned",
        "membership.updated",
    ):
        assert expected in actions, expected

    events = c.get("/api/v1/audit-events?action=branch.updated").json()["results"]
    assert events[0]["before"]["name"] == "Kumasi"
    assert events[0]["after"]["name"] == "Kumasi Central"
    assert events[0]["actor_membership_id"] == biz.membership_id
    assert events[0]["correlation_id"]


def test_failed_change_leaves_no_audit_event(make_business):
    biz = make_business()
    before = len(_actions(biz))
    resp = biz.client.post("/api/v1/branches", {"code": "MAIN", "name": "Duplicate"}, format="json")
    assert resp.status_code == 409
    assert len(_actions(biz)) == before


def test_audit_rows_cannot_be_updated_or_deleted_through_the_orm(make_business):
    biz = make_business()
    with tenant_context(biz.tenant_id):
        event = AuditEvent.objects.order_by("seq").first()
        event.reason = "tampered"
        with pytest.raises(AppendOnlyError):
            event.save()
        with pytest.raises(AppendOnlyError):
            event.delete()
        with pytest.raises(AppendOnlyError):
            AuditEvent.objects.filter(pk=event.pk).update(reason="x")
        with pytest.raises(AppendOnlyError):
            AuditEvent.objects.all().delete()


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE audit_auditevent SET reason = 'tampered'",
        "DELETE FROM audit_auditevent",
    ],
)
def test_audit_rows_cannot_be_changed_with_raw_sql(make_business, sql):
    biz = make_business()
    # In the business's scope, so row-level security shows the rows and the trigger fires.
    with tenant_context(biz.tenant_id), pytest.raises(DatabaseError), connection.cursor() as cursor:
        cursor.execute(sql)


def test_hash_chain_is_intact_and_sequential(make_business):
    biz = make_business()
    biz.client.post("/api/v1/branches", {"code": "B2", "name": "Second"}, format="json")
    ok, bad = verify_chain(biz.tenant_id)
    assert ok and bad is None
    with tenant_context(biz.tenant_id):
        seqs = list(AuditEvent.objects.order_by("seq").values_list("seq", flat=True))
    assert seqs == list(range(1, len(seqs) + 1))


def test_hash_chain_detects_tampering(make_business, monkeypatch):
    """The database blocks edits, so simulate a tampered row as read back by the verifier."""
    biz = make_business()
    original_iterator = AuditEvent.all_tenants.get_queryset().__class__.iterator

    def tampered(self, *args, **kwargs):
        for event in original_iterator(self, *args, **kwargs):
            if event.seq == 2:
                event.after = {"tampered": True}
            yield event

    monkeypatch.setattr(AuditEvent.all_tenants.get_queryset().__class__, "iterator", tampered)
    ok, bad = verify_chain(biz.tenant_id)
    assert not ok and bad == 2


def test_each_tenant_has_its_own_chain(make_business):
    a, b = make_business(), make_business()
    assert verify_chain(a.tenant_id) == (True, None)
    assert verify_chain(b.tenant_id) == (True, None)
    a_ids = {e["id"] for e in a.client.get("/api/v1/audit-events").json()["results"]}
    b_ids = {e["id"] for e in b.client.get("/api/v1/audit-events").json()["results"]}
    assert not a_ids & b_ids
