"""Read-only queries other modules may use (step 3.5)."""

from .models import Sale, SaleRefund, SaleReversal


def _scope(qs, *, branch_ids, branch_id, device_id):
    if branch_ids is not None:
        qs = qs.filter(branch_id__in=branch_ids)
    if branch_id:
        qs = qs.filter(branch_id=branch_id)
    if device_id:
        qs = qs.filter(device_id=device_id)
    return qs


def sales_for_summary(*, start, end, branch_ids=None, branch_id=None, device_id=None):
    """Sales made (device time) in [start, end), in the shape reporting.calc expects. Each line
    carries the product's CURRENT cost price (None if unknown): profit is an estimate."""
    qs = _scope(
        Sale.objects.filter(device_created_at__gte=start, device_created_at__lt=end),
        branch_ids=branch_ids,
        branch_id=branch_id,
        device_id=device_id,
    ).prefetch_related("tenders", "lines__variant")
    return [
        {
            "total": sale.total,
            "discount_total": sale.discount_total,
            "tenders": [
                {"method": t.method, "amount": t.amount, "change": t.change}
                for t in sale.tenders.all()
            ],
            "lines": [
                {
                    "quantity": line.quantity,
                    "line_total": line.line_total,
                    "net_total": line.net_total,
                    "cost_price": line.variant.cost_price,
                }
                for line in sale.lines.all()
            ],
        }
        for sale in qs
    ]


def sale_exists(sale_id):
    """This business has a sale with this id (step 7.7: a drawer opening's sale)."""
    return Sale.objects.filter(pk=sale_id).exists()


def sales_for_shift(shift_id):
    """The sales taken in a till shift (step 4.1): [{"tenders": [{"method", "amount",
    "change"}]}], the shape cash_management.calc expects."""
    qs = Sale.objects.filter(shift_id=shift_id).prefetch_related("tenders")
    return [
        {
            "tenders": [
                {"method": t.method, "amount": t.amount, "change": t.change}
                for t in sale.tenders.all()
            ]
        }
        for sale in qs
    ]


def reversals_for_summary(*, start, end, branch_ids=None, branch_id=None, device_id=None):
    """Voids and returns made (device time) in [start, end), in the shape reporting.calc
    expects (step 4.4). A refund belongs to the day it was given, not the day of the sale."""
    qs = _scope(
        SaleReversal.objects.filter(device_created_at__gte=start, device_created_at__lt=end),
        branch_ids=branch_ids,
        branch_id=branch_id,
        device_id=device_id,
    ).prefetch_related("refunds", "lines__sale_line__variant")
    return [
        {
            "kind": r.kind,
            "refunds": [{"method": f.method, "amount": f.amount} for f in r.refunds.all()],
            "lines": [
                {
                    "quantity": line.quantity,
                    "amount": line.amount,
                    "restock": line.restock,
                    "cost_price": line.sale_line.variant.cost_price,
                }
                for line in r.lines.all()
            ],
        }
        for r in qs
    ]


def refunds_for_shift(shift_id):
    """Refunds given during a till shift (step 4.4): [{"method", "amount"}]. Cash refunds
    come out of that shift's drawer."""
    return [
        {"method": f.method, "amount": f.amount}
        for f in SaleRefund.objects.filter(reversal__shift_id=shift_id)
    ]


# ---------------------------------------------------------------- core reports (step 4.9)


def _period(model, *, start, end, branch_ids, branch_id):
    return _scope(
        model.objects.filter(device_created_at__gte=start, device_created_at__lt=end),
        branch_ids=branch_ids,
        branch_id=branch_id,
        device_id=None,
    )


def sales_for_report(*, start, end, branch_ids=None, branch_id=None):
    """Sales made (device time) in [start, end) with their lines and tenders. Each line carries
    its size and category, and the CURRENT cost price (None if unknown)."""
    qs = (
        _period(Sale, start=start, end=end, branch_ids=branch_ids, branch_id=branch_id)
        .select_related("register", "branch")
        .prefetch_related("tenders", "lines__variant__product__category")
        .order_by("device_created_at", "receipt_no")
    )
    return [
        {
            "id": sale.id,
            "receipt_no": sale.receipt_no,
            "at": sale.device_created_at,
            "branch_id": sale.branch_id,
            "branch_name": sale.branch.name,
            "register_id": sale.register_id,
            "register_name": sale.register.name,
            "membership_id": sale.membership_id,
            "subtotal": sale.subtotal,
            "discount_total": sale.discount_total,
            "total": sale.total,
            "approved": bool(sale.approval_ids),
            "tenders": [
                {"method": t.method, "amount": t.amount, "change": t.change}
                for t in sale.tenders.all()
            ],
            "lines": [
                {
                    "sale_line_id": line.id,
                    "variant_id": line.variant_id,
                    "product_id": line.variant.product_id,
                    "product": line.variant.product.name,
                    "size": line.variant.name,
                    "category_id": line.variant.product.category_id,
                    "category": (
                        line.variant.product.category.name
                        if line.variant.product.category_id
                        else None
                    ),
                    "quantity": line.quantity,
                    "line_total": line.line_total,
                    "net_total": _net(line),
                    "cost_price": line.variant.cost_price,
                }
                for line in sale.lines.all()
            ],
        }
        for sale in qs
    ]


