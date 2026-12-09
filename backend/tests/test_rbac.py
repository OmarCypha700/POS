"""M1 criterion 3: backend-enforced RBAC, branch/register scopes and escalation guards."""

import pytest

pytestmark = pytest.mark.django_db


@pytest.fixture
def biz(make_business):
    return make_business()


def _new_branch(biz, code):
    resp = biz.client.post(
        "/api/v1/branches", {"code": code, "name": f"Branch {code}"}, format="json"
    )
    assert resp.status_code == 201, resp.json()
    return resp.json()["id"]


def test_cashier_is_denied_owner_only_endpoints(biz):
    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    denied = [
        ("post", "/api/v1/branches", {"code": "B2", "name": "B2"}),
        ("patch", "/api/v1/organisation", {"trading_name": "Hacked"}),
        ("get", "/api/v1/audit-events", None),
        ("get", "/api/v1/members", None),
        ("post", "/api/v1/roles", {"name": "Mine", "permissions": []}),
        ("get", "/api/v1/devices", None),
    ]
    for method, url, body in denied:
        resp = getattr(cashier, method)(url, body, format="json")
        assert resp.status_code == 403, f"{method.upper()} {url} -> {resp.status_code}"
        assert resp.json()["code"] == "permission_denied"


def test_cashier_sees_only_their_registers_branch(biz):
    other = _new_branch(biz, "B2")
    cashier = biz.add_staff("cashier", "register", [biz.register_id])
    ids = [b["id"] for b in cashier.get("/api/v1/branches").json()["results"]]
    assert ids == [biz.branch_id]
    assert cashier.get(f"/api/v1/branches/{other}").status_code == 404


def test_branch_manager_is_limited_to_assigned_branches(biz):
    other = _new_branch(biz, "B2")
    manager = biz.add_staff("branch_manager", "branch", [biz.branch_id])

    assert [b["id"] for b in manager.get("/api/v1/branches").json()["results"]] == [biz.branch_id]
    ok = manager.post(
        "/api/v1/registers",
        {"branch": biz.branch_id, "code": "R2", "name": "Till 2"},
        format="json",
    )
    assert ok.status_code == 201
    denied = manager.post(
        "/api/v1/registers", {"branch": other, "code": "R9", "name": "X"}, format="json"
    )
    assert denied.status_code == 403
    assert (
        manager.patch(f"/api/v1/branches/{other}", {"name": "X"}, format="json").status_code == 404
    )
    assert (
        manager.post("/api/v1/branches", {"code": "B3", "name": "B3"}, format="json").status_code
        == 403
    )


