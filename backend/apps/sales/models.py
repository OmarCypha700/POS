"""Sales recorded from devices (doc 05 §3.5, doc 11 §4.1).

A completed sale is a fact: it is never edited or deleted. Corrections (voids, returns) arrive
in later phases as separate linked records. Ids come from the device, so the same sale keeps
the same id everywhere (ADR-010).
"""

from django.db import models

from apps.platform_core.models import MoneyField, TenantOwnedModel

QUANTITY = {"max_digits": 14, "decimal_places": 3}


class Sale(TenantOwnedModel):
    class Status(models.TextChoices):
        COMPLETED = "completed"

    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    register = models.ForeignKey(
        "organisations.Register", on_delete=models.PROTECT, related_name="+"
    )
    device = models.ForeignKey("accounts.Device", on_delete=models.PROTECT, related_name="+")
    membership = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    receipt_no = models.CharField(max_length=60)
    device_seq = models.PositiveBigIntegerField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.COMPLETED)
    currency = models.CharField(max_length=3)
    subtotal = MoneyField()  # before discounts
    # Step 4.3: everything taken off (line discounts + the whole-sale discount); total is
    # subtotal - discount_total. sale_discount is the whole-sale one as given:
    # {"type": "percent"|"amount", "value": "10", "amount": "3.33"} or {}.
    discount_total = MoneyField(default=0)
    sale_discount = models.JSONField(default=dict, blank=True)
    # Approvals the sale used (step 4.3: a discount above the seller's limit).
    approval_ids = models.JSONField(default=list, blank=True)
    total = MoneyField()
    tendered_total = MoneyField()
    change_total = MoneyField()
    client_totals = models.JSONField(default=dict)  # as sent by the device, for comparison
    device_created_at = models.DateTimeField()  # informational: device clocks are not trusted
    server_received_at = models.DateTimeField()
    inbox_event_id = models.UUIDField(null=True, blank=True)
    customer_id = models.UUIDField(null=True, blank=True)  # customers.Customer (step 3.3)
    shift_id = models.UUIDField(null=True, blank=True)  # cash_management.Shift (step 4.1)
    fiscal_no = models.CharField(max_length=60, blank=True)  # reserved for GRA E-VAT (S11)
    fiscal_status = models.CharField(max_length=20, default="not_applicable")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["device", "device_seq"], name="sale_unique_device_seq")
        ]
        indexes = [
            models.Index(fields=["tenant", "branch", "device_created_at"]),
            models.Index(fields=["tenant", "register", "device_created_at"]),
        ]

    @property
    def policy_branch_id(self):
        return self.branch_id

    @property
    def policy_register_id(self):
        return self.register_id

    def __str__(self):
        return self.receipt_no


class SaleLine(TenantOwnedModel):
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="lines")
    line_no = models.PositiveIntegerField()
    variant = models.ForeignKey("catalogue.Variant", on_delete=models.PROTECT, related_name="+")
    product_name = models.CharField(max_length=200)  # snapshot at time of sale
    quantity = models.DecimalField(**QUANTITY)
    unit_price = MoneyField()
    price_version = models.ForeignKey(
        "catalogue.PriceVersion", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    line_total = MoneyField()  # quantity x unit price, before discounts
    # Step 4.3: the line's own discount as given, {"type", "value", "amount"} or {}, its share
    # of a whole-sale discount, and what the line finally cost (used by returns and reports).
    discount = models.JSONField(default=dict, blank=True)
    sale_discount_share = MoneyField(default=0)
    net_total = MoneyField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["sale", "line_no"], name="sale_line_unique_no")
        ]


