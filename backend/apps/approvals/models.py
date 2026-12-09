"""Approvals (step 4.2, doc 16 §3, doc 05 §7, ADR-025).

Some actions need a second person: a supervisor or manager approves a refund or a void
before it happens. An ApprovalPolicy says when an action needs approval and who may give it.
The till asks (ApprovalRequest); a manager decides, by entering their PIN on that till or
from their own device (ApprovalDecision, never edited). An approved request is used once, by
the action it was asked for, within a few minutes.

Before and after values travel with the request, so every decision records what was asked,
by whom, who approved it, how, when and why.
"""

from django.db import models

from apps.platform_core.models import (
    AppendOnlyModel,
    AppendOnlyQuerySet,
    AppendOnlyTenantManager,
    MoneyField,
    TenantOwnedModel,
)


class ApprovalPolicy(TenantOwnedModel):
    """When an action needs approval. A business without a row for an action uses the
    default in services.DEFAULT_POLICIES; the first change creates the row."""

    action = models.CharField(max_length=60)
    is_active = models.BooleanField(default=True)  # False: never needs approval
    # Approval is needed when the amount is MORE than this. 0 = every time.
    threshold_amount = MoneyField(null=True, blank=True)
    # Voids only: the same cashier may void their own sale within this many minutes.
    grace_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    approver_permission = models.CharField(max_length=100)
    allow_offline = models.BooleanField(default=True)  # used from step 4.5
    # Step 4.6 (D12): stocktakes also need approval when more than this share (percent) of
    # the counted items differ. None: not used by this action.
    threshold_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    # Step 5.2: how long a request waits for a decision, and how long an approval stays
    # usable, in minutes. None: the default for the action (services.DEFAULT_POLICIES).
    pending_minutes = models.PositiveIntegerField(null=True, blank=True)
    approved_minutes = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "action"], name="approval_policy_unique")
        ]

    def __str__(self):
        return f"policy {self.action}"


class ApprovalRequest(TenantOwnedModel):
    class Status(models.TextChoices):
        PENDING = "pending"
        APPROVED = "approved"
        DECLINED = "declined"
        USED = "used"
        CANCELLED = "cancelled"
        # Expired is worked out from expires_at, not stored (see services.effective_status).

    action = models.CharField(max_length=60)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    requested_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    device = models.ForeignKey(
        "accounts.Device", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    branch = models.ForeignKey(
        "organisations.Branch", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    register = models.ForeignKey(
        "organisations.Register",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    amount = MoneyField(null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True)
    target_type = models.CharField(max_length=40, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    summary = models.CharField(max_length=200)  # what the approver reads
    before = models.JSONField(default=dict, blank=True)
    after = models.JSONField(default=dict, blank=True)
    reason = models.CharField(max_length=200, blank=True)  # the requester's reason
    expires_at = models.DateTimeField()
    decided_at = models.DateTimeField(null=True, blank=True)
    used_at = models.DateTimeField(null=True, blank=True)
    # Step 4.5: an approval a manager signed on a till without internet. The request is made
    # when the record arrives, already used. One signature approves one thing, once.
    delegation = models.ForeignKey(
        "approvals.ApprovalDelegation",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    signature = models.CharField(max_length=120, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["tenant", "status", "created_at"]),
            models.Index(fields=["tenant", "branch", "created_at"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "signature"],
                condition=~models.Q(signature=""),
                name="approval_signature_used_once",
            )
        ]

    @property
    def policy_branch_id(self):
        return self.branch_id

    @property
    def policy_register_id(self):
        return self.register_id

    def __str__(self):
        return f"approval {self.action} ({self.status})"


class ApprovalDecision(AppendOnlyModel, TenantOwnedModel):
    """Who decided, how and why. Never edited (ADR-032)."""

    class Decision(models.TextChoices):
        APPROVED = "approved"
        DECLINED = "declined"

    class Channel(models.TextChoices):
        SAME_TILL_PIN = "same_till_pin"  # the manager typed their PIN on the asking till
        REMOTE = "remote"  # from the manager's own signed-in device
        OFFLINE_SIGNED = "offline_signed"  # step 4.5

    request = models.ForeignKey(ApprovalRequest, on_delete=models.PROTECT, related_name="decisions")
    approver = models.ForeignKey("accounts.Membership", on_delete=models.PROTECT, related_name="+")
    decision = models.CharField(max_length=10, choices=Decision.choices)
    channel = models.CharField(max_length=20, choices=Channel.choices)
    device = models.ForeignKey(
        "accounts.Device", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    reason = models.CharField(max_length=200, blank=True)
    decided_at = models.DateTimeField()

    objects = AppendOnlyTenantManager()
    all_tenants = models.Manager.from_queryset(AppendOnlyQuerySet)()

    class Meta:
        base_manager_name = "all_tenants"


class ManagerPin(TenantOwnedModel):
    """A manager's approval PIN (D13): 4 to 6 digits, hashed like a password. Five wrong
    tries lock it for 15 minutes."""

    membership = models.OneToOneField(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    pin_hash = models.CharField(max_length=200)
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)


class ApprovalDelegation(TenantOwnedModel):
    """A manager's key for approving on one till without internet (step 4.5, ADR-038, S6).

    The till makes the key pair when the manager types their PIN on it (online). It keeps the
    private key only wrapped with a key derived from that PIN; the server keeps the public
    key. Offline, the manager's PIN unlocks the key and the till signs what is approved; the
    server checks the signature when the record arrives. A key is for one manager on one
    till, for some actions, and expires (7 days). It is revoked when the manager changes
    their PIN, when someone removes it, or when a newer key replaces it."""

    class Algorithm(models.TextChoices):
        ED25519 = "Ed25519"

    membership = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    device = models.ForeignKey("accounts.Device", on_delete=models.PROTECT, related_name="+")
    algorithm = models.CharField(max_length=20, choices=Algorithm.choices)
    public_key = models.CharField(max_length=100)  # base64, raw key bytes
    actions = models.JSONField(default=list)  # what it may approve
    limits = models.JSONField(default=dict)  # {"sales.discount": {"max_percent": "10.00"}}
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=40, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["tenant", "device", "revoked_at"]),
            models.Index(fields=["tenant", "membership", "revoked_at"]),
        ]

    def __str__(self):
        return f"offline approval key ({self.membership_id} on {self.device_id})"
