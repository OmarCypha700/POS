"""Step 5.3 (doc 19 §5.5): the audit viewer. Every action code recorded anywhere has a plain
sentence; events carry names, not ids, and what changed in words; filters by date, person,
branch, kind of action and record; branch-limited viewers see only their branches (D-P4)."""

import ast
import pathlib
import re
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.audit import sentences
from apps.audit.models import AuditEvent

pytestmark = pytest.mark.django_db

APPS = pathlib.Path(__file__).resolve().parent.parent / "apps"

# Calls whose action code is worked out when it runs, and every code each can give. A new
# such call fails `test_every_action_code_has_a_sentence` until it is listed here.
DYNAMIC = {
    (
        "migration/arrival.py",
        "'business.arrived' if first_time else 'business.first_password_replaced'",
    ): {"business.arrived", "business.first_password_replaced"},
    ("approvals/services.py", "f'approval.{decision}'"): {"approval.approved", "approval.declined"},
    ("approvals/services.py", "'manager_pin.changed' if changed else 'manager_pin.set'"): {
        "manager_pin.changed",
        "manager_pin.set",
    },
    (
        "sales/services.py",
        "f'sale.{('voided' if kind == SaleReversal.Kind.VOID else 'returned')}'",
    ): {
        "sale.voided",
        "sale.returned",
    },
    ("sync/services.py", "f'conflict.{status}'"): {"conflict.resolved", "conflict.dismissed"},
    # payments._record(action, ...): what happened to a provider payment (step 6.1).
    ("payments/services.py", "action"): {
        "payments.requested",
        "payments.succeeded",
        "payments.failed",
        "payments.cancelled",
        "payments.mismatch",
        "payments.expired",
        # payments._record_refund(action, ...): refunds through the provider (step 6.4).
        "payments.refund_requested",
        "payments.refund_approved",
        "payments.refund_cancelled",
        "payments.refund_sent",
        "payments.refund_needs_attention",
        "payments.refunded",
        "payments.refund_failed",
    },
    # purchasing._set_status(action=...): the codes its callers pass are collected below.
    ("purchasing/services.py", "action"): set(),
}


def recorded_codes():
    """Every action code the code base can record: the `action=` of each `audit.record(...)`
    call, and of each call to purchasing's `_set_status`, which records for its callers."""
    codes, unknown = set(), []
    for path in sorted(APPS.rglob("*.py")):
        if "tests" in path.parts or "migrations" in path.parts:
            continue
        rel = path.relative_to(APPS).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            is_record = (
                isinstance(func, ast.Attribute)
                and func.attr == "record"
                and isinstance(func.value, ast.Name)
                and func.value.id == "audit"
            )
            is_status = isinstance(func, ast.Name) and func.id == "_set_status"
            if not (is_record or is_status):
                continue
            for kw in node.keywords:
                if kw.arg != "action":
                    continue
                if isinstance(kw.value, ast.Constant):
                    codes.add(kw.value.value)
                elif isinstance(kw.value, ast.JoinedStr) and is_status:
                    # f"purchase_order.{status}" with the statuses goods receiving sets
                    codes |= {"purchase_order.received", "purchase_order.partly_received"}
                else:
                    key = (rel, ast.unparse(kw.value))
                    if key in DYNAMIC:
                        codes |= DYNAMIC[key]
                    else:
                        unknown.append(key)
    return codes, unknown


def test_every_action_code_has_a_sentence():
    codes, unknown = recorded_codes()
    assert not unknown, f"Action codes worked out at run time; list them in DYNAMIC: {unknown}"
    assert len(codes) > 70
    assert codes - set(sentences.ACTIONS) == set(), "Add a sentence in apps/audit/sentences.py"
    assert set(sentences.ACTIONS) - codes == set(), "A sentence for a code nothing records"
    assert {area for area, _ in sentences.ACTIONS.values()} == set(sentences.AREAS)


class _Names:
    found = {}
    context = {"currency": "GHS"}

    def get(self, kind, value):
        return None

    def target(self, event):
        return None


@pytest.mark.parametrize("code", sorted(sentences.ACTIONS))
def test_each_sentence_reads_with_or_without_details(code):
    for before, after in ((None, None), ({}, {})):
        event = AuditEvent(
            action=code,
            target_type="sale",
            target_id=str(uuid.uuid4()),
            actor_membership_id=uuid.uuid4(),
            before=before,
            after=after,
        )
        text = sentences.sentence(event, _Names())
        assert text and text[0].isupper() and text.endswith("."), text
        assert not re.search(r"[{}\[\]]", text), text
        assert "None" not in text, text


