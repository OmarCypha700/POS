"""Approval engine (step 4.2). See models.py for the idea.

Business modules ask two things:
- ``needs_approval(actor, action, amount=…, …)``: does this actor need someone to approve
  this? (No if the policy is off, the amount is within the threshold, the actor may approve
  it themselves, or a void is within the grace minutes of their own sale.)
- ``use(request_id, action=…, amount=…, …)``: spend an approved request, once, for exactly the
  action it was asked for.

Offline approvals (step 4.5) add a third channel: a manager's PIN unlocks a key kept on the
till, the till signs what is approved, and ``use_offline`` checks the signature when the
record arrives (ADR-038, spike S6).
"""

import base64
import binascii
import re
from datetime import datetime, timedelta
from decimal import Decimal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone

from apps.access_control import services as access
from apps.access_control.models import Role
from apps.accounts import selectors as accounts
from apps.audit import services as audit
from apps.organisations import selectors as org_selectors
from apps.organisations import services as orgs
from apps.platform_core.errors import DomainError, PermissionDeniedError
from apps.platform_core.money import format_money, validate_money
from apps.platform_core.policy import check, permission_limit, scope_branch_ids

from .models import (
    ApprovalDecision,
    ApprovalDelegation,
    ApprovalPolicy,
    ApprovalRequest,
    ManagerPin,
)

APPROVE = "approvals.request.approve"
DISCOUNT = "sales.discount"
DISCOUNT_GIVE = "sales.discount.give"  # its "max_percent" condition is each role's limit (D5)
STOCKTAKE = "inventory.stocktake"
STOCKTAKE_APPROVE = "inventory.stocktake.approve"
# Step 6.7 (doc 21 §5.7, D6-9): prices from the pricing assistant. Always approved by someone
# else (owner or general manager by default); the rule cannot be turned off.
PRICE_CHANGE = "pricing.price_change"
PRICE_CHANGE_APPROVE = "pricing.price_change.approve"

# D4: every refund and every void needs a supervisor or above, except a void by the same
# cashier within 5 minutes of their own sale. Amounts are business settings, not code.
DEFAULT_POLICIES = {
    "sales.refund": {
        "label": "Refunds",
        "threshold_amount": Decimal("0"),
        "grace_minutes": None,
        "approver_permission": APPROVE,
        "allow_offline": True,
    },
    "sales.void": {
        "label": "Voids",
        "threshold_amount": Decimal("0"),
        "grace_minutes": 5,
        "approver_permission": APPROVE,
        "allow_offline": True,
    },
    # Step 4.3 (D5): a discount above the cashier's own limit. The limit is per role (a
    # condition on sales.discount.give), so this rule has no amount threshold of its own.
    DISCOUNT: {
        "label": "Discounts above the role's limit",
        "threshold_amount": None,
        "grace_minutes": None,
        "approver_permission": APPROVE,
        "allow_offline": True,
    },
    # Step 4.6 (D12): a stocktake whose differences are worth more than GHS 200 at cost, or
    # where more than 10% of the counted items differ. Back-office work, online only (D9):
    # it waits days rather than minutes for a manager.
    STOCKTAKE: {
        "label": "Stocktake differences",
        "threshold_amount": Decimal("200"),
        "threshold_percent": Decimal("10"),
        "grace_minutes": None,
        "approver_permission": STOCKTAKE_APPROVE,
        "allow_offline": False,
        "pending_minutes": 7 * 24 * 60,
        "approved_minutes": 7 * 24 * 60,
    },
    PRICE_CHANGE: {
        "label": "Prices from the pricing assistant",
        "threshold_amount": None,
        "grace_minutes": None,
        "approver_permission": PRICE_CHANGE_APPROVE,
        "allow_offline": False,
        "pending_minutes": 7 * 24 * 60,
        "approved_minutes": 7 * 24 * 60,
    },
}
ALWAYS_ASKED = {PRICE_CHANGE}  # never off, never approved by the person asking
POLICY_FIELDS = [
    "is_active",
    "threshold_amount",
    "threshold_percent",
    "grace_minutes",
    "allow_offline",
    "pending_minutes",
    "approved_minutes",
]
# Step 5.2: the waiting times a business may choose, in minutes (1 minute to 30 days).
WAIT_RANGE = (1, 30 * 24 * 60)
# Actions a till may approve without internet (step 4.5); the rest are online only.
OFFLINE_CAPABLE = {"sales.refund", "sales.void", DISCOUNT}
# Policy keys that are not stored on ApprovalPolicy.
_NOT_STORED = {"label", "pending_minutes", "approved_minutes"}

PENDING_MINUTES = 10  # how long a request waits for a decision
APPROVED_MINUTES = 10  # how long an approval stays usable
PIN_MAX_ATTEMPTS = 5  # D13
PIN_LOCK_MINUTES = 15
PIN_PATTERN = re.compile(r"^\d{4,6}$")
# A sale made offline reaches the server later; its clock may be a little off (as for sales).
CLOCK_ALLOWANCE = timedelta(minutes=5)
REQUEST_FIELDS = [
    "action",
    "status",
    "requested_by_id",
    "amount",
    "currency",
    "target_type",
    "target_id",
    "summary",
    "reason",
    "before",
    "after",
]


