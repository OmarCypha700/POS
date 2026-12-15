"""Phase 5 exit criterion 2 (doc 19 §5.2): nobody can give themselves or anyone else more than
they have, by any route.

Each attempt is made through the API by a person who is otherwise allowed to use the
endpoint (so the refusal is the escalation guard, not the permission check in front of it),
and nothing must change. Till events sent by someone without the permission are covered in
test_permission_matrix (every event type) and test_event_permissions; approvals used for
something else, by someone else or twice are covered in test_approvals and test_discounts.
"""

import pytest

from apps.access_control.models import Role, ScopeAssignment
from apps.platform_core.context import tenant_context

from .test_discounts import ask_discount

pytestmark = pytest.mark.django_db

ROLE_ADMIN = [
    "access_control.role.view",
    "access_control.role.create",
    "access_control.role.edit",
    "access_control.permission.view",
    "access_control.member.view",
    "access_control.member.create",
    "access_control.member.edit",
    "organisations.branch.view",
    "organisations.register.view",
]
RULES_ADMIN = [
    "approvals.policy.manage",
    "approvals.request.view",
    "sales.discount.give",
]


def refused(resp, code):
    assert resp.status_code == 403, (resp.status_code, resp.json())
    assert resp.json()["code"] == code, resp.json()


def make_role(biz, name, permissions):
    resp = biz.client.post(
        "/api/v1/roles", {"name": name, "permissions": permissions}, format="json"
    )
    assert resp.status_code == 201, resp.json()
    return resp.json()["id"]


def held(biz, role_id):
    with tenant_context(biz.tenant_id):
        return set(
            Role.objects.get(pk=role_id).role_permissions.values_list("permission_id", flat=True)
        )


def assignments(biz, membership_id):
    with tenant_context(biz.tenant_id):
        return list(
            ScopeAssignment.objects.filter(membership_id=membership_id).values_list(
                "role__name", "scope_type"
            )
        )


@pytest.fixture
def shop(make_business):
    biz = make_business()
    biz.admin_role = make_role(biz, "Role admin", ROLE_ADMIN)
    biz.admin = biz.add_staff_with_role(biz.admin_role, name="Esi Admin")
    biz.cashier = biz.add_staff("cashier", "branch", [biz.branch_id], name="Yaw Cashier")
    return biz


# ---------------------------------------------------------------- roles


def test_a_role_cannot_be_made_with_a_permission_the_maker_lacks(shop):
    resp = shop.admin.post(
        "/api/v1/roles",
        {"name": "Sneaky", "permissions": ["access_control.role.view", "sales.sale.create"]},
        format="json",
    )
    refused(resp, "privilege_escalation")
    assert resp.json()["permissions"] == ["sales.sale.create"]
    assert all(r["name"] != "Sneaky" for r in shop.client.get("/api/v1/roles").json())


def test_a_role_cannot_be_edited_to_add_a_permission_the_editor_lacks(shop):
    other = make_role(shop, "Shelf help", ["catalogue.product.view"])
    resp = shop.admin.patch(
        f"/api/v1/roles/{other}",
        {"permissions": ["catalogue.product.view", "inventory.stock.adjust"]},
        format="json",
    )
    refused(resp, "privilege_escalation")
    assert held(shop, other) == {"catalogue.product.view"}
    # Removing is always allowed, and adding what the editor holds.
    ok = shop.admin.patch(
        f"/api/v1/roles/{other}", {"permissions": ["organisations.branch.view"]}, format="json"
    )
    assert ok.status_code == 200, ok.json()


def test_editing_a_role_you_hold_does_not_give_you_more(shop):
    resp = shop.admin.patch(
        f"/api/v1/roles/{shop.admin_role}",
        {"permissions": [*ROLE_ADMIN, "reporting.sales.view"]},
        format="json",
    )
    refused(resp, "privilege_escalation")
    assert held(shop, shop.admin_role) == set(ROLE_ADMIN)
    assert shop.admin.get("/api/v1/reports/sales/by_day").status_code == 403