def test_events_read_as_sentences_with_names_and_changes(make_business):
    biz = make_business()
    branch_id = biz.branch_id
    assert (
        biz.client.patch(
            f"/api/v1/branches/{branch_id}", {"name": "Accra"}, format="json"
        ).status_code
        == 200
    )
    event = biz.client.get("/api/v1/audit-events?action=branch.updated").json()["results"][0]
    owner = event["actor_name"]
    assert owner and event["sentence"] == f"{owner} changed the branch Accra."
    assert event["area"] == "business"
    assert event["branch_name"] == "Accra"
    assert event["target_name"] == "Accra"
    assert {"field": "name", "label": "Name", "before": "Main branch", "after": "Accra"} in event[
        "changes"
    ]
    one = biz.client.get(f"/api/v1/audit-events/{event['id']}").json()
    assert one["sentence"] == event["sentence"]


def test_filters_by_kind_person_branch_record_and_date(make_business):
    biz = make_business()
    c = biz.client
    second = c.post("/api/v1/branches", {"code": "B2", "name": "Kumasi"}, format="json").json()
    supervisor = biz.add_staff("supervisor", "branch", [biz.branch_id], name="Esi Supervisor")

    def codes(query):
        resp = c.get(f"/api/v1/audit-events?page_size=200&{query}")
        assert resp.status_code == 200, resp.json()
        return [e["action"] for e in resp.json()["results"]]

    assert set(codes("area=business")) >= {
        "branch.created",
        "register.created",
        "organisation.created",
    }
    assert "membership.created" not in codes("area=business")
    assert codes(f"branch={second['id']}") == ["branch.created"]
    assert codes(f"target_type=branch&target_id={second['id']}") == ["branch.created"]
    me = str(biz.membership_id)
    assert "membership.created" in codes(f"actor={me}")
    supervisor_id = supervisor.get("/api/v1/auth/me").json()["membership_id"]
    # their sign-in (step 5.6) and its device
    assert codes(f"actor={supervisor_id}") == ["auth.signed_in", "device.registered"]
    today = timezone.localdate()
    assert len(codes(f"from={today}&to={today}")) == len(codes(""))
    assert codes(f"from={today + timedelta(days=1)}") == []
    assert codes(f"to={today - timedelta(days=1)}") == []
    assert c.get("/api/v1/audit-events?actor=nobody").json()["code"] == "invalid_value"
    both = f"target_type=branch,register&target_id={second['id']},{biz.register_id}"
    assert sorted(codes(both)) == ["branch.created", "register.created"]
    bad = c.get("/api/v1/audit-events?from=yesterday")
    assert bad.status_code == 400 and bad.json()["code"] == "invalid_value"

    offered = c.get("/api/v1/audit-events/filters").json()
    assert [b["name"] for b in offered["branches"]] == ["Kumasi", "Main branch"]
    assert me in {p["id"] for p in offered["people"]}
    assert {a["code"] for a in offered["areas"]} == set(sentences.AREAS)
    assert len(offered["actions"]) == len(sentences.ACTIONS)


def test_a_branch_manager_sees_only_their_branches(make_business):
    biz = make_business()
    c = biz.client
    second = c.post("/api/v1/branches", {"code": "B2", "name": "Kumasi"}, format="json").json()
    c.post(
        "/api/v1/registers",
        {"branch_id": second["id"], "code": "K1", "name": "Kumasi till"},
        format="json",
    )
    manager = biz.add_staff("branch_manager", "branch", [biz.branch_id], name="Kwame Manager")
    seen = manager.get("/api/v1/audit-events?page_size=200").json()["results"]
    assert seen, "their branch's events"
    assert {e["branch_id"] for e in seen} == {str(biz.branch_id)}
    assert manager.get(f"/api/v1/audit-events?branch={second['id']}").json()["results"] == []
    # Business-wide events (no branch) are not theirs.
    assert all(e["action"] != "organisation.created" for e in seen)
    other = c.get(f"/api/v1/audit-events?branch={second['id']}").json()["results"][0]
    assert manager.get(f"/api/v1/audit-events/{other['id']}").status_code == 404
    offered = manager.get("/api/v1/audit-events/filters").json()
    assert [b["id"] for b in offered["branches"]] == [str(biz.branch_id)]
    # Cashiers and supervisors do not see the audit log at all.
    cashier = biz.add_staff("cashier", "branch", [biz.branch_id])
    assert cashier.get("/api/v1/audit-events").status_code == 403
    assert cashier.get("/api/v1/audit-events/filters").status_code == 403