# ---------------------------------------------------------------- policies


def default_minutes(action, key):
    default = PENDING_MINUTES if key == "pending_minutes" else APPROVED_MINUTES
    return DEFAULT_POLICIES.get(action, {}).get(key, default)


def wait_minutes(action, key):
    """The business's waiting time for an action (step 5.2), or the default."""
    saved = getattr(policy_for(action), key) if action in DEFAULT_POLICIES else None
    return saved if saved is not None else default_minutes(action, key)


def _unknown(action):
    return DomainError(f"Unknown approval action {action!r}.", code="unknown_action")


def policy_for(action):
    """The business's policy for an action: its saved row, or the default (unsaved)."""
    if action not in DEFAULT_POLICIES:
        raise _unknown(action)
    saved = ApprovalPolicy.objects.filter(action=action).first()
    if saved:
        return saved
    defaults = {k: v for k, v in DEFAULT_POLICIES[action].items() if k not in _NOT_STORED}
    return ApprovalPolicy(action=action, **defaults)


def till_rules(_membership=None, _device=None):
    """When a void, refund or discount needs approval (D4, D5), for the till to know offline
    (step 4.4), and whether a manager may approve it there without internet (step 5.2). The
    server checks again when the sale, void or return arrives."""
    rules = {}
    currency = orgs.primary_organisation().currency
    for action in ("sales.void", "sales.refund", DISCOUNT):
        policy = policy_for(action)
        rules[action] = {
            "is_active": policy.is_active,
            "threshold_amount": (
                None
                if policy.threshold_amount is None
                else format_money(policy.threshold_amount, currency)
            ),
            "grace_minutes": policy.grace_minutes,
            "allow_offline": policy.is_active and policy.allow_offline,
        }
    return rules


def list_policies():
    return [policy_for(action) for action in DEFAULT_POLICIES]


def label(action):
    return DEFAULT_POLICIES.get(action, {}).get("label", action)


def update_policy(action, *, actor, **changes):
    policy = policy_for(action)
    currency = orgs.primary_organisation().currency
    if "threshold_amount" in changes and changes["threshold_amount"] is not None:
        changes["threshold_amount"] = validate_money(
            changes["threshold_amount"], currency, field="Threshold"
        )
    if changes.get("threshold_percent") is not None:
        if DEFAULT_POLICIES[action].get("threshold_percent") is None:
            raise DomainError("This rule has no percentage.", code="invalid_value")
        changes["threshold_percent"] = _percent(changes["threshold_percent"])
    if action in ALWAYS_ASKED and changes.get("is_active") is False:
        raise DomainError("This always needs approval.", code="invalid_value")
    if changes.get("allow_offline") and action not in OFFLINE_CAPABLE:
        raise DomainError("This can only be approved online.", code="invalid_value")
    if "grace_minutes" in changes and changes["grace_minutes"] is not None:
        if DEFAULT_POLICIES[action]["grace_minutes"] is None:
            raise DomainError("This rule has no grace minutes.", code="invalid_value")
        if not 0 <= int(changes["grace_minutes"]) <= 120:
            raise DomainError("Grace minutes must be between 0 and 120.", code="invalid_value")
    for key in ("pending_minutes", "approved_minutes"):
        value = changes.get(key)
        if value is not None and not WAIT_RANGE[0] <= int(value) <= WAIT_RANGE[1]:
            raise DomainError(
                "Waiting times must be from 1 minute to 30 days.", code="invalid_value"
            )
    before = audit.snapshot(policy, POLICY_FIELDS) if policy.pk else None
    for field, value in changes.items():
        if field not in POLICY_FIELDS:
            raise DomainError(f"{field} cannot be changed.", code="invalid_value")
        setattr(policy, field, value)
    with transaction.atomic():
        policy.save()
        audit.record(
            action="approval_policy.updated",
            target_type="approval_policy",
            target_id=policy.id,
            actor=actor,
            before=before,
            after=audit.snapshot(policy, POLICY_FIELDS),
        )
    return policy


def discount_limit(member, *, branch_id=None, register_id=None):
    """The largest discount (a percentage) a member may give here; None = no limit."""
    return permission_limit(
        member, DISCOUNT_GIVE, "max_percent", branch_id=branch_id, register_id=register_id
    )


def _percent(value):
    try:
        percent = Decimal(str(value))
    except (ArithmeticError, ValueError):
        percent = None
    if percent is None or not Decimal(0) <= percent <= Decimal(100):
        raise DomainError("Give a percentage from 0 to 100.", code="invalid_value")
    return percent


def discount_limits():
    """Each role's discount limit (D5), for the settings card: [(role, percent or None)]."""
    return access.roles_with_limit(DISCOUNT_GIVE, "max_percent")


