"""Phase 5 exit criterion 1 (doc 19 §5.1): the permission matrix.

1. The checked-in matrix (contracts/permission-matrix.json and its readable table, doc 20)
   is exactly what the code says; any change to who may do what must regenerate it.
2. A new business's roles are the templates the matrix is built from.
3. Every API route is called as each role template, for a person given the role for the
   whole business and for one branch: the server refuses (403) exactly where the matrix
   says no, and lets the request through to the view everywhere else.
4. Every till event is checked against the permission the matrix names for it: a sender who
   lacks only that permission is flagged, one who holds it is not.
"""

import uuid

import pytest
from django.urls import reverse

from apps.access_control.models import Role
from apps.access_control.templates import ROLE_TEMPLATES
from apps.organisations.models import Organisation
from apps.platform_core.context import tenant_context
from apps.platform_core.policy import AUTHENTICATED, PUBLIC
from apps.sync.models import ConflictRecord
from apps.sync.services import EVENT_PERMISSIONS, HANDLERS

from . import permission_matrix as pm
from .routes import api_routes
from .sync_helpers import Till, product

pytestmark = pytest.mark.django_db

REGENERATE = (
    "The permission matrix differs from the code. If the change to who may do what is "
    "intended, regenerate it (python -m tests.permission_matrix, see its docstring) and "
    "review the difference in contracts/permission-matrix.json."
)


def test_the_checked_in_matrix_matches_the_code():
    matrix = pm.build()
    assert pm.JSON_PATH.read_text(encoding="utf-8") == pm.to_json(matrix), REGENERATE
    assert pm.MD_PATH.read_text(encoding="utf-8") == pm.to_markdown(matrix), REGENERATE


def test_the_matrix_covers_every_route_method_and_event():
    matrix = pm.build()
    expected = {(pm.clean_path(r.path), m.upper()) for r in api_routes() for m in r.methods}
    assert {(r["path"], r["method"]) for r in matrix["routes"]} == expected
    assert {e["type"] for e in matrix["events"]} == set(HANDLERS)
    assert set(EVENT_PERMISSIONS) == set(HANDLERS), "declare the new event's permission"
    known = {p["code"] for p in matrix["permissions"]}
    for codes in EVENT_PERMISSIONS.values():
        assert set(codes) <= known


def test_a_new_business_gets_exactly_the_template_roles(make_business):
    biz = make_business()
    with tenant_context(biz.tenant_id):
        roles = {r.template_code: r for r in Role.objects.exclude(template_code="")}
        assert set(roles) == set(ROLE_TEMPLATES)
        for code, spec in ROLE_TEMPLATES.items():
            role = roles[code]
            assert role.grants_all == spec.get("grants_all", False), code
            held = dict(role.role_permissions.values_list("permission_id", "conditions"))
            if role.grants_all:
                assert held == {}
                continue
            assert set(held) == set(spec["permissions"]), code
            for perm, conditions in spec.get("conditions", {}).items():
                assert held[perm] == conditions, (code, perm)


# ---------------------------------------------------------------- live calls

# Routes that need the permission given for the whole business; for some branches they are
# refused with `whole_business_only` (step 5.4: an audit export proves the whole chain).
WHOLE_BUSINESS_ONLY = {"audit-event-export", "payment-settlements-fetch"}
FAKE_KWARGS = {"action_code": "no_such_rule", "key": "no_such_report"}


def _url(route):
    kwargs = {k: FAKE_KWARGS.get(k, str(uuid.uuid4())) for k in route.kwargs}
    return reverse(route.name, kwargs=kwargs)


def _call(client, method, url):
    if method == "get":
        return client.get(url)
    return getattr(client, method)(url, {}, format="json")


def _guarded_calls():
    """(route, method, permission) for every route that needs a permission (public and
    signed-in-only routes are about the caller themselves, and some sign them out)."""
    for route in api_routes():
        for method in route.methods:
            code = pm.route_permission(route, method)
            if code not in (PUBLIC, AUTHENTICATED):
                yield route, method, code