def test_the_owner_role_cannot_be_edited_by_anyone(shop):
    owner_role = shop.role_id("business_owner")
    for client in (shop.admin, shop.client):
        resp = client.patch(f"/api/v1/roles/{owner_role}", {"name": "Boss"}, format="json")
        refused(resp, "system_role")


# ---------------------------------------------------------------- giving roles


def test_a_role_with_more_than_the_giver_has_cannot_be_given(shop):
    target = shop.add_staff("stock_clerk", "branch", [shop.branch_id])
    for role in ("cashier", "general_manager"):
        resp = shop.admin.post(
            f"/api/v1/members/{target.membership_id}/assignments",
            {"role": shop.role_id(role), "scope_type": "business"},
            format="json",
        )
        refused(resp, "privilege_escalation")
    # Nor to a new person.
    resp = shop.admin.post(
        "/api/v1/members",
        {
            "display_name": "New Person",
            "email": "new.person@example.test",
            "password": "a-long-enough-password",
            "role": shop.role_id("cashier"),
            "scope_type": "business",
            "scope_ids": [],
        },
        format="json",
    )
    refused(resp, "privilege_escalation")
    assert all(
        m["user"]["display_name"] != "New Person" for m in shop.client.get("/api/v1/members").json()
    )
    assert assignments(shop, target.membership_id) == [("Stock Clerk", "branch")]


def test_a_branch_admin_cannot_give_access_wider_than_their_own(shop):
    other = shop.client.post("/api/v1/branches", {"code": "KSI", "name": "Kumasi"}, format="json")
    other_id = other.json()["id"]
    branch_admin = shop.add_staff("general_manager", "branch", [shop.branch_id])
    target = shop.add_staff("stock_clerk", "branch", [shop.branch_id])
    url = f"/api/v1/members/{target.membership_id}/assignments"
    cashier = shop.role_id("cashier")
    refused(
        branch_admin.post(url, {"role": cashier, "scope_type": "business"}, format="json"),
        "scope_escalation",
    )
    refused(
        branch_admin.post(
            url, {"role": cashier, "scope_type": "branch", "scope_ids": [other_id]}, format="json"
        ),
        "scope_escalation",
    )
    ok = branch_admin.post(
        url, {"role": cashier, "scope_type": "branch", "scope_ids": [shop.branch_id]}, format="json"
    )
    assert ok.status_code == 201, ok.json()


# ---------------------------------------------------------------- yourself and owners


def test_nobody_changes_their_own_roles_access_or_password_as_a_manager(shop):
    me = shop.admin.membership_id
    refused(
        shop.admin.post(
            f"/api/v1/members/{me}/assignments",
            {"role": shop.admin_role, "scope_type": "business"},
            format="json",
        ),
        "self_change",
    )
    refused(
        shop.admin.patch(f"/api/v1/members/{me}", {"status": "suspended"}, format="json"),
        "self_change",
    )
    refused(
        shop.admin.post(
            f"/api/v1/members/{me}/password", {"password": "another-long-password"}, format="json"
        ),
        "self_change",
    )
    member = next(m for m in shop.client.get("/api/v1/members").json() if m["id"] == me)
    refused(
        shop.admin.delete(f"/api/v1/members/{me}/assignments/{member['assignments'][0]['id']}"),
        "self_change",
    )
    assert assignments(shop, me) == [("Role admin", "business")]


