"""Offline approvals (step 4.5, ADR-038, spike S6; doc 16 exit criterion 5).

A manager types their PIN on a till while it is online: the till keeps a key locked with
that PIN, and the server keeps the public half (a delegation). Without internet, the PIN
unlocks the key and the till signs what is approved. When the record arrives, the server
checks the signature. A bad, expired, revoked or out-of-limit approval never loses the
record: it is kept and flagged, as for online approvals."""

import base64
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from django.conf import settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.approvals.models import (
    ApprovalDecision,
    ApprovalDelegation,
    ApprovalRequest,
)
from apps.approvals.services import offline_message
from apps.audit.models import AuditEvent
from apps.platform_core.context import tenant_context
from apps.sync.models import ConflictRecord
from conftest import PASSWORD, authed_client, device_payload

from .sync_helpers import Till, past, product

pytestmark = pytest.mark.django_db

PIN = "4826"
VECTORS = json.loads(
    (Path(settings.CONTRACTS_DIR) / "test-vectors" / "offline-approval.json").read_text("utf-8")
)


def b64(raw):
    return base64.b64encode(raw).decode()


def on_till(biz, staff):
    """Sign `staff` in on a device that is a till of the business's register."""
    login = APIClient().post(
        "/api/v1/auth/login",
        {
            "identifier": staff.email,
            "password": PASSWORD,
            "device": device_payload("Front till", register_id=biz.register_id),
        },
        format="json",
    )
    assert login.status_code == 200, login.json()
    client = authed_client(login.json()["access_token"])
    client.membership_id = staff.membership_id
    return client


@pytest.fixture
def shop(make_business):
    biz = make_business()
    biz.cashier = biz.add_staff("cashier", "branch", [biz.branch_id], name="Yaw Cashier")
    biz.supervisor = biz.add_staff("supervisor", "branch", [biz.branch_id], name="Ama Supervisor")
    biz.till = on_till(biz, biz.cashier)
    biz.milo = product(biz.client, "Milo", "35.00", stock=10, branch=biz.branch_id)
    biz.sugar = product(biz.client, "Sugar", "12.00", stock=10, branch=biz.branch_id)
    resp = biz.supervisor.put(
        "/api/v1/approvals/my-pin", {"pin": PIN, "password": PASSWORD}, format="json"
    )
    assert resp.status_code == 200, resp.json()
    return biz


class Manager:
    """The till's side: a key pair made for one manager, and signing with it."""

    def __init__(self, membership_id):
        self.membership_id = str(membership_id)
        self.key = Ed25519PrivateKey.generate()
        self.delegation_id = None

    def public_key(self):
        raw = self.key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        return b64(raw)

    def enrol(self, till, pin=PIN):
        return till.post(
            "/api/v1/approvals/offline-keys",
            {
                "approver_id": self.membership_id,
                "pin": pin,
                "public_key": self.public_key(),
                "algorithm": "Ed25519",
            },
            format="json",
        )

    def sign(self, *, action, record_id, sale_id, amount, requested_by, percent=None, tamper=None):
        fields = {
            "delegation_id": self.delegation_id,
            "action": action,
            "record_id": record_id,
            "target_type": "sale",
            "target_id": sale_id,
            "amount": amount,
            "currency": "GHS",
            "percent": percent,
            "requested_by": str(requested_by),
            "signed_at": timezone.now().isoformat().replace("+00:00", "Z"),
        }
        signature = self.key.sign(offline_message(**fields).encode())
        offline = {
            "delegation_id": self.delegation_id,
            "approver_membership_id": self.membership_id,
            "amount": amount,
            "signed_at": fields["signed_at"],
            "signature": b64(signature),
            **({"percent": percent} if percent is not None else {}),
        }
        offline.update(tamper or {})  # a till that changed what was signed
        return [{"action": action, "offline": offline}]


