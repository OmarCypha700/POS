"""Read-only queries other modules may use (step 5.3)."""

from .models import GoodsReceipt, PurchaseOrder, Supplier


def audit_names():
    """Name lookups for the audit log: suppliers by name, orders and receipts by number."""

    def named(model, field):
        return lambda ids: dict(model.objects.filter(pk__in=ids).values_list("id", field))

    return {
        "supplier": named(Supplier, "name"),
        "purchase_order": named(PurchaseOrder, "number"),
        "goods_receipt": named(GoodsReceipt, "number"),
    }
