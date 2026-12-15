"""Payments confirmed by a payment provider (step 6.1, doc 21 §5.2, ADR-052).

- A ProviderAccount is the business's own account with a provider. Its keys are encrypted
  with PAYMENTS_KEY and never shown again; money goes to the business, never through us.
- A PaymentAttempt is one request for the customer to pay. It counts as paid only when the
  server asked the provider itself and the provider agreed, for the same amount. A webhook
  only makes that check happen sooner; nothing a phone, a redirect or a till says counts.
- A ProviderEvent is a webhook, stored raw before anything else is done with it. A repeat of
  an event already stored is kept as a duplicate and changes nothing.
"""

from django.db import models
from django.db.models import Q

from apps.platform_core.models import MoneyField, TenantOwnedModel


class ProviderAccount(TenantOwnedModel):
    class Mode(models.TextChoices):
        TEST = "test"
        LIVE = "live"

    class KeySource(models.TextChoices):
        ENTERED = "entered"  # the owner typed it in; kept encrypted, write-only
        SERVER = "server"  # set in the server's environment (dedicated and local servers)

    class Status(models.TextChoices):
        ACTIVE = "active"
        DISABLED = "disabled"  # takes no new payments; payments already asked for still finish

    provider = models.CharField(max_length=30)  # a code from providers.REGISTRY
    mode = models.CharField(max_length=10, choices=Mode.choices)
    display_name = models.CharField(max_length=80)
    credentials = models.TextField()  # encrypted JSON (crypto.py); never sent to anyone
    credentials_hint = models.CharField(max_length=40, blank=True)  # e.g. "sk_test_…a1b2"
    key_source = models.CharField(
        max_length=10, choices=KeySource.choices, default=KeySource.ENTERED
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    created_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_check_ok = models.BooleanField(null=True, blank=True)
    last_check_message = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "provider", "mode"], name="provider_account_one_per_mode"
            )
        ]

    def __str__(self):
        return f"{self.provider} ({self.mode})"


class PaymentAttempt(TenantOwnedModel):
    """The id comes from the till, so asking twice (a retried request) asks once."""

    class Status(models.TextChoices):
        REQUESTED = "requested"  # saved; the provider has not answered yet
        PENDING = "pending"  # the provider is waiting for the customer
        SUCCEEDED = "succeeded"  # the provider confirmed it to the server
        FAILED = "failed"
        CANCELLED = "cancelled"  # by the cashier; still checked, in case the customer paid
        EXPIRED = "expired"  # no answer within CHECK_WINDOW
        MISMATCH = "mismatch"  # the provider confirmed a different amount: a manager checks

    class Source(models.TextChoices):
        SIGNED_WEBHOOK = "signed_webhook"  # a signed webhook, then the server check agreed
        SERVER_CHECK = "server_check"  # the server check alone (till polling, scheduled task)

    account = models.ForeignKey(ProviderAccount, on_delete=models.PROTECT, related_name="+")
    provider = models.CharField(max_length=30)
    reference = models.CharField(max_length=64, unique=True)  # ours, sent to the provider
    provider_reference = models.CharField(max_length=100, blank=True)
    sale_id = models.UUIDField(null=True, blank=True)  # made on the till before the sale ends
    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    register = models.ForeignKey(
        "organisations.Register", on_delete=models.PROTECT, related_name="+"
    )
    device = models.ForeignKey(
        "accounts.Device", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    membership = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )  # who asked
    amount = MoneyField()
    currency = models.CharField(max_length=3)
    channel = models.CharField(max_length=20)  # momo, or link (a checkout page, step 6.3)
    network = models.CharField(max_length=20, blank=True)  # mtn, telecel, airteltigo
    customer_phone_masked = models.CharField(max_length=20, blank=True)  # the full number is
    # sent to the provider once and not kept
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.REQUESTED)
    message = models.CharField(max_length=200, blank=True)  # the provider's latest words
    verification_source = models.CharField(max_length=20, choices=Source.choices, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    confirmed_amount = MoneyField(null=True, blank=True)
    confirmed_currency = models.CharField(max_length=3, blank=True)
    provider_fee = MoneyField(null=True, blank=True)  # as the provider reported it, if it did
    # How the customer paid (momo, card), from the server check. For a checkout link the
    # customer chooses on their phone, so a sale's tender must match this (step 6.3).
    paid_method = models.CharField(max_length=20, blank=True)
    provider_data = models.JSONField(default=dict, blank=True)  # never secrets
    requested_at = models.DateTimeField()
    till_timeout_at = models.DateTimeField()  # D6-7: the till offers other ways to pay
    check_until = models.DateTimeField()  # D6-7: checked with the provider until then
    last_checked_at = models.DateTimeField(null=True, blank=True)
    check_count = models.PositiveIntegerField(default=0)
    cancelled_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # Step 6.5: the sale this payment paid for. Set when a till's sale uses it (6.3), or by a
    # manager attaching a payment that was not used (audited). Until then a succeeded payment
    # is "paid, not used".
    used_sale_id = models.UUIDField(null=True, blank=True)
    used_at = models.DateTimeField(null=True, blank=True)
    attached_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )  # set only when a manager attached it by hand
    attach_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["tenant", "used_sale_id"]),
            models.Index(fields=["tenant", "requested_at"]),
            models.Index(fields=["tenant", "status", "check_until"]),
            models.Index(fields=["tenant", "sale_id"]),
        ]

    @property
    def policy_branch_id(self):
        return self.branch_id

    @property
    def policy_register_id(self):
        return self.register_id