def set_discount_limit(role_id, *, actor, percent):
    role = Role.objects.filter(pk=role_id).first()
    if role is None:
        raise DomainError("Unknown role.", code="not_found", status_code=404)
    value = None if percent is None else _percent(percent)
    access.set_permission_limit(
        role, actor=actor, code=DISCOUNT_GIVE, key="max_percent", value=value
    )
    return role, value


def needs_approval(
    actor,
    action,
    *,
    amount=None,
    branch_id=None,
    register_id=None,
    own_minutes_ago=None,
    percent=None,
):
    """The policy that requires approval here, or None if the actor may go ahead.

    ``own_minutes_ago``: for a void, minutes since the actor made the sale themselves (None
    if it is someone else's sale). ``percent``: for a discount, the largest discount on any
    line (see sales.calc.price_sale)."""
    policy = policy_for(action)
    if action in ALWAYS_ASKED:
        return policy
    if not policy.is_active:
        return None
    if action == DISCOUNT:
        # Within one's own limit is fine; above it, even a supervisor asks someone whose
        # limit covers it (a supervisor's 10% cannot approve 15%).
        limit = discount_limit(actor, branch_id=branch_id, register_id=register_id)
        if limit is None or (percent is not None and _percent(percent) <= limit):
            return None
        return policy
    within_amount = (
        amount is not None
        and policy.threshold_amount is not None
        and Decimal(amount) <= policy.threshold_amount
    )
    if policy.threshold_percent is not None:
        # Both must be within (D12): a small value OR a few items is not enough alone.
        within_percent = percent is not None and _percent(percent) <= policy.threshold_percent
        if within_amount and within_percent:
            return None
    elif within_amount:
        return None
    if (
        policy.grace_minutes is not None
        and own_minutes_ago is not None
        and own_minutes_ago <= policy.grace_minutes
    ):
        return None
    if check(actor, policy.approver_permission, branch_id=branch_id, register_id=register_id):
        return None  # they may approve it themselves
    return policy


# ---------------------------------------------------------------- requests


def effective_status(request):
    """Stored status, or "expired" once a pending or approved request has run out of time."""
    if (
        request.status
        in (
            ApprovalRequest.Status.PENDING,
            ApprovalRequest.Status.APPROVED,
        )
        and request.expires_at <= timezone.now()
    ):
        return "expired"
    return request.status


def get_request(request_id, *, lock=False):
    qs = ApprovalRequest.objects.select_for_update() if lock else ApprovalRequest.objects
    request = qs.filter(pk=request_id).first()
    if request is None:
        raise DomainError("Unknown approval request.", code="not_found", status_code=404)
    return request


def _where(actor, device, branch_id, register_id):
    """Branch and register a request is for: given, the asking till's register, or the
    asker's only branch. Approvers are found by this place, so it is never left empty."""
    register = None
    if register_id:
        register = org_selectors.get_register(register_id)
        if register is None:
            raise DomainError("Unknown register.", code="invalid_register")
    elif device is not None and device.register_id:
        register = device.register
    if register is not None:
        branch_id, register_id = register.branch_id, register.id
    elif branch_id:
        if not org_selectors.branch_exists(branch_id):
            raise DomainError("Unknown branch.", code="invalid_branch")
    else:
        branches = scope_branch_ids(actor, "approvals.request.create")
        if not branches or len(branches) != 1:
            raise DomainError("Say which branch this is for.", code="branch_required")
        (branch_id,) = branches
    if not check(actor, "approvals.request.create", branch_id=branch_id, register_id=register_id):
        raise PermissionDeniedError("You cannot ask for approvals at this branch or till.")
    return branch_id, register_id


def create_request(
    *,
    actor,
    device,
    action,
    summary,
    amount=None,
    branch_id=None,
    register_id=None,
    target_type="",
    target_id="",
    before=None,
    after=None,
    reason="",
    own_minutes_ago=None,
    percent=None,
):
    """Ask for approval. Returns (request, policy); request is None when none is needed.
    ``percent``: for a stocktake, the share of counted items that differ."""
    currency = orgs.primary_organisation().currency
    if amount is not None:
        amount = validate_money(amount, currency)
    if percent is not None:
        percent = _percent(percent)
    if action == DISCOUNT:
        percent = _percent((after or {}).get("discount_percent"))
        after = {**after, "discount_percent": str(percent)}
    branch_id, register_id = _where(actor, device, branch_id, register_id)
    policy = needs_approval(
        actor,
        action,
        amount=amount,
        branch_id=branch_id,
        register_id=register_id,
        own_minutes_ago=own_minutes_ago,
        percent=percent,
    )
    if policy is None:
        return None, policy_for(action)
    request = ApprovalRequest.objects.create(
        action=action,
        requested_by=actor,
        device=device,
        branch_id=branch_id,
        register_id=register_id,
        amount=amount,
        currency=currency if amount is not None else "",
        target_type=target_type,
        target_id=str(target_id or ""),
        summary=summary.strip()[:200],
        before=before or {},
        after=after or {},
        reason=(reason or "").strip()[:200],
        expires_at=timezone.now() + timedelta(minutes=wait_minutes(action, "pending_minutes")),
    )
    audit.record(
        action="approval.requested",
        target_type="approval_request",
        target_id=request.id,
        actor=actor,
        device=device,
        branch=branch_id,
        after=audit.snapshot(request, REQUEST_FIELDS),
        reason=request.reason,
        approval_request_id=request.id,
    )
    return request, policy