def _net(line):
    """What the line finally cost the customer. Lines from before discounts (step 4.3) were
    stored with net_total 0 and no discount: their net is the line total."""
    if line.net_total == 0 and not line.discount and line.sale_discount_share == 0:
        return line.line_total
    return line.net_total


def reversals_for_report(*, start, end, branch_ids=None, branch_id=None):
    """Voids and returns made (device time) in [start, end), whatever day the sale was."""
    qs = (
        _period(SaleReversal, start=start, end=end, branch_ids=branch_ids, branch_id=branch_id)
        .select_related("sale", "register", "branch")
        .prefetch_related("refunds", "lines__sale_line__variant__product__category")
        .order_by("device_created_at", "receipt_no")
    )
    return [
        {
            "id": r.id,
            "kind": r.kind,
            "receipt_no": r.receipt_no,
            "sale_receipt_no": r.sale.receipt_no,
            "at": r.device_created_at,
            "branch_id": r.branch_id,
            "branch_name": r.branch.name,
            "register_id": r.register_id,
            "register_name": r.register.name,
            "membership_id": r.membership_id,
            "reason": r.reason,
            "approved": bool(r.approval_ids),
            "refund_total": r.refund_total,
            "refunds": [{"method": f.method, "amount": f.amount} for f in r.refunds.all()],
            "lines": [
                {
                    "variant_id": line.sale_line.variant_id,
                    "product": line.sale_line.variant.product.name,
                    "size": line.sale_line.variant.name,
                    "category_id": line.sale_line.variant.product.category_id,
                    "category": (
                        line.sale_line.variant.product.category.name
                        if line.sale_line.variant.product.category_id
                        else None
                    ),
                    "quantity": line.quantity,
                    "amount": line.amount,
                    "restock": line.restock,
                    "cost_price": line.sale_line.variant.cost_price,
                }
                for line in r.lines.all()
            ],
        }
        for r in qs
    ]


def audit_names():
    """Name lookups for the audit log (step 5.3): a sale by its receipt number."""
    return {
        "sale": lambda ids: dict(Sale.objects.filter(pk__in=ids).values_list("id", "receipt_no"))
    }


def recorded_tenders_for_report(*, start, end, branch_ids=None, branch_id=None):
    """Mobile money, card and bank payments the cashier typed in at the till (recorded, not
    checked with a provider), for sales made in [start, end) (step 6.5)."""
    from .models import SaleTender

    qs = (
        _period(Sale, start=start, end=end, branch_ids=branch_ids, branch_id=branch_id)
        .filter(tenders__verification=SaleTender.Verification.RECORDED)
        .distinct()
        .select_related("register")
        .prefetch_related("tenders")
        .order_by("device_created_at", "receipt_no")
    )
    return [
        {
            "at": sale.device_created_at,
            "receipt_no": sale.receipt_no,
            "register_name": sale.register.name,
            "membership_id": sale.membership_id,
            "method": t.method,
            "amount": t.amount - (t.change or 0),
            "reference": t.reference,
        }
        for sale in qs
        for t in sale.tenders.all()
        if t.verification == SaleTender.Verification.RECORDED
    ]


def receipt_numbers(sale_ids):
    """{sale id: receipt number} for the sales named (step 6.5)."""
    ids = {i for i in sale_ids if i}
    return dict(Sale.objects.filter(pk__in=ids).values_list("id", "receipt_no"))


def tenders_for_fees(*, start, end, branch_ids=None, branch_id=None):
    """Money taken at the till for sales made in [start, end), one row per tender, for the
    payment cost report (step 6.6). Credit is left out (no money changed hands) and so is
    anything checked with a provider (that report counts those from the provider's side)."""
    from .models import SaleTender

    counted = (SaleTender.Verification.NOT_REQUIRED, SaleTender.Verification.RECORDED)
    qs = SaleTender.objects.filter(
        sale__in=_period(Sale, start=start, end=end, branch_ids=branch_ids, branch_id=branch_id),
        verification__in=counted,
    ).exclude(method=SaleTender.Method.CREDIT)
    return [
        {"at": at, "method": method, "amount": amount - (change or 0)}
        for at, method, amount, change in qs.values_list(
            "sale__device_created_at", "method", "amount", "change"
        )
    ]