class SaleTender(TenantOwnedModel):
    """One way the customer paid. Cash is counted in the drawer. MoMo, card and bank
    transfer are RECORDED, not verified (step 3.1, PRD §7.7): the cashier confirmed the
    payment outside the app. Gateway-verified payments arrive in Phase 6."""

    class Method(models.TextChoices):
        CASH = "cash"
        MOMO = "momo", "Mobile money"
        CARD = "card"
        BANK_TRANSFER = "bank_transfer", "Bank transfer"
        CREDIT = "credit", "On credit"  # owed by the sale's customer (step 3.3)

    class Verification(models.TextChoices):
        NOT_REQUIRED = "not_required"  # cash
        RECORDED = "recorded"  # entered by the cashier; nobody checked it with a provider
        VERIFIED = "verified"  # step 6.3: the provider confirmed it to the server (§5.3)
        NOT_APPLICABLE = "not_applicable"  # credit: no money changed hands

    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="tenders")
    method = models.CharField(max_length=20, choices=Method.choices)
    amount = MoneyField()  # amount handed over
    change = MoneyField()
    reference = models.CharField(max_length=100, blank=True)  # e.g. MoMo transaction id
    # Step 6.3: the provider payment this tender says it was (PaymentAttempt id); kept even
    # when the check failed, so a manager can see what the till claimed.
    payment_attempt_id = models.UUIDField(null=True, blank=True)
    verification = models.CharField(
        max_length=20, choices=Verification.choices, default=Verification.NOT_REQUIRED
    )


class SaleReversal(TenantOwnedModel):
    """A void or a return (step 4.4, doc 16 §4.3). It never changes the sale it reverses: it
    is a new record pointing to it, with the items that came back and the money refunded.
    Like a sale, it is made on a till (maybe offline) and arrives through sync; ids come from
    the device."""

    class Kind(models.TextChoices):
        VOID = "void"  # the whole sale, everything back in stock, every payment refunded
        RETURN = "return"  # some items; each back in stock or written off

    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="reversals")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    register = models.ForeignKey(
        "organisations.Register", on_delete=models.PROTECT, related_name="+"
    )
    device = models.ForeignKey("accounts.Device", on_delete=models.PROTECT, related_name="+")
    membership = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    receipt_no = models.CharField(max_length=60)  # the refund receipt's own number
    device_seq = models.PositiveBigIntegerField()
    currency = models.CharField(max_length=3)
    refund_total = MoneyField()  # what the returned items were worth (server's figure)
    reason = models.CharField(max_length=200)
    approval_ids = models.JSONField(default=list, blank=True)
    shift_id = models.UUIDField(null=True, blank=True)  # the shift the refund came out of
    client_totals = models.JSONField(default=dict)
    device_created_at = models.DateTimeField()
    server_received_at = models.DateTimeField()
    inbox_event_id = models.UUIDField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["device", "device_seq"], name="sale_reversal_unique_device_seq"
            )
        ]
        indexes = [
            models.Index(fields=["tenant", "branch", "device_created_at"]),
            models.Index(fields=["tenant", "shift_id"]),
        ]

    @property
    def policy_branch_id(self):
        return self.branch_id

    @property
    def policy_register_id(self):
        return self.register_id

    def __str__(self):
        return f"{self.kind} {self.receipt_no}"


class SaleReversalLine(TenantOwnedModel):
    reversal = models.ForeignKey(SaleReversal, on_delete=models.PROTECT, related_name="lines")
    sale_line = models.ForeignKey(SaleLine, on_delete=models.PROTECT, related_name="reversal_lines")
    quantity = models.DecimalField(**QUANTITY)
    amount = MoneyField()  # what these items were worth (contracts/test-vectors/reversals.json)
    restock = models.BooleanField(default=True)  # False: written off (damaged, expired)


class SaleRefund(TenantOwnedModel):
    """Money given back. Cash leaves the drawer; MoMo, card and bank refunds are RECORDED,
    not verified (the cashier sent them outside the app); credit reduces what the customer
    owes (D6). No store credit."""

    reversal = models.ForeignKey(SaleReversal, on_delete=models.PROTECT, related_name="refunds")
    method = models.CharField(max_length=20, choices=SaleTender.Method.choices)
    amount = MoneyField()
    reference = models.CharField(max_length=100, blank=True)
    verification = models.CharField(
        max_length=20,
        choices=SaleTender.Verification.choices,
        default=SaleTender.Verification.NOT_REQUIRED,
    )
    # Step 6.4: refunded through the provider, back to this payment. The refund's own status
    # (sent, refunded, failed) is on payments.ProviderRefund (sale_refund_id = this id).
    payment_attempt_id = models.UUIDField(null=True, blank=True)