@pytest.fixture
def manager(shop):
    m = Manager(shop.supervisor.membership_id)
    resp = m.enrol(shop.till)
    assert resp.status_code == 201, resp.json()
    m.delegation_id = resp.json()["id"]
    return m


def flags(shop):
    with tenant_context(shop.tenant_id):
        return {c.type: c.details.get("reason") for c in ConflictRecord.objects.all()}


def offline_return(shop, manager, till, *, amount=None, created_at=None, tamper=None):
    """A sale, then a return of one Milo approved offline by the manager."""
    sale = till.sale([(shop.milo, 2)], created_at=created_at)
    assert till.push_one(sale)["status"] == "accepted"
    reversal_id = str(uuid.uuid4())
    refs = manager.sign(
        action="sales.refund",
        record_id=reversal_id,
        sale_id=sale["payload"]["sale"]["id"],
        amount=amount or "35.00",
        requested_by=till.member_id(),
        tamper=tamper,
    )
    return till.push_one(till.return_items(sale, [(0, 1)], approvals=refs, reversal_id=reversal_id))


# ---------------------------------------------------------------- the signed text


@pytest.mark.parametrize("case", VECTORS["cases"], ids=lambda c: c["name"])
def test_the_signed_text_and_signature_match_the_shared_vectors(case):
    public = Ed25519PublicKey.from_public_bytes(base64.b64decode(VECTORS["key"]["public_key"]))
    assert offline_message(**case["fields"]) == case["message"]
    public.verify(base64.b64decode(case["signature"]), case["message"].encode())


@pytest.mark.parametrize("tamper", VECTORS["tampered"], ids=lambda t: str(t["change"]))
def test_a_changed_detail_breaks_the_signature(tamper):
    case = next(c for c in VECTORS["cases"] if c["name"] == tamper["case"])
    public = Ed25519PublicKey.from_public_bytes(base64.b64decode(VECTORS["key"]["public_key"]))
    message = offline_message(**{**case["fields"], **tamper["change"]})
    with pytest.raises(InvalidSignature):
        public.verify(base64.b64decode(case["signature"]), message.encode())


# ---------------------------------------------------------------- setting up a till


def test_a_manager_sets_up_offline_approval_on_a_till_with_their_pin(shop, manager):
    with tenant_context(shop.tenant_id):
        delegation = ApprovalDelegation.objects.get()
        assert str(delegation.membership_id) == shop.supervisor.membership_id
        assert set(delegation.actions) == {"sales.refund", "sales.void", "sales.discount"}
        assert delegation.limits == {"sales.discount": {"max_percent": "10"}}
        days = (delegation.expires_at - delegation.created_at).days
        assert days == 6 or days == 7
        assert AuditEvent.objects.filter(action="approval_key.created").count() == 1

    me = shop.till.get("/api/v1/auth/me").json()
    (row,) = me["offline_approvers"]
    assert row["id"] == manager.delegation_id
    assert row["name"] == "Ama Supervisor"
    # Another device of the same person has none: keys belong to one till.
    assert shop.cashier.get("/api/v1/auth/me").json()["offline_approvers"] == []


def test_setting_up_needs_the_right_pin_on_a_till_for_someone_who_approves(shop):
    m = Manager(shop.supervisor.membership_id)
    wrong = m.enrol(shop.till, pin="9999")
    assert wrong.status_code == 400 and wrong.json()["code"] == "wrong_pin"
    assert wrong.json()["attempts_left"] == 4  # counted, though the request failed
    assert m.enrol(shop.till, pin="9999").json()["attempts_left"] == 3

    not_till = m.enrol(shop.supervisor)  # their own phone is not a till
    assert not_till.json()["code"] == "not_a_till"
    cashier = Manager(shop.cashier.membership_id)
    assert cashier.enrol(shop.till).json()["code"] == "approver_not_allowed"
    with tenant_context(shop.tenant_id):
        assert not ApprovalDelegation.objects.exists()