def test_only_an_owner_makes_or_changes_an_owner(shop):
    gm = shop.add_staff("general_manager", "business", name="Kofi GM")
    target = shop.add_staff("stock_clerk", "branch", [shop.branch_id])
    owner_role = shop.role_id("business_owner")
    refused(
        gm.post(
            f"/api/v1/members/{target.membership_id}/assignments",
            {"role": owner_role, "scope_type": "business"},
            format="json",
        ),
        "owner_only",
    )
    owner = shop.membership_id
    refused(
        gm.patch(f"/api/v1/members/{owner}", {"status": "suspended"}, format="json"), "owner_only"
    )
    refused(
        gm.post(
            f"/api/v1/members/{owner}/password",
            {"password": "another-long-password"},
            format="json",
        ),
        "owner_only",
    )
    refused(
        gm.post(
            f"/api/v1/members/{owner}/assignments",
            {"role": shop.role_id("cashier"), "scope_type": "business"},
            format="json",
        ),
        "owner_only",
    )
    assert assignments(shop, owner) == [("Business Owner", "business")]


# ---------------------------------------------------------------- discount limits


@pytest.fixture
def rules(shop):
    """A person who may change approval rules, with a 10% discount limit of their own."""
    role = make_role(shop, "Rules admin", RULES_ADMIN)
    ok = shop.client.patch(
        f"/api/v1/approvals/discount-limits/{role}", {"max_percent": "10"}, format="json"
    )
    assert ok.status_code == 200, ok.json()
    shop.rules_role = role
    shop.rules = shop.add_staff_with_role(role, name="Abena Rules")
    return shop


def _limits(shop):
    rows = shop.client.get("/api/v1/approvals/discount-limits").json()
    return {r["role_id"]: r["max_percent"] for r in rows}


def test_a_roles_discount_limit_cannot_be_raised_above_your_own(rules):
    cashier = rules.role_id("cashier")
    url = f"/api/v1/approvals/discount-limits/{cashier}"
    refused(rules.rules.patch(url, {"max_percent": "15"}, format="json"), "privilege_escalation")
    refused(rules.rules.patch(url, {"max_percent": None}, format="json"), "privilege_escalation")
    assert _limits(rules)[cashier] == "5.00"
    ok = rules.rules.patch(url, {"max_percent": "10"}, format="json")
    assert ok.status_code == 200, ok.json()
    # Nor their own role's.
    own = f"/api/v1/approvals/discount-limits/{rules.rules_role}"
    refused(rules.rules.patch(own, {"max_percent": "50"}, format="json"), "privilege_escalation")
    assert _limits(rules)[rules.rules_role] == "10.00"


def test_a_discount_permission_added_by_hand_starts_at_no_discount(shop):
    """Adding sales.discount.give to a role must not mean "no limit" (an empty condition)."""
    role = make_role(shop, "Counter help", ["sales.sale.create", "sales.discount.give"])
    assert _limits(shop)[role] == "0.00"
    other = make_role(shop, "Counter help 2", ["sales.sale.create"])
    shop.client.patch(
        f"/api/v1/roles/{other}",
        {"permissions": ["sales.sale.create", "sales.discount.give"]},
        format="json",
    )
    assert _limits(shop)[other] == "0.00"


# ---------------------------------------------------------------- approvals


def test_nobody_approves_their_own_request(shop):
    """A supervisor (10% limit) asks for a 15% discount: they may approve others' requests,
    never their own."""
    supervisor = shop.add_staff("supervisor", "branch", [shop.branch_id])
    asked = ask_discount(supervisor, "15.00")
    assert asked.status_code == 201, asked.json()
    request_id = asked.json()["request"]["id"]
    resp = supervisor.post(
        f"/api/v1/approvals/requests/{request_id}/decide", {"decision": "approved"}, format="json"
    )
    assert resp.status_code == 400, resp.json()
    assert resp.json()["code"] == "self_approval"
    status = shop.client.get(f"/api/v1/approvals/requests/{request_id}").json()["status"]
    assert status == "pending"


# ---------------------------------------------------------------- Phase 6 (doc 21 §7, criterion 9)

PHASE_6_PERMISSIONS = [
    "payments.account.manage",
    "payments.gateway.use",
    "payments.payment.attach",
    "payments.reconciliation.view",
    "payments.refund.manage",
    "pricing.fees.manage",
    "pricing.price_change.approve",
    "pricing.recommendation.run",
]