@pytest.mark.parametrize("scope", ["business", "branch"])
def test_every_route_answers_as_the_matrix_says_for_every_role(make_business, scope):
    biz = make_business()
    with tenant_context(biz.tenant_id):  # off by default, and its routes would answer 403
        Organisation.objects.filter(pk=biz.organisation_id).update(modules={"batches": True})
    holds = pm.template_holds()
    people = {"business_owner": biz.client}
    for role in pm.ROLE_ORDER:
        if role != "business_owner":
            ids = [biz.branch_id] if scope == "branch" else None
            people[role] = biz.add_staff(role, scope, ids)

    calls = list(_guarded_calls())
    assert len(calls) > 100
    wrong = []
    for role, client in people.items():
        for route, method, code in calls:
            allowed = holds[role] is None or code in holds[role]
            resp = _call(client, method, _url(route))
            status = resp.status_code
            limited = scope == "branch" and role != "business_owner"  # the owner is always whole
            if allowed and limited and route.name in WHOLE_BUSINESS_ONLY:
                # Refused on purpose for one branch's access (the audit chain is whole).
                if status != 403 or resp.json().get("code") != "whole_business_only":
                    wrong.append((role, method.upper(), route.name, code, status))
                continue
            if (status == 403) == allowed:
                wrong.append((role, method.upper(), route.name, code, status))
    assert not wrong, wrong


# ---------------------------------------------------------------- till events


def _all_but(biz, code):
    """A member whose custom role has every permission except `code`."""
    from apps.access_control.services import OWNER_ONLY

    every = [p["code"] for p in biz.client.get("/api/v1/permissions").json()]
    resp = biz.client.post(
        "/api/v1/roles",
        {
            "name": f"All but {code}",
            # Owner-only permissions cannot be put in any other role (ADR-063).
            "permissions": [c for c in every if c != code and c not in OWNER_ONLY],
        },
        format="json",
    )
    assert resp.status_code == 201, resp.json()
    return biz.add_staff_with_role(resp.json()["id"])


def test_each_till_event_is_checked_against_the_permission_the_matrix_names(make_business):
    biz = make_business()
    milo = product(biz.client, "Milo", "35.00", stock=500, branch=biz.branch_id)
    owner_till = Till(biz.client, biz.register_id)
    customer = owner_till.customer("Ama")
    owner_till.push_one(customer)
    customer_id = customer["payload"]["customer"]["id"]

    for missing in sorted({codes[0] for codes in EVENT_PERMISSIONS.values()}):
        # Sales for this person to refund, made by the owner.
        sale = owner_till.sale([(milo, 2)])
        credit = owner_till.sale(
            [(milo, 1)], tenders=[("credit", "35.00")], customer_id=customer_id
        )
        for event in (sale, credit):
            assert owner_till.push_one(event)["status"].startswith("accepted")

        member = _all_but(biz, missing)
        till = Till(member, biz.register_id)
        opened = till.open_shift("100.00")
        shift_id = opened["payload"]["shift"]["id"]
        events = {
            "shift.opened": opened,
            "sale.completed": till.sale([(milo, 1)], shift_id=shift_id),
            "customer.created": till.customer("Kwame"),
            "customer.payment_recorded": till.payment(customer_id, "5.00", method="cash"),
            "expense.recorded": till.expense("5.00"),
            "cash.movement_recorded": till.cash_movement(shift_id, "payout", "5.00", reason="x"),
            "sale.returned": till.return_items(sale, [(0, 1)], shift_id=shift_id),
            "sale.voided": till.void(credit, refunds=[("credit", "35.00")], shift_id=shift_id),
            "drawer.opened": till.drawer_opened("no_sale", shift_id=shift_id, note="change"),
            "shift.closed": till.close_shift(shift_id, counted="0.00", expected="0.00"),
        }
        assert set(events) == set(HANDLERS), "Add the new event type to this test"
        for event_type, event in events.items():
            result = till.push_one(event)
            assert result["status"].startswith("accepted"), (missing, event_type, result)

        with tenant_context(biz.tenant_id):
            flagged = {
                c.details.get("action")
                for c in ConflictRecord.objects.filter(
                    type="permission_changed", details__membership_id=member.membership_id
                )
            }
        expected = {t for t, codes in EVENT_PERMISSIONS.items() if codes[0] == missing}
        assert flagged == expected, (missing, flagged, expected)