def test_a_new_key_replaces_the_old_one_and_changing_the_pin_revokes_it(shop, manager):
    again = Manager(shop.supervisor.membership_id)
    assert again.enrol(shop.till).status_code == 201
    with tenant_context(shop.tenant_id):
        old = ApprovalDelegation.objects.get(pk=manager.delegation_id)
        assert old.revoked_reason == "replaced"
    resp = shop.supervisor.put(
        "/api/v1/approvals/my-pin", {"pin": "5937", "password": PASSWORD}, format="json"
    )
    assert resp.status_code == 200
    assert shop.till.get("/api/v1/auth/me").json()["offline_approvers"] == []
    with tenant_context(shop.tenant_id):
        assert set(ApprovalDelegation.objects.values_list("revoked_reason", flat=True)) == {
            "replaced",
            "pin_changed",
        }


def test_nobody_can_set_up_keys_when_offline_approval_is_off(shop):
    for action in ("sales.refund", "sales.void", "sales.discount"):
        assert (
            shop.client.patch(
                f"/api/v1/approvals/policies/{action}", {"allow_offline": False}, format="json"
            ).status_code
            == 200
        )
    resp = Manager(shop.supervisor.membership_id).enrol(shop.till)
    assert resp.json()["code"] == "offline_approvals_off"


def test_keys_are_listed_and_removed_by_the_till_the_manager_or_the_owner(shop, manager):
    assert [k["id"] for k in shop.client.get("/api/v1/approvals/offline-keys").json()] == [
        manager.delegation_id
    ]
    assert len(shop.supervisor.get("/api/v1/approvals/offline-keys").json()) == 1
    assert shop.cashier.get("/api/v1/approvals/offline-keys").json() == []  # not theirs

    url = f"/api/v1/approvals/offline-keys/{manager.delegation_id}/revoke"
    assert shop.cashier.post(url).status_code == 403  # their phone does not hold it
    assert shop.till.post(url).status_code == 204  # the till that holds it may
    assert shop.client.get("/api/v1/approvals/offline-keys").json() == []

    other = make_other_key(shop)
    assert shop.client.post(f"/api/v1/approvals/offline-keys/{other}/revoke").status_code == 204


def make_other_key(shop):
    m = Manager(shop.supervisor.membership_id)
    return m.enrol(shop.till).json()["id"]


# ---------------------------------------------------------------- records approved offline


def test_a_return_approved_offline_is_accepted_and_recorded_as_an_offline_approval(shop, manager):
    till = Till(shop.till, shop.register_id)
    result = offline_return(shop, manager, till)
    assert result["status"] == "accepted", result
    with tenant_context(shop.tenant_id):
        request = ApprovalRequest.objects.get()
        assert (request.action, request.status, request.amount) == (
            "sales.refund",
            "used",
            Decimal("35.00"),
        )
        assert str(request.delegation_id) == manager.delegation_id
        decision = ApprovalDecision.objects.get()
        assert decision.channel == "offline_signed"
        assert str(decision.approver_id) == shop.supervisor.membership_id
        assert AuditEvent.objects.filter(action="approval.approved").count() == 1
        assert AuditEvent.objects.filter(action="approval.used").count() == 1
    shown = shop.client.get(f"/api/v1/approvals/requests/{request.id}").json()
    assert shown["decisions"][0]["approver_name"] == "Ama Supervisor"