def approvers_for(request):
    """Members who may decide this request (not the person who asked)."""
    policy = policy_for(request.action)
    pins = set(ManagerPin.objects.values_list("membership_id", flat=True))
    result = []
    for member in accounts.active_memberships().order_by("user__display_name"):
        if can_decide(member, request, policy=policy):
            result.append({"membership": member, "has_pin": member.id in pins})
    return result


def can_decide(member, request, *, policy=None):
    policy = policy or policy_for(request.action)
    where = {"branch_id": request.branch_id, "register_id": request.register_id}
    if member.id == request.requested_by_id or not check(
        member, policy.approver_permission, **where
    ):
        return False
    if request.action == DISCOUNT:
        # Only someone allowed to give this much discount may approve it.
        limit = discount_limit(member, **where)
        asked = Decimal(str(request.after.get("discount_percent", "100")))
        return limit is None or asked <= limit
    return True


def _ready_to_decide(request, approver):
    status = effective_status(request)
    if status == "expired":
        raise DomainError("This request has expired. Ask again.", code="approval_expired")
    if status != ApprovalRequest.Status.PENDING:
        raise DomainError(f"This request is already {status}.", code="approval_not_pending")
    if approver.id == request.requested_by_id:
        raise DomainError("You cannot approve your own request.", code="self_approval")
    if not can_decide(approver, request):
        raise PermissionDeniedError(
            "This person may not approve this here.", code="approver_not_allowed"
        )


def _decide(request, *, approver, decision, channel, device, reason=""):
    now = timezone.now()
    before = audit.snapshot(request, ["status"])
    approved = decision == ApprovalDecision.Decision.APPROVED
    request.status = (
        ApprovalRequest.Status.APPROVED if approved else ApprovalRequest.Status.DECLINED
    )
    request.decided_at = now
    if approved:
        request.expires_at = now + timedelta(
            minutes=wait_minutes(request.action, "approved_minutes")
        )
    request.save(update_fields=["status", "decided_at", "expires_at", "updated_at"])
    ApprovalDecision.objects.create(
        request=request,
        approver=approver,
        decision=decision,
        channel=channel,
        device=device,
        reason=(reason or "").strip()[:200],
        decided_at=now,
    )
    # The record of the decision carries what was asked: before and after values (exit
    # criterion 2), who asked, who decided, how and why.
    audit.record(
        action=f"approval.{decision}",
        target_type="approval_request",
        target_id=request.id,
        actor=approver,
        device=device,
        branch=request.branch_id,
        before={**before, "requested": request.before},
        after={
            "status": request.status,
            "requested": request.after,
            "action": request.action,
            "amount": format_money(request.amount, request.currency or "GHS"),
            "requested_by": str(request.requested_by_id),
            "channel": channel,
        },
        reason=reason,
        approval_request_id=request.id,
    )
    return request


def decide_remote(request_id, *, approver, decision, device, reason=""):
    """A manager decides from their own signed-in device."""
    if decision not in ApprovalDecision.Decision.values:
        raise DomainError("Decision must be approved or declined.", code="invalid_value")
    with transaction.atomic():
        request = get_request(request_id, lock=True)
        _ready_to_decide(request, approver)
        return _decide(
            request,
            approver=approver,
            decision=decision,
            channel=ApprovalDecision.Channel.REMOTE,
            device=device,
            reason=reason,
        )


def approve_with_pin(request_id, *, approver_id, pin, device, reason=""):
    """A manager types their PIN on the till that asked (D13).

    Wrong tries must be counted even though an error is returned, so this commits on its
    own and raises afterwards: the calling view must not wrap it in the request transaction.
    """
    error = None
    with transaction.atomic():
        request = get_request(request_id, lock=True)
        if request.device_id and device is not None and request.device_id != device.id:
            raise DomainError(
                "A PIN can only approve a request made on this till.", code="wrong_device"
            )
        approver = accounts.get_membership(approver_id)
        if approver is None:
            raise DomainError("Unknown approver.", code="approver_not_allowed")
        _ready_to_decide(request, approver)
        error = _pin_attempt(
            approver,
            pin,
            device=device,
            actor=request.requested_by_id,
            branch_id=request.branch_id,
            request_id=request.id,
        )
        if error is None:
            return _decide(
                request,
                approver=approver,
                decision=ApprovalDecision.Decision.APPROVED,
                channel=ApprovalDecision.Channel.SAME_TILL_PIN,
                device=device,
                reason=reason,
            )
    raise error


