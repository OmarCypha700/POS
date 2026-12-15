"""Why Stock transfers cannot be turned off now (doc 27 §4.2)."""

from .models import StockTransfer


def transfer_blockers():
    sent = StockTransfer.objects.filter(status=StockTransfer.Status.SENT).count()
    if not sent:
        return []
    return [f"{sent} transfer{' is' if sent == 1 else 's are'} still in transit."]