def test_a_late_void_approved_offline_is_accepted(shop, manager):
    till = Till(shop.till, shop.register_id)
    sale = till.sale([(shop.milo, 1)], created_at=past(30))
    till.push_one(sale)
    void_id = str(uuid.uuid4())
    refs = manager.sign(
        action="sales.void",
        record_id=void_id,
        sale_id=sale["payload"]["sale"]["id"],
        amount="35.00",
        requested_by=till.member_id(),
    )
    result = till.push_one(till.void(sale, approvals=refs, reversal_id=void_id))
    assert result["status"] == "accepted", result


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"amount": "70.00"}, "approval_bad_signature"),  # the till changed what was signed
        ({"signature": b64(b"x" * 64)}, "approval_bad_signature"),
        ({"delegation_id": str(uuid.uuid4())}, "approval_key_unknown"),
    ],
)
def test_a_bad_signature_never_loses_the_return_and_is_flagged(shop, manager, change, reason):
    till = Till(shop.till, shop.register_id)
    result = offline_return(shop, manager, till, tamper=change)
    assert result["status"] == "accepted_with_conflict"
    assert flags(shop) == {"reversal_not_approved": reason}
    assert result["refund_total"] == "35.00"  # recorded as it happened


def test_an_approval_for_less_than_was_refunded_is_flagged(shop, manager):
    till = Till(shop.till, shop.register_id)
    result = offline_return(shop, manager, till, amount="20.00")  # signed for 20, refunded 35
    assert result["status"] == "accepted_with_conflict"
    assert flags(shop) == {"reversal_not_approved": "approval_mismatch"}


def test_an_expired_or_revoked_key_is_flagged(shop, manager):
    till = Till(shop.till, shop.register_id)
    with tenant_context(shop.tenant_id):
        ApprovalDelegation.objects.filter(pk=manager.delegation_id).update(
            expires_at=timezone.now() - timedelta(hours=1)
        )
    offline_return(shop, manager, till)
    assert flags(shop) == {"reversal_not_approved": "approval_key_expired"}

    with tenant_context(shop.tenant_id):
        ConflictRecord.objects.all().delete()
        ApprovalDelegation.objects.filter(pk=manager.delegation_id).update(
            expires_at=timezone.now() + timedelta(days=1), revoked_at=timezone.now()
        )
    offline_return(shop, manager, till)
    assert flags(shop) == {"reversal_not_approved": "approval_key_revoked"}


def test_a_key_only_works_on_its_own_till(shop, manager):
    other_till = Till(on_till(shop, shop.cashier), shop.register_id)  # another device
    offline_return(shop, manager, other_till)
    assert flags(shop)["reversal_not_approved"] == "approval_wrong_till"


def test_an_action_no_longer_allowed_offline_is_flagged(shop, manager):
    shop.client.patch(
        "/api/v1/approvals/policies/sales.refund", {"allow_offline": False}, format="json"
    )
    offline_return(shop, manager, Till(shop.till, shop.register_id))
    assert flags(shop) == {"reversal_not_approved": "approval_offline_not_allowed"}


def test_a_discount_approved_offline_within_the_managers_limit(shop, manager):
    till = Till(shop.till, shop.register_id)
    sale_id = str(uuid.uuid4())
    refs = manager.sign(
        action="sales.discount",
        record_id=sale_id,
        sale_id=sale_id,
        amount="7.00",
        percent="10",
        requested_by=till.member_id(),
    )
    sale = till.sale(
        [(shop.milo, 2)],
        sale_discount={"type": "percent", "value": "10"},
        approvals=refs,
        sale_id=sale_id,
    )
    assert sale["schema"] == 7
    result = till.push_one(sale)
    assert result["status"] == "accepted", result
    with tenant_context(shop.tenant_id):
        assert ApprovalDecision.objects.get().channel == "offline_signed"


def test_a_discount_above_the_approvers_own_limit_is_flagged(shop, manager):
    till = Till(shop.till, shop.register_id)
    sale_id = str(uuid.uuid4())
    refs = manager.sign(
        action="sales.discount",
        record_id=sale_id,
        sale_id=sale_id,
        amount="10.50",
        percent="15",
        requested_by=till.member_id(),
    )
    sale = till.sale(
        [(shop.milo, 2)],
        sale_discount={"type": "percent", "value": "15"},
        approvals=refs,
        sale_id=sale_id,
    )
    assert till.push_one(sale)["status"] == "accepted_with_conflict"
    assert flags(shop) == {"discount_over_limit": "approver_not_allowed"}