def _pin_attempt(approver, pin, *, device, actor, branch_id=None, request_id=None):
    """Check a manager's PIN, counting wrong tries (D13). Returns None when right, else the
    error to raise once the caller's transaction has committed the count. Raises at once when
    no PIN is set or it is locked (nothing to count)."""
    record = ManagerPin.objects.select_for_update().filter(membership=approver).first()
    now = timezone.now()
    if record is None:
        raise DomainError(
            f"{approver.user.display_name} has not set an approval PIN yet.",
            code="pin_not_set",
        )
    if record.locked_until and record.locked_until > now:
        minutes = max(1, int((record.locked_until - now).total_seconds() // 60) + 1)
        raise DomainError(
            f"Too many wrong PINs. Try again in {minutes} minutes or approve from your own device.",
            code="pin_locked",
            status_code=423,
        )
    if check_password(pin or "", record.pin_hash):
        if record.failed_attempts or record.locked_until:
            record.failed_attempts = 0
            record.locked_until = None
            record.save(update_fields=["failed_attempts", "locked_until", "updated_at"])
        return None
    record.failed_attempts += 1
    left = PIN_MAX_ATTEMPTS - record.failed_attempts
    if left <= 0:
        record.failed_attempts = 0
        record.locked_until = now + timedelta(minutes=PIN_LOCK_MINUTES)
        audit.record(
            action="manager_pin.locked",
            target_type="membership",
            target_id=approver.id,
            actor=actor,
            device=device,
            branch=branch_id,
            approval_request_id=request_id,
        )
        error = DomainError(
            f"Too many wrong PINs. The PIN is locked for {PIN_LOCK_MINUTES} minutes.",
            code="pin_locked",
            status_code=423,
        )
    else:
        error = DomainError(
            f"Wrong PIN. {left} {'try' if left == 1 else 'tries'} left.",
            code="wrong_pin",
            extra={"attempts_left": left},
        )
    record.save(update_fields=["failed_attempts", "locked_until", "updated_at"])
    return error


def cancel(request_id, *, actor):
    with transaction.atomic():
        request = get_request(request_id, lock=True)
        if request.requested_by_id != actor.id:
            raise PermissionDeniedError("Only the person who asked can cancel this.")
        if request.status != ApprovalRequest.Status.PENDING:
            raise DomainError(
                f"This request is already {request.status}.", code="approval_not_pending"
            )
        request.status = ApprovalRequest.Status.CANCELLED
        request.save(update_fields=["status", "updated_at"])
        audit.record(
            action="approval.cancelled",
            target_type="approval_request",
            target_id=request.id,
            actor=actor,
            approval_request_id=request.id,
        )
    return request


def approved_by(request_id):
    """The member who approved a request, or None (step 6.7)."""
    decision = (
        ApprovalDecision.objects.filter(
            request_id=request_id, decision=ApprovalDecision.Decision.APPROVED
        )
        .select_related("approver")
        .first()
    )
    return decision.approver if decision else None


def request_status(request_id):
    """pending, approved, declined, used, cancelled or expired; None if there is no request."""
    request = ApprovalRequest.objects.filter(pk=request_id).first() if request_id else None
    return effective_status(request) if request else None


def withdraw(request_id, *, actor):
    """The record a request was for has changed (a stocktake reopened or cancelled): the
    request is no longer needed, whoever asked for it."""
    request = get_request(request_id, lock=True)
    if request.status != ApprovalRequest.Status.PENDING:
        return request
    request.status = ApprovalRequest.Status.CANCELLED
    request.save(update_fields=["status", "updated_at"])
    audit.record(
        action="approval.cancelled",
        target_type="approval_request",
        target_id=request.id,
        actor=actor,
        branch=request.branch_id,
        reason="The record it was for changed.",
        approval_request_id=request.id,
    )
    return request


def use(request_id, *, action, actor=None, amount=None, target_type="", target_id=""):
    """Spend an approval for the action it was asked for. Once only, before it expires, for
    no more than the approved amount and, if a target was named, that target. Call inside the
    transaction that performs the action, so a failed action leaves the approval unused."""
    request = get_request(request_id, lock=True)
    status = effective_status(request)
    if status == ApprovalRequest.Status.USED:
        raise DomainError("This approval has already been used.", code="approval_used")
    if status == "expired":
        raise DomainError("This approval has expired. Ask again.", code="approval_expired")
    if status != ApprovalRequest.Status.APPROVED:
        raise DomainError(f"This request is {status}, not approved.", code="approval_not_approved")
    mismatch = request.action != action
    if amount is not None and request.amount is not None:
        mismatch = mismatch or Decimal(amount) > request.amount
    if request.target_id:
        mismatch = mismatch or (request.target_type, request.target_id) != (
            target_type,
            str(target_id),
        )
    if mismatch:
        raise DomainError("This approval was given for something else.", code="approval_mismatch")
    request.status = ApprovalRequest.Status.USED
    request.used_at = timezone.now()
    request.save(update_fields=["status", "used_at", "updated_at"])
    audit.record(
        action="approval.used",
        target_type=target_type or "approval_request",
        target_id=target_id or request.id,
        actor=actor,
        branch=request.branch_id,
        approval_request_id=request.id,
    )
    return request


def use_for_sale(request_id, *, action, actor, amount, percent, sale_id, made_at):
    """Spend an approval named by a sale that reached the server (step 4.3), maybe long after
    it was made offline. Returns None when the approval covers the sale, else the reason
    code. Never raises for a bad approval: a completed sale is always recorded, and a problem
    becomes a flag for a manager (doc 16 §4.3)."""
    return use_for_event(
        request_id,
        action=action,
        actor=actor,
        amount=amount,
        percent=percent,
        target_type="sale",
        target_id=sale_id,
        made_at=made_at,
    )


def use_for_event(
    request_id, *, action, actor, amount, target_type, target_id, made_at, percent=None
):
    """As use_for_sale, for any record a till sends (a sale, a void or a return, step 4.4).
    If the request named a target when it was made, it must be this one."""
    request = ApprovalRequest.objects.select_for_update().filter(pk=request_id).first()
    if request is None:
        return "approval_unknown"
    if request.status == ApprovalRequest.Status.USED:
        return "approval_used"
    if request.status != ApprovalRequest.Status.APPROVED:
        return "approval_not_approved"
    # Judged by when the sale was made, not when it arrived: an offline till sends later.
    if made_at > request.expires_at + CLOCK_ALLOWANCE:
        return "approval_expired"
    approved_percent = Decimal(str(request.after.get("discount_percent", "0")))
    if (
        request.action != action
        or (request.amount is not None and Decimal(amount) > request.amount)
        or (percent is not None and Decimal(percent) > approved_percent)
        or (request.target_id and request.target_id != str(target_id))
    ):
        return "approval_mismatch"
    request.status = ApprovalRequest.Status.USED
    request.used_at = timezone.now()
    request.target_type, request.target_id = target_type, str(target_id)
    request.save(update_fields=["status", "used_at", "target_type", "target_id", "updated_at"])
    audit.record(
        action="approval.used",
        target_type=target_type,
        target_id=target_id,
        actor=actor,
        branch=request.branch_id,
        approval_request_id=request.id,
    )
    return None


# ---------------------------------------------------------------- manager PIN


def _weak(pin):
    if len(set(pin)) == 1:
        return True
    digits = [int(c) for c in pin]
    steps = {b - a for a, b in zip(digits, digits[1:], strict=False)}
    return steps in ({1}, {-1})


def pin_status(member):
    record = ManagerPin.objects.filter(membership=member).first()
    now = timezone.now()
    return {
        "has_pin": record is not None,
        "locked_until": record.locked_until
        if record and record.locked_until and record.locked_until > now
        else None,
        "can_approve": check(member, APPROVE),
    }


def set_pin(member, *, pin, password):
    """Set or change one's own approval PIN; needs the account password (someone at an
    unlocked screen cannot set a PIN for the manager)."""
    if not check(member, APPROVE):
        raise PermissionDeniedError("Only people who approve requests need a PIN.")
    if not member.user.check_password(password or ""):
        raise DomainError("The password is not right.", code="wrong_password")
    pin = (pin or "").strip()
    if not PIN_PATTERN.match(pin):
        raise DomainError("The PIN must be 4 to 6 digits.", code="invalid_pin")
    if _weak(pin):
        raise DomainError(
            "Choose a PIN that is harder to guess (not 1111 or 1234).", code="weak_pin"
        )
    with transaction.atomic():
        record = ManagerPin.objects.select_for_update().filter(membership=member).first()
        changed = record is not None
        if record is None:
            record = ManagerPin(membership=member)
        record.pin_hash = make_password(pin)
        record.failed_attempts = 0
        record.locked_until = None
        record.save()
        audit.record(
            action="manager_pin.changed" if changed else "manager_pin.set",
            target_type="membership",
            target_id=member.id,
            actor=member,
        )
        # Offline keys are locked with the old PIN (step 4.5): they stop working everywhere.
        for delegation in active_delegations().filter(membership=member):
            _revoke(delegation, actor=member, reason="pin_changed")
    return record


# ---------------------------------------------------------------- offline approvals (4.5)

OFFLINE_KEY_DAYS = 7  # ADR-038 default
MESSAGE_PREFIX = "acpos-approval-v1"


def offline_actions():
    """Actions a manager may approve on a till without internet: active rules that allow it."""
    return [
        action
        for action in DEFAULT_POLICIES
        if action in OFFLINE_CAPABLE
        and policy_for(action).is_active
        and policy_for(action).allow_offline
    ]


def approver_roles(action):
    """Names of the roles whose people may approve this action (D-P3: who approves is a
    permission on roles; the rules screen shows them and links to Roles)."""
    if action not in DEFAULT_POLICIES:
        raise _unknown(action)
    return access.roles_holding(DEFAULT_POLICIES[action]["approver_permission"])


def active_delegations():
    return ApprovalDelegation.objects.filter(revoked_at__isnull=True, expires_at__gt=timezone.now())


def _public_key(text):
    try:
        raw = base64.b64decode(text or "", validate=True)
        return Ed25519PublicKey.from_public_bytes(raw)
    except (binascii.Error, ValueError) as error:
        raise DomainError("The till sent a key that cannot be used.", code="invalid_key") from error


def create_delegation(*, actor, device, approver_id, pin, public_key, algorithm="Ed25519"):
    """A manager lets this till approve for them without internet (S6 step 1). They type
    their PIN on the till; the till made a key pair and sends the public key. Wrong PINs are
    counted as at the till prompt, so the calling view commits on its own (non-atomic) and
    this raises after the count is saved."""
    if device is None or not device.register_id:
        raise DomainError("Only a till can keep offline approvals.", code="not_a_till")
    if algorithm != ApprovalDelegation.Algorithm.ED25519:
        raise DomainError("This kind of key is not supported.", code="invalid_key")
    _public_key(public_key)
    approver = accounts.get_membership(approver_id)
    register = device.register
    where = {"branch_id": register.branch_id, "register_id": register.id}
    if approver is None or not approver.is_active or not check(approver, APPROVE, **where):
        raise PermissionDeniedError(
            "This person may not approve at this till.", code="approver_not_allowed"
        )
    actions = offline_actions()
    if not actions:
        raise DomainError(
            "Approving without internet is switched off for every action.",
            code="offline_approvals_off",
        )
    error = None
    with transaction.atomic():
        error = _pin_attempt(
            approver, pin, device=device, actor=actor, branch_id=where["branch_id"]
        )
        if error is None:
            for old in active_delegations().filter(membership=approver, device=device):
                _revoke(old, actor=actor, reason="replaced")
            limit = discount_limit(approver, **where)
            delegation = ApprovalDelegation.objects.create(
                membership=approver,
                device=device,
                algorithm=algorithm,
                public_key=public_key,
                actions=actions,
                limits={DISCOUNT: {"max_percent": None if limit is None else str(limit)}},
                expires_at=timezone.now() + timedelta(days=OFFLINE_KEY_DAYS),
            )
            audit.record(
                action="approval_key.created",
                target_type="approval_delegation",
                target_id=delegation.id,
                actor=approver,
                device=device,
                branch=where["branch_id"],
                after={
                    "device": str(device.id),
                    "actions": actions,
                    "expires_at": delegation.expires_at.isoformat(),
                    "added_by": str(actor.id),
                },
            )
            return delegation
    raise error


def _revoke(delegation, *, actor, reason):
    delegation.revoked_at = timezone.now()
    delegation.revoked_reason = reason
    delegation.save(update_fields=["revoked_at", "revoked_reason", "updated_at"])
    audit.record(
        action="approval_key.revoked",
        target_type="approval_delegation",
        target_id=delegation.id,
        actor=actor,
        device=delegation.device_id,
        after={"reason": reason, "membership": str(delegation.membership_id)},
    )


def revoke_delegation(delegation_id, *, actor, device):
    """Remove an offline key: by its manager, by someone who manages approval rules, or from
    the till that holds it."""
    with transaction.atomic():
        delegation = ApprovalDelegation.objects.select_for_update().filter(pk=delegation_id).first()
        if delegation is None:
            raise DomainError("Unknown offline approval key.", code="not_found", status_code=404)
        allowed = (
            delegation.membership_id == actor.id
            or (device is not None and delegation.device_id == device.id)
            or check(actor, "approvals.policy.manage")
        )
        if not allowed:
            raise PermissionDeniedError("You cannot remove this key.")
        if delegation.revoked_at is None:
            _revoke(delegation, actor=actor, reason="removed")
    return delegation


def list_delegations(actor):
    """Keys still usable: all of them for someone who manages approval rules, else one's own."""
    qs = active_delegations().select_related("membership__user", "device__register")
    if not check(actor, "approvals.policy.manage"):
        qs = qs.filter(membership=actor)
    return qs.order_by("-created_at")


def till_offline_keys(_membership=None, device=None):
    """The offline keys of this till, for /me: the till forgets any key not listed here."""
    if device is None or not device.register_id:
        return []
    rows = (
        active_delegations()
        .filter(device=device)
        .select_related("membership__user")
        .order_by("membership__user__display_name")
    )
    allowed = set(offline_actions())  # a rule changed since the key was made (step 5.2)
    return [
        {
            "id": str(d.id),
            "membership_id": str(d.membership_id),
            "name": d.membership.user.display_name,
            "actions": [a for a in d.actions if a in allowed],
            "limits": d.limits,
            "expires_at": d.expires_at.isoformat(),
        }
        for d in rows
    ]


def offline_message(
    *,
    delegation_id,
    action,
    record_id,
    target_type,
    target_id,
    amount,
    currency,
    percent,
    requested_by,
    signed_at,
):
    """The exact text a till signs (contracts/test-vectors/offline-approval.json). Amount and
    percent are the till's own strings: the server compares them with its figures after
    checking the signature, so no number formatting has to agree."""
    return "\n".join(
        [
            MESSAGE_PREFIX,
            f"delegation:{delegation_id}",
            f"action:{action}",
            f"record:{record_id}",
            f"target:{target_type}:{target_id}",
            f"amount:{amount or ''} {currency}",
            f"percent:{percent or ''}",
            f"requested_by:{requested_by}",
            f"signed_at:{signed_at}",
        ]
    )


def _signed_at(text):
    try:
        value = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return value if value.tzinfo else None


def use_offline(
    ref,
    *,
    action,
    actor,
    requested_by,
    amount,
    currency,
    percent=None,
    target_type,
    target_id,
    record_id,
    made_at,
    received_at,
    device,
    branch_id,
    register_id,
    summary,
):
    """Check an approval signed on a till without internet, when its record arrives (S6
    step 3). Returns (approval request id, None) or (None, reason code). Never raises for a
    bad approval: the record is kept and flagged, as for online approvals (ADR-038).

    `requested_by` is the member id the till signed for (who was signed in); `actor` is who
    the server credits the record to."""
    offline = ref.get("offline") or {}
    delegation = (
        ApprovalDelegation.objects.select_related("membership__user")
        .filter(pk=offline.get("delegation_id"))
        .first()
    )
    if delegation is None:
        return None, "approval_key_unknown"
    message = offline_message(
        delegation_id=delegation.id,
        action=ref.get("action"),
        record_id=record_id,
        target_type=target_type,
        target_id=target_id,
        amount=offline.get("amount"),
        currency=currency,
        percent=offline.get("percent"),
        requested_by=requested_by,
        signed_at=offline.get("signed_at"),
    )
    try:
        _public_key(delegation.public_key).verify(
            base64.b64decode(offline.get("signature") or "", validate=True), message.encode()
        )
    except (InvalidSignature, binascii.Error, ValueError, DomainError):
        return None, "approval_bad_signature"
    if device is None or delegation.device_id != device.id:
        return None, "approval_wrong_till"
    # A key removed before the record arrived no longer counts: a lost till must be revoked.
    if delegation.revoked_at is not None and delegation.revoked_at <= received_at:
        return None, "approval_key_revoked"
    # Judged by when the record was made (an offline till sends later), as for online ones.
    if (
        made_at > delegation.expires_at + CLOCK_ALLOWANCE
        or made_at < delegation.created_at - CLOCK_ALLOWANCE
    ):
        return None, "approval_key_expired"
    if action not in delegation.actions or action not in offline_actions():
        return None, "approval_offline_not_allowed"
    approver = delegation.membership
    where = {"branch_id": branch_id, "register_id": register_id}
    if not approver.is_active or approver.id == actor.id or not check(approver, APPROVE, **where):
        return None, "approver_not_allowed"
    if action == DISCOUNT:
        limit = discount_limit(approver, **where)
        if limit is not None and percent is not None and Decimal(percent) > limit:
            return None, "approver_not_allowed"
    try:
        signed_amount = Decimal(str(offline.get("amount")))
        signed_percent = Decimal(str(offline.get("percent") or "0"))
    except ArithmeticError:
        return None, "approval_mismatch"
    if (amount is not None and Decimal(amount) > signed_amount) or (
        percent is not None and Decimal(percent) > signed_percent
    ):
        return None, "approval_mismatch"
    signature = offline["signature"]
    if ApprovalRequest.objects.filter(signature=signature).exists():
        return None, "approval_used"
    now = timezone.now()
    decided_at = _signed_at(offline.get("signed_at")) or made_at
    request = ApprovalRequest.objects.create(
        action=action,
        status=ApprovalRequest.Status.USED,
        requested_by=actor,
        device=device,
        branch_id=branch_id,
        register_id=register_id,
        amount=amount,
        currency=currency if amount is not None else "",
        target_type=target_type,
        target_id=str(target_id),
        summary=summary[:200],
        after={"discount_percent": str(percent)} if percent is not None else {},
        expires_at=made_at,
        decided_at=decided_at,
        used_at=now,
        delegation=delegation,
        signature=signature,
    )
    ApprovalDecision.objects.create(
        request=request,
        approver=approver,
        decision=ApprovalDecision.Decision.APPROVED,
        channel=ApprovalDecision.Channel.OFFLINE_SIGNED,
        device=device,
        decided_at=decided_at,
    )
    audit.record(
        action="approval.approved",
        target_type="approval_request",
        target_id=request.id,
        actor=approver,
        device=device,
        branch=branch_id,
        after={
            "status": "approved",
            "action": action,
            "amount": format_money(amount, currency) if amount is not None else None,
            "requested_by": str(actor.id),
            "channel": ApprovalDecision.Channel.OFFLINE_SIGNED,
            "delegation": str(delegation.id),
        },
        approval_request_id=request.id,
    )
    audit.record(
        action="approval.used",
        target_type=target_type,
        target_id=target_id,
        actor=actor,
        branch=branch_id,
        approval_request_id=request.id,
    )
    return request.id, None
