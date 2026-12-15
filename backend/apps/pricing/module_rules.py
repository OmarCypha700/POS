"""Why the pricing assistant cannot be turned off now (doc 27 §4.2)."""

from apps.approvals import services as approvals

from .models import PriceRecommendationRun


def pricing_blockers():
    """A run still waiting could be approved on the Approvals screen with the assistant off,
    and then could not be applied. One whose request ran out or was declined is not waiting."""
    requests = PriceRecommendationRun.objects.filter(
        status=PriceRecommendationRun.Status.WAITING_APPROVAL
    ).values_list("approval_request_id", flat=True)
    if any(approvals.request_status(r) in ("pending", "approved") for r in requests):
        return ["A price change is waiting to be approved or applied."]
    return []