class ProviderEvent(TenantOwnedModel):
    """A webhook as it arrived. The raw body is never changed; `outcome` says what it did."""

    class Outcome(models.TextChoices):
        RECEIVED = "received"  # stored, not processed yet (or processing failed)
        PROCESSED = "processed"  # the server check agreed with it
        CHECK_DISAGREED = "check_disagreed"  # the server check said something else: it won
        DUPLICATE = "duplicate"  # this event was already stored; nothing changed
        BAD_SIGNATURE = "bad_signature"  # not from the provider; nothing changed
        UNMATCHED = "unmatched"  # names no payment of this business
        IGNORED = "ignored"  # an event type we do not act on

    account = models.ForeignKey(ProviderAccount, on_delete=models.PROTECT, related_name="+")
    provider = models.CharField(max_length=30)
    event_id = models.CharField(max_length=150)  # the provider's, or a hash of the body
    event_type = models.CharField(max_length=80, blank=True)
    reference = models.CharField(max_length=100, blank=True)
    raw_body = models.TextField()
    signature_header = models.CharField(max_length=500, blank=True)
    signature_valid = models.BooleanField()
    signature_detail = models.CharField(max_length=200, blank=True)
    received_at = models.DateTimeField()
    outcome = models.CharField(max_length=20, choices=Outcome.choices)
    outcome_detail = models.CharField(max_length=300, blank=True)
    duplicate_of = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    attempt = models.ForeignKey(
        PaymentAttempt, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            # Only genuine events count for "seen before": a forged event cannot use up the id
            # of a real one that arrives later.
            models.UniqueConstraint(
                fields=["account", "event_id"],
                condition=Q(signature_valid=True, duplicate_of__isnull=True),
                name="provider_event_once",
            )
        ]
        indexes = [models.Index(fields=["tenant", "received_at"])]


