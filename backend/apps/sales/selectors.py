"""Read-only queries other modules may use (step 3.5)."""

from .models import Sale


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
            "tenders": [
                {"method": t.method, "amount": t.amount, "change": t.change}
                for t in sale.tenders.all()
            ],
            "lines": [
                {
                    "quantity": line.quantity,
                    "line_total": line.line_total,
                    "cost_price": line.variant.cost_price,
                }
                for line in sale.lines.all()
            ],
        }
        for sale in qs
    ]
