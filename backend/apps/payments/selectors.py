"""Read-only queries other modules may use (reporting, step 6.5)."""

from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone

from .models import PaymentAttempt, ProviderRefund, ProviderSettlement

OPEN = (PaymentAttempt.Status.REQUESTED, PaymentAttempt.Status.PENDING)


def _scope(qs, branch_ids, branch_id):
    if branch_ids is not None:
        qs = qs.filter(branch_id__in=branch_ids)
    if branch_id:
        qs = qs.filter(branch_id=branch_id)
    return qs


def _row(a):
    return {
        "id": a.id,
        "at": a.requested_at,
        "verified_at": a.verified_at,
        "branch_id": a.branch_id,
        "register_name": a.register.name,
        "membership_id": a.membership_id,
        "status": a.status,
        "provider": a.provider,
        "message": a.message,
        "channel": a.channel,
        "paid_method": a.paid_method,
        "network": a.network,
        "customer_phone": a.customer_phone_masked,
        "amount": a.amount,
        "currency": a.currency,
        "confirmed_amount": a.confirmed_amount,
        "provider_fee": a.provider_fee,
        "reference": a.reference,
        "provider_reference": a.provider_reference,
        "verification_source": a.verification_source,
        "used_sale_id": a.used_sale_id,
        "attached_by_id": a.attached_by_id,
        "till_timeout_at": a.till_timeout_at,
        "last_checked_at": a.last_checked_at,
    }


def attempts_for_report(*, start, end, branch_ids=None, branch_id=None, status=None):
    """Payments asked for in [start, end), oldest first."""
    qs = PaymentAttempt.objects.filter(requested_at__gte=start, requested_at__lt=end)
    if status:
        qs = qs.filter(status=status)
    qs = _scope(qs, branch_ids, branch_id).select_related("register").order_by("requested_at")
    return [_row(a) for a in qs]


def still_waiting(*, branch_ids=None, branch_id=None, now=None):
    """Payments still open after the till stopped waiting (D6-7), whatever the dates."""
    now = now or timezone.now()
    qs = PaymentAttempt.objects.filter(status__in=OPEN, till_timeout_at__lt=now)
    qs = _scope(qs, branch_ids, branch_id).select_related("register").order_by("requested_at")
    return [_row(a) for a in qs]


# Refunds still needing someone (step 6.4): listed whatever the dates chosen.
REFUND_UNFINISHED = ("awaiting_approval", "to_send", "pending", "needs_attention", "failed")
REFUND_NOT_COUNTED = ("failed", "cancelled")


def refunds_for_report(*, start, end, branch_ids=None, branch_id=None):
    """Refunds through the provider asked for in the period, and every one not finished."""
    qs = ProviderRefund.objects.filter(
        Q(requested_at__gte=start, requested_at__lt=end) | Q(status__in=REFUND_UNFINISHED)
    )
    qs = _scope(qs, branch_ids, branch_id).select_related("attempt").order_by("requested_at")
    return [
        {
            "id": r.id,
            "at": r.requested_at,
            "finished_at": r.finished_at,
            "status": r.status,
            "source": r.source,
            "message": r.message,
            "amount": r.amount,
            "currency": r.currency,
            "reason": r.reason,
            "reference": r.reference,
            "payment_reference": r.attempt.reference,
            "customer_phone": r.attempt.customer_phone_masked,
            "sale_id": r.sale_id,
            "requested_by_id": r.requested_by_id,
            "approved_by_id": r.approved_by_id,
            "decided_by_id": r.decided_by_id,
            "decision_note": r.decision_note,
        }
        for r in qs
    ]


def refunded_by_attempt(attempt_ids):
    """{attempt id: amount refunded or being refunded through the provider}."""
    rows = (
        ProviderRefund.objects.filter(attempt_id__in=list(attempt_ids))
        .exclude(status__in=REFUND_NOT_COUNTED)
        .values("attempt_id")
        .annotate(total=Sum("amount"))
    )
    return {r["attempt_id"]: r["total"] or Decimal(0) for r in rows}


def confirmed_by_reference(references):
    """{reference: row} for the payments named (any status)."""
    qs = PaymentAttempt.objects.filter(reference__in=list(references)).select_related("register")
    return {a.reference: _row(a) for a in qs}


def settlements_for_report(*, start, end):
    """Settlements paid out in [start, end) (pending ones by when they were fetched), each with
    its items. Business-wide: a settlement mixes every branch's payments."""
    qs = (
        ProviderSettlement.objects.filter(settled_at__gte=start, settled_at__lt=end)
        | ProviderSettlement.objects.filter(
            settled_at__isnull=True, fetched_at__gte=start, fetched_at__lt=end
        )
    ).prefetch_related("items")
    return [
        {
            "id": s.id,
            "settlement_id": s.settlement_id,
            "provider": s.provider,
            "status": s.status,
            "settled_at": s.settled_at,
            "currency": s.currency,
            "gross_amount": s.gross_amount,
            "fees": s.fees,
            "net_amount": s.net_amount,
            "items": [
                {
                    "reference": i.reference,
                    "provider_reference": i.provider_reference,
                    "amount": i.amount,
                    "fee": i.fee,
                    "attempt_id": i.attempt_id,
                }
                for i in s.items.all()
            ],
        }
        for s in qs.order_by("settled_at", "settlement_id")
    ]


def settled_references(references):
    """The references among these that appear in any stored settlement."""
    from .models import SettlementItem

    return set(
        SettlementItem.objects.filter(reference__in=list(references)).values_list(
            "reference", flat=True
        )
    )