class ProviderSettlement(TenantOwnedModel):
    """What the provider says it paid into the business's own account, as the provider
    reported it (step 6.5). A copy of the provider's record: fetched again, it is updated only
    if the provider changed it, and the change is audited. Our payments are never changed to
    make them match; differences are listed (reporting)."""

    account = models.ForeignKey(ProviderAccount, on_delete=models.PROTECT, related_name="+")
    provider = models.CharField(max_length=30)
    settlement_id = models.CharField(max_length=100)  # the provider's
    status = models.CharField(max_length=40)  # the provider's word, e.g. success, pending
    settled_at = models.DateTimeField(null=True, blank=True)
    currency = models.CharField(max_length=3)
    gross_amount = MoneyField()
    fees = MoneyField(null=True, blank=True)  # only as the provider reported them
    net_amount = MoneyField()
    payment_count = models.PositiveIntegerField(default=0)
    fetched_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["account", "settlement_id"], name="provider_settlement_once"
            )
        ]
        indexes = [models.Index(fields=["tenant", "settled_at"])]


class SettlementItem(TenantOwnedModel):
    """One payment in a settlement, as the provider listed it."""

    settlement = models.ForeignKey(
        ProviderSettlement, on_delete=models.CASCADE, related_name="items"
    )
    reference = models.CharField(max_length=100, blank=True)  # ours, as the provider gives it
    provider_reference = models.CharField(max_length=100, blank=True)
    amount = MoneyField()
    fee = MoneyField(null=True, blank=True)
    attempt = models.ForeignKey(
        PaymentAttempt, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )  # the payment with that reference, if this business has one


class ProviderRefund(TenantOwnedModel):
    """Money sent back through the provider for a payment it confirmed (step 6.4, doc 21 §5.4).

    Made from a till's void or return that chose "Refund through <provider>", or by a manager
    for a payment that was not used (§5.5). It is sent only once approved: by the approval
    rules the void or return already went through, or by a manager. Its status is the
    provider's, checked by the server; it is never marked done when it is not.
    """

    class Status(models.TextChoices):
        AWAITING_APPROVAL = "awaiting_approval"  # the void or return needed an approval it lacked
        TO_SEND = "to_send"  # approved; the provider has not accepted it yet (or was unreachable)
        PENDING = "pending"  # the provider accepted it and is processing it
        NEEDS_ATTENTION = "needs_attention"  # the provider needs the customer's bank details
        PROCESSED = "processed"  # the provider says the money went back
        FAILED = "failed"  # the provider refused or could not do it: a manager deals with it
        CANCELLED = "cancelled"  # a manager decided not to send it (e.g. refunded by hand)

    class Source(models.TextChoices):
        REVERSAL = "reversal"  # a void or return at a till
        NOT_USED = "not_used"  # a manager, for a payment that was on no sale

    attempt = models.ForeignKey(PaymentAttempt, on_delete=models.PROTECT, related_name="refunds")
    account = models.ForeignKey(ProviderAccount, on_delete=models.PROTECT, related_name="+")
    provider = models.CharField(max_length=30)
    reference = models.CharField(max_length=64, unique=True)  # ours, sent to the provider
    provider_refund_id = models.CharField(max_length=100, blank=True)
    source = models.CharField(max_length=20, choices=Source.choices)
    status = models.CharField(max_length=20, choices=Status.choices)
    message = models.CharField(max_length=200, blank=True)  # the provider's latest words
    amount = MoneyField()
    currency = models.CharField(max_length=3)
    reason = models.CharField(max_length=200)
    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    sale_id = models.UUIDField(null=True, blank=True)
    reversal_id = models.UUIDField(null=True, blank=True)  # sales.SaleReversal
    sale_refund_id = models.UUIDField(null=True, blank=True, unique=True)  # sales.SaleRefund
    requested_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    approval_ids = models.JSONField(default=list, blank=True)  # from the void or return
    approved_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )  # a manager, when not covered by the void's or return's own approval
    decided_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )  # who cancelled it
    decision_note = models.CharField(max_length=200, blank=True)
    provider_data = models.JSONField(default=dict, blank=True)  # never secrets
    requested_at = models.DateTimeField()
    sent_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    check_count = models.PositiveIntegerField(default=0)

    class Meta:
        indexes = [
            models.Index(fields=["tenant", "status"]),
            models.Index(fields=["tenant", "requested_at"]),
        ]

    @property
    def policy_branch_id(self):
        return self.branch_id