@pytest.mark.parametrize("permission", PHASE_6_PERMISSIONS)
def test_payment_and_pricing_permissions_cannot_be_given_by_someone_without_them(shop, permission):
    # The payment account permission goes further: no role but the owner's may hold it.
    why = (
        "owner_only_permission"
        if permission == "payments.account.manage"
        else ("privilege_escalation")
    )
    resp = shop.admin.post(
        "/api/v1/roles",
        {"name": "Sneaky", "permissions": ["access_control.role.view", permission]},
        format="json",
    )
    refused(resp, why)
    resp = shop.admin.patch(
        f"/api/v1/roles/{shop.admin_role}",
        {"permissions": [*ROLE_ADMIN, permission]},
        format="json",
    )
    refused(resp, why)
    assert held(shop, shop.admin_role) == set(ROLE_ADMIN)


def test_price_approval_held_for_one_branch_approves_nothing(shop):
    """New prices reach every branch, so only a business-wide approver may approve them."""
    from .sync_helpers import product

    card = shop.client.post(
        "/api/v1/fee-schedules",
        {
            "method": "card",
            "rate_percent": "2",
            "effective_from": "2026-01-01",
            "source": "Example only: made-up rate for a test",
            "checked_on": "2026-11-01",
        },
        format="json",
    ).json()
    milo = product(shop.client, "Milo", "10.00", cost_price="7.00")
    run = shop.client.post(
        "/api/v1/price-runs",
        {
            "strategy": "keep_profit",
            "all_products": True,
            "mix": [
                {"schedule": card["id"], "share_percent": "50", "label": "Card"},
                {"schedule": None, "share_percent": "50", "label": "Cash"},
            ],
        },
        format="json",
    ).json()
    chosen = [line["id"] for line in run["lines"] if line["status"] == "change"]
    asked = shop.client.post(
        f"/api/v1/price-runs/{run['id']}/ask",
        {"line_ids": chosen, "reason": "Example card fees"},
        format="json",
    )
    assert asked.status_code == 200, asked.json()
    role = make_role(
        shop, "Branch pricing", ["pricing.price_change.approve", "pricing.recommendation.run"]
    )
    branch_only = shop.add_staff_with_role(role, "branch", [shop.branch_id], name="Kojo Branch")
    resp = branch_only.post(f"/api/v1/price-runs/{run['id']}/approve", {}, format="json")
    assert resp.status_code in (400, 403), resp.json()
    after = shop.client.get(f"/api/v1/products/{milo['id']}").json()["price"]
    assert after == "10.0000"
    assert shop.client.get(f"/api/v1/price-runs/{run['id']}").json()["status"] == (
        "waiting_approval"
    )


# ---------------------------------------------------------------- Phase 7 (doc 22 §7, criterion 9)

PHASE_7_PERMISSIONS = [
    "cash_management.drawer.open",
    "labels.label.print",
    "labels.template.manage",
]


@pytest.mark.parametrize("permission", PHASE_7_PERMISSIONS)
def test_label_and_drawer_permissions_cannot_be_given_by_someone_without_them(shop, permission):
    test_payment_and_pricing_permissions_cannot_be_given_by_someone_without_them(shop, permission)


# ---------------------------------------------------------------- Phase 9 (doc 25 §7, criterion 8)


def test_downloading_data_and_reading_the_move_report_cannot_be_given_without_it(shop):
    """One permission covers the data export and the move report (steps 3.7 and 9.6)."""
    permission = "migration.data.export"
    test_payment_and_pricing_permissions_cannot_be_given_by_someone_without_them(shop, permission)
    for url in ("/api/v1/move-report", "/api/v1/move-report/file", "/api/v1/data-export"):
        assert shop.admin.get(url).status_code == 403, url
