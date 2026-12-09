"""Suppliers and purchasing (step 4.7, doc 16 D10 and D11).

- A **purchase order** is a note of what was asked for: draft, then ordered, then partly or
  fully received (or closed with the rest no longer expected, or cancelled before anything
  arrived). It moves no stock and no money.
- **Goods received** are what actually arrived. Each line adds a `receipt` stock movement at
  the branch, and the receipt adds one entry to the supplier's ledger for what is owed, in
  the same transaction, linked both ways (PRD §7.5). The variant's cost price becomes the
  latest received cost (D11); each movement keeps its own unit cost.
- The **supplier ledger** is append-only (ADR-032): goods received and an opening balance add
  to what the business owes; a payment takes it off. `Supplier.balance` is a projection kept
  in the same transaction and must always equal the ledger sum (tested). Payments are
  recorded, not sent: the money moves outside the app.
"""

from django.db import models

from apps.platform_core.models import (
    AppendOnlyModel,
    AppendOnlyQuerySet,
    AppendOnlyTenantManager,
    MoneyField,
    TenantOwnedModel,
)

QUANTITY = {"max_digits": 14, "decimal_places": 3}


class Supplier(TenantOwnedModel):
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.CharField(max_length=200, blank=True)
    note = models.CharField(max_length=300, blank=True)
    is_active = models.BooleanField(default=True)
    balance = MoneyField(default=0)  # projection of the ledger; positive = the business owes

    class Meta:
        indexes = [models.Index(fields=["tenant", "name"])]

    def __str__(self):
        return self.name


class PurchaseOrder(TenantOwnedModel):
    class Status(models.TextChoices):
        DRAFT = "draft"
        ORDERED = "ordered"
        PARTLY_RECEIVED = "partly_received"
        RECEIVED = "received"
        CLOSED = "closed"  # partly received; the rest is no longer expected
        CANCELLED = "cancelled"  # nothing received

    number = models.CharField(max_length=20)  # PO-000001, per business
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="orders")
    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    note = models.CharField(max_length=300, blank=True)
    expected_on = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    ordered_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="purchase_order_number")
        ]
        indexes = [models.Index(fields=["tenant", "status", "created_at"])]

    @property
    def policy_branch_id(self):
        return self.branch_id

    def __str__(self):
        return f"purchase order {self.number}"


class PurchaseOrderLine(TenantOwnedModel):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="lines")
    variant = models.ForeignKey("catalogue.Variant", on_delete=models.PROTECT, related_name="+")
    quantity_ordered = models.DecimalField(**QUANTITY)
    quantity_received = models.DecimalField(default=0, **QUANTITY)  # sum of receipt lines
    unit_cost = MoneyField(null=True, blank=True)  # the price agreed, if known

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["order", "variant"], name="purchase_order_line_unique")
        ]


class GoodsReceipt(TenantOwnedModel):
    number = models.CharField(max_length=20)  # GR-000001, per business
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="receipts")
    branch = models.ForeignKey("organisations.Branch", on_delete=models.PROTECT, related_name="+")
    purchase_order = models.ForeignKey(
        PurchaseOrder, on_delete=models.PROTECT, null=True, blank=True, related_name="receipts"
    )
    supplier_invoice_no = models.CharField(max_length=60, blank=True)
    note = models.CharField(max_length=300, blank=True)
    total = MoneyField()  # sum of quantity x unit cost
    currency = models.CharField(max_length=3)
    received_by = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    received_at = models.DateTimeField()
    ledger_entry = models.OneToOneField(
        "SupplierLedgerEntry",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="goods_receipt",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="goods_receipt_number")
        ]
        indexes = [models.Index(fields=["tenant", "received_at"])]

    @property
    def policy_branch_id(self):
        return self.branch_id

    def __str__(self):
        return f"goods received {self.number}"


class GoodsReceiptLine(TenantOwnedModel):
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.PROTECT, related_name="lines")
    variant = models.ForeignKey("catalogue.Variant", on_delete=models.PROTECT, related_name="+")
    order_line = models.ForeignKey(
        PurchaseOrderLine, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    quantity = models.DecimalField(**QUANTITY)
    unit_cost = MoneyField()
    stock_movement = models.OneToOneField(
        "inventory.StockMovement", on_delete=models.PROTECT, related_name="+"
    )


class SupplierLedgerEntry(AppendOnlyModel, TenantOwnedModel):
    class Kind(models.TextChoices):
        OPENING_BALANCE = "opening_balance"
        GOODS_RECEIVED = "goods_received"
        PAYMENT = "payment"

    class Method(models.TextChoices):
        CASH = "cash"
        MOMO = "momo"
        BANK_TRANSFER = "bank_transfer"
        CHEQUE = "cheque"
        OTHER = "other"

    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="ledger")
    seq = models.PositiveBigIntegerField(db_index=True, editable=False)  # strict order
    kind = models.CharField(max_length=20, choices=Kind.choices)
    amount = MoneyField()  # + adds to what is owed, - takes it off
    balance_after = MoneyField()
    currency = models.CharField(max_length=3)
    method = models.CharField(max_length=20, choices=Method.choices, blank=True)
    reference = models.CharField(max_length=100, blank=True)  # invoice or payment reference
    note = models.CharField(max_length=300, blank=True)
    membership = models.ForeignKey(
        "accounts.Membership", on_delete=models.PROTECT, related_name="+"
    )
    occurred_on = models.DateField()  # the date on the invoice or of the payment
    recorded_at = models.DateTimeField()

    objects = AppendOnlyTenantManager()
    all_tenants = models.Manager.from_queryset(AppendOnlyQuerySet)()

    class Meta:
        base_manager_name = "all_tenants"
        indexes = [models.Index(fields=["supplier", "seq"])]