def test_general_manager_cannot_grant_permissions_they_lack(biz):
    gm = biz.add_staff("general_manager", "business")
    resp = gm.post(
        "/api/v1/roles",
        {"name": "Super", "permissions": ["organisations.branch.view", "audit.event.view"]},
        format="json",
    )
    assert resp.status_code == 201  # GM holds both
    # Business Owner holds everything; a GM cannot assign it.
    member = biz.add_staff("cashier", "business")
    resp = gm.post(
        f"/api/v1/members/{member.membership_id}/assignments",
        {"role": biz.role_id("business_owner"), "scope_type": "business"},
        format="json",
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == "owner_only"


def test_scoped_manager_cannot_create_role_with_permissions_they_lack(biz):
    gm_like = biz.client.post(
        "/api/v1/roles",
        {
            "name": "Member admin",
            "permissions": [
                "access_control.member.view",
                "access_control.member.edit",
                "access_control.role.view",
                "access_control.role.create",
            ],
        },
        format="json",
    ).json()
    admin = biz.add_staff("cashier", "business")
    biz.client.post(
        f"/api/v1/members/{admin.membership_id}/assignments",
        {"role": gm_like["id"], "scope_type": "business"},
        format="json",
    )
    resp = admin.post(
        "/api/v1/roles",
        {"name": "Escalate", "permissions": ["organisations.branch.create"]},
        format="json",
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == "privilege_escalation"


def test_branch_scoped_admin_cannot_assign_business_wide_access(biz):
    admin_role = biz.client.post(
        "/api/v1/roles",
        {
            "name": "Branch HR",
            "permissions": [
                "access_control.member.view",
                "access_control.member.edit",
                "organisations.branch.view",
                "organisations.register.view",
            ],
        },
        format="json",
    ).json()
    admin = biz.add_staff("supervisor", "branch", [biz.branch_id])
    biz.client.post(
        f"/api/v1/members/{admin.membership_id}/assignments",
        {"role": admin_role["id"], "scope_type": "branch", "scope_ids": [biz.branch_id]},
        format="json",
    )
    target = biz.add_staff("supervisor", "branch", [biz.branch_id])
    cashier_role = biz.role_id("cashier")
    business_wide = admin.post(
        f"/api/v1/members/{target.membership_id}/assignments",
        {"role": cashier_role, "scope_type": "business"},
        format="json",
    )
    assert business_wide.status_code == 403
    assert business_wide.json()["code"] == "scope_escalation"
    own_branch = admin.post(
        f"/api/v1/members/{target.membership_id}/assignments",
        {"role": cashier_role, "scope_type": "branch", "scope_ids": [biz.branch_id]},
        format="json",
    )
    assert own_branch.status_code == 201


def test_nobody_can_change_their_own_access(biz):
    resp = biz.client.post(
        f"/api/v1/members/{biz.membership_id}/assignments",
        {"role": biz.role_id("cashier"), "scope_type": "business"},
        format="json",
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == "self_change"


def _owner_assignment_id(client, membership_id):
    members = client.get("/api/v1/members").json()
    member = next(m for m in members if m["id"] == membership_id)
    return next(a["id"] for a in member["assignments"] if a["role_name"] == "Business Owner")


def _make_co_owner(biz):
    co = biz.add_staff("cashier", "business")
    resp = biz.client.post(
        f"/api/v1/members/{co.membership_id}/assignments",
        {"role": biz.role_id("business_owner"), "scope_type": "business"},
        format="json",
    )
    assert resp.status_code == 201
    return co


def test_non_owner_cannot_change_an_owners_access(biz):
    gm = biz.add_staff("general_manager", "business")
    resp = gm.patch(f"/api/v1/members/{biz.membership_id}", {"status": "suspended"}, format="json")
    assert resp.status_code == 403
    assert resp.json()["code"] == "owner_only"
    resp = gm.delete(
        f"/api/v1/members/{biz.membership_id}/assignments/"
        f"{_owner_assignment_id(biz.client, biz.membership_id)}"
    )
    assert resp.status_code == 403


def test_owner_can_remove_a_co_owner(biz):
    co = _make_co_owner(biz)
    resp = biz.client.delete(
        f"/api/v1/members/{co.membership_id}/assignments/"
        f"{_owner_assignment_id(biz.client, co.membership_id)}"
    )
    assert resp.status_code == 204


def test_owner_can_remove_a_suspended_co_owners_ownership(biz):
    co = _make_co_owner(biz)
    assert (
        biz.client.patch(
            f"/api/v1/members/{co.membership_id}", {"status": "suspended"}, format="json"
        ).status_code
        == 200
    )
    resp = biz.client.delete(
        f"/api/v1/members/{co.membership_id}/assignments/"
        f"{_owner_assignment_id(biz.client, co.membership_id)}"
    )
    assert resp.status_code == 204


def test_last_owner_guard(biz):
    """Service-level: the guard refuses a change that would leave no active owner."""
    from apps.access_control import services
    from apps.accounts.models import Membership
    from apps.platform_core.context import tenant_context
    from apps.platform_core.errors import ConflictError

    with tenant_context(biz.tenant_id):
        owner = Membership.objects.get(pk=biz.membership_id)
        with pytest.raises(ConflictError) as exc:
            services._require_owner_remains(owner)
        assert exc.value.code == "last_owner"


def test_system_owner_role_cannot_be_edited(biz):
    owner_role = biz.role_id("business_owner")
    resp = biz.client.patch(f"/api/v1/roles/{owner_role}", {"name": "Boss"}, format="json")
    assert resp.status_code == 403
    assert resp.json()["code"] == "system_role"


def test_suspended_member_loses_access_immediately(biz):
    cashier = biz.add_staff("cashier", "business")
    assert cashier.get("/api/v1/branches").status_code == 200
    resp = biz.client.patch(
        f"/api/v1/members/{cashier.membership_id}", {"status": "suspended"}, format="json"
    )
    assert resp.status_code == 200
    assert cashier.get("/api/v1/branches").status_code == 401


def test_role_permission_change_takes_effect(biz):
    role = biz.client.post(
        "/api/v1/roles",
        {"name": "Viewer", "permissions": ["organisations.branch.view"]},
        format="json",
    ).json()
    member = biz.add_staff("stock_clerk", "business")
    biz.client.post(
        f"/api/v1/members/{member.membership_id}/assignments",
        {"role": role["id"], "scope_type": "business"},
        format="json",
    )
    assert member.get("/api/v1/audit-events").status_code == 403
    resp = biz.client.patch(
        f"/api/v1/roles/{role['id']}",
        {"permissions": ["organisations.branch.view", "audit.event.view"]},
        format="json",
    )
    assert resp.status_code == 200
    assert "audit.event.view" in resp.json()["permissions"]
    assert member.get("/api/v1/audit-events").status_code == 200


def test_the_auditor_template_only_views():
    """Step 4.10 review: every permission added since Phase 1 kept the auditor read-only."""
    from apps.access_control.templates import ROLE_TEMPLATES

    granted = ROLE_TEMPLATES["auditor"]["permissions"]
    # Downloading the audit log (step 5.4) reads it too; it changes nothing.
    readonly = [c for c in granted if c.endswith(".view") or c == "audit.event.export"]
    assert granted and readonly == granted, sorted(set(granted) - set(readonly))
