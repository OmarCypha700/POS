"""Pricing assistant (step 6.7, doc 21 §5.7, doc 05 §9).

- **Run:** products or categories (or all), a strategy, the payment mix with the business's
  own fee schedules, rounding, a minimum margin, a largest increase and exclusions. Each run
  is saved and its suggestions never change (calc.suggest does the arithmetic).
- **Ask to apply:** the chosen changes go to the approvals engine as one request
  (`pricing.price_change`). It always needs approval, and never by the person who ran it.
- **On approval** a new price version is written for each change, naming the run and the
  approval in the audit log, and tills get it at their next sync. A price changed by hand
  since the run is left as it is, never overwritten.

Planning, not a surcharge: one price for every way of paying (PRD §7.8).
"""

from decimal import Decimal

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.approvals import services as approvals
from apps.audit import services as audit
from apps.catalogue import selectors as catalogue
from apps.catalogue import services as catalogue_services
from apps.organisations import selectors as org_selectors
from apps.platform_core.errors import DomainError, NotFoundError, PermissionDeniedError
from apps.platform_core.money import format_money, minor_units
from apps.platform_core.policy import check, scope_branch_ids

from . import calc
from . import services as fees
from .models import PriceRecommendationLine, PriceRecommendationRun

RUN = "pricing.recommendation.run"
APPROVE = approvals.PRICE_CHANGE_APPROVE
ROUNDINGS = [Decimal(x) for x in ("0.01", "0.05", "0.10", "0.50", "1.00")]
Status = PriceRecommendationRun.Status
LineStatus = PriceRecommendationLine.Status


def _invalid(message, field):
    return DomainError(message, code="invalid_value", extra={"field": field})


def _optional_percent(value, field, *, low=Decimal(0), high=Decimal(1000)):
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value))
    except ArithmeticError:
        raise _invalid("Type a number.", field) from None
    if not number.is_finite() or not low <= number <= high:
        raise _invalid(f"Give a % from {low} to {high}.", field)
    return number.quantize(Decimal("0.01"))


def _fees_text(schedule, currency):
    if schedule is None:
        return "no fee"
    text = f"{schedule.rate_percent.normalize():f} % + {format_money(schedule.fixed, currency)}"
    if schedule.minimum is not None:
        text += f", at least {format_money(schedule.minimum, currency)}"
    if schedule.cap is not None:
        text += f", at most {format_money(schedule.cap, currency)}"
    return text


def _mix(parts, currency):
    """[(weight, schedule or None)] for calc, and what to store with the run."""
    if not parts or len(parts) > fees.MAX_MIX:
        raise _invalid(f"Give between 1 and {fees.MAX_MIX} ways of paying.", "mix")
    weights, stored = [], []
    for i, part in enumerate(parts):
        share = fees.share_percent(part.get("share_percent"), f"mix.{i}.share_percent")
        schedule = fees.get_schedule(part["schedule"]) if part.get("schedule") else None
        weights.append((share / 100, schedule))
        stored.append(
            {
                "schedule": str(schedule.pk) if schedule else None,
                "label": str(part.get("label") or "")[:80],
                "share_percent": str(share),
                "fees": _fees_text(schedule, currency),
            }
        )
    if sum(w for w, _ in weights) != 1:
        raise _invalid("The shares must add up to 100 %.", "mix")
    return weights, stored


def weights_of(run):
    return [
        (
            Decimal(p["share_percent"]) / 100,
            fees.get_schedule(p["schedule"]) if p["schedule"] else None,
        )
        for p in run.mix
    ]


def get_run(run_id, *, lock=False):
    qs = (
        PriceRecommendationRun.objects.select_for_update()
        if lock
        else PriceRecommendationRun.objects
    )
    run = qs.filter(pk=run_id).first()
    if run is None:
        raise NotFoundError("No such pricing run.")
    return run


def _ids(values, field):
    try:
        return sorted({str(v) for v in values or []})
    except TypeError:
        raise _invalid("Give a list.", field) from None


@transaction.atomic
def create_run(
    *,
    actor,
    strategy,
    mix,
    mix_source="",
    product_ids=(),
    category_ids=(),
    excluded_product_ids=(),
    all_products=False,
    change_percent=None,
    target_margin_percent=None,
    min_margin_percent=None,
    max_increase_percent=None,
    rounding=Decimal("0.10"),
):
    currency = fees._currency()
    if strategy not in PriceRecommendationRun.Strategy.values:
        raise _invalid("Choose a way to set the prices.", "strategy")
    change_percent = _optional_percent(change_percent, "change_percent", low=Decimal(-90))
    if strategy == calc.CHANGE_PERCENT and change_percent is None:
        raise _invalid("Say by how much %.", "change_percent")
    target = _optional_percent(target_margin_percent, "target_margin_percent", high=Decimal(95))
    minimum = _optional_percent(min_margin_percent, "min_margin_percent", high=Decimal(95))
    most = _optional_percent(max_increase_percent, "max_increase_percent")
    rounding = Decimal(str(rounding))
    if rounding not in ROUNDINGS:
        raise _invalid("Round to 0.01, 0.05, 0.10, 0.50 or 1.00.", "rounding")
    product_ids = _ids(product_ids, "product_ids")
    category_ids = _ids(category_ids, "category_ids")
    excluded = _ids(excluded_product_ids, "excluded_product_ids")
    if not (all_products or product_ids or category_ids):
        raise _invalid("Choose products or categories.", "product_ids")
    weights, stored_mix = _mix(mix, currency)
    variants = catalogue.variants_for_pricing(
        product_ids=product_ids,
        category_ids=category_ids,
        all_products=all_products,
        excluded=excluded,
    )
    if not variants:
        raise _invalid("No products on sale match.", "product_ids")
    if len(variants) > catalogue.MAX_PRICING_VARIANTS:
        raise _invalid(
            f"Choose at most {catalogue.MAX_PRICING_VARIANTS} products and sizes at a time.",
            "product_ids",
        )
    number = (PriceRecommendationRun.objects.aggregate(n=Max("number"))["n"] or 0) + 1
    run = PriceRecommendationRun.objects.create(
        number=number,
        strategy=strategy,
        change_percent=change_percent,
        target_margin_percent=target,
        min_margin_percent=minimum,
        max_increase_percent=most,
        rounding=rounding,
        mix=stored_mix,
        mix_source=(mix_source or "")[:200],
        product_ids=product_ids,
        category_ids=category_ids,
        excluded_product_ids=excluded,
        all_products=bool(all_products),
        currency=currency,
        ran_by=actor,
        ran_at=timezone.now(),
    )
    places = minor_units(currency)
    counts = {s: 0 for s in LineStatus.values}
    lines = []
    for v in variants:
        result = calc.suggest(
            old=v["price"],
            cost=v["cost"],
            mix=weights,
            strategy=strategy,
            change_percent=change_percent,
            target_margin_percent=target,
            min_margin_percent=minimum,
            max_increase_percent=most,
            step=rounding,
            places=places,
        )
        counts[result["status"]] += 1
        good = v["cost"] is not None and v["cost"] > 0
        lines.append(
            PriceRecommendationLine(
                tenant_id=run.tenant_id,  # bulk_create skips save()
                run=run,
                variant=v["variant"],
                product_id=v["product_id"],
                name=v["name"][:310],
                old_price=v["price"],
                old_price_version_id=v["price_version_id"],
                cost=v["cost"],
                new_price=result["price"],
                margin_before=(
                    calc.margin_after_fees(v["price"], v["cost"], weights)
                    if good and v["price"]
                    else None
                ),
                margin_after=(
                    calc.margin_after_fees(result["price"], v["cost"], weights)
                    if good and result["price"]
                    else None
                ),
                status=result["status"],
                why=result["why"],
            )
        )
    PriceRecommendationLine.objects.bulk_create(lines)
    audit.record(
        action="pricing.run_created",
        target_type="price_run",
        target_id=run.id,
        actor=actor,
        after={
            "number": run.number,
            "strategy": strategy,
            "changes": counts[LineStatus.CHANGE],
            "same": counts[LineStatus.SAME],
            "left_out": counts[LineStatus.LEFT_OUT],
        },
    )
    return run


def _request_branch(actor):
    """Prices belong to the whole business, but an approval request names a branch (approvers
    are found by it): the asker's own branch, or the business's first one."""
    branches = scope_branch_ids(actor, "approvals.request.create")
    if branches:
        return sorted(str(b) for b in branches)[0]
    if branches is None:
        return org_selectors.first_branch_id()
    raise PermissionDeniedError("You cannot ask for approvals.")


def _refresh_waiting(run):
    """A request that expired or was handled elsewhere frees the run to be asked again."""
    if run.status != Status.WAITING_APPROVAL:
        return run
    status = approvals.request_status(run.approval_request_id)
    if status in ("expired", "cancelled"):
        run.status = Status.READY
        run.save(update_fields=["status", "updated_at"])
        PriceRecommendationLine.objects.filter(run=run).update(selected=False)
    elif status == "declined":  # declined on the approvals screen
        run.status = Status.DECLINED
        run.save(update_fields=["status", "updated_at"])
    return run


@transaction.atomic
def ask_to_apply(run_id, *, actor, line_ids, reason, device=None):
    run = _refresh_waiting(get_run(run_id, lock=True))
    if run.status != Status.READY:
        raise DomainError(
            f"This run is {run.get_status_display().lower()}.", code="price_run_not_ready"
        )
    reason = (reason or "").strip()
    if not reason:
        raise _invalid("Say why the prices should change.", "reason")
    wanted = set(_ids(line_ids, "line_ids"))
    lines = list(run.lines.filter(status=LineStatus.CHANGE))
    chosen = [line for line in lines if str(line.pk) in wanted]
    if not chosen or len(chosen) != len(wanted):
        raise _invalid("Choose the suggested changes to apply.", "line_ids")
    request, _policy = approvals.create_request(
        actor=actor,
        device=device,
        action=approvals.PRICE_CHANGE,
        summary=f"Pricing assistant run {run.number}: {len(chosen)} new prices",
        branch_id=_request_branch(actor),
        target_type="price_run",
        target_id=run.id,
        after={
            "run": run.number,
            "changes": len(chosen),
            "examples": [
                {
                    "name": line.name,
                    "old": format_money(line.old_price, run.currency),
                    "new": format_money(line.new_price, run.currency),
                }
                for line in chosen[:5]
            ],
        },
        reason=reason,
    )
    PriceRecommendationLine.objects.filter(pk__in=[line.pk for line in chosen]).update(
        selected=True
    )
    run.status = Status.WAITING_APPROVAL
    run.approval_request_id = request.id
    run.asked_by, run.asked_at, run.reason = actor, timezone.now(), reason[:200]
    run.save()
    audit.record(
        action="pricing.run_asked",
        target_type="price_run",
        target_id=run.id,
        actor=actor,
        after={"number": run.number, "changes": len(chosen)},
        reason=reason,
        approval_request_id=request.id,
    )
    return run


def _may_approve(run, approver):
    if approver.id in (run.ran_by_id, run.asked_by_id):
        raise DomainError(
            "Someone other than the person who ran it must approve these prices.",
            code="self_approval",
        )
    # D6-9: prices are business-wide, so the approver holds the right for the whole business.
    if scope_branch_ids(approver, APPROVE) is not None:
        raise PermissionDeniedError(
            "Only someone who sets prices for the whole business may approve this."
        )


@transaction.atomic
def approve_run(run_id, *, approver, device=None, reason=""):
    """Approve and apply at once."""
    run = _refresh_waiting(get_run(run_id, lock=True))
    if run.status != Status.WAITING_APPROVAL:
        raise DomainError("This run is not waiting for approval.", code="price_run_not_waiting")
    _may_approve(run, approver)
    if approvals.request_status(run.approval_request_id) == "pending":
        approvals.decide_remote(
            run.approval_request_id,
            approver=approver,
            decision="approved",
            device=device,
            reason=reason,
        )
    return _apply(run, actor=approver, approver=approver, note=reason)


@transaction.atomic
def apply_run(run_id, *, actor):
    """Apply a run approved on the approvals screen."""
    run = get_run(run_id, lock=True)
    if run.status != Status.WAITING_APPROVAL:
        raise DomainError("This run is not waiting for approval.", code="price_run_not_waiting")
    if not (check(actor, RUN) or check(actor, APPROVE)):
        raise PermissionDeniedError("You may not apply prices.")
    approver = approvals.approved_by(run.approval_request_id)
    if approver is None:
        raise DomainError("It has not been approved yet.", code="approval_not_approved")
    _may_approve(run, approver)
    return _apply(run, actor=actor, approver=approver)


def _apply(run, *, actor, approver, note=""):
    approvals.use(
        run.approval_request_id,
        action=approvals.PRICE_CHANGE,
        actor=actor,
        target_type="price_run",
        target_id=run.id,
    )
    applied = kept = 0
    reason = f"Suggested by the pricing assistant, run {run.number}: {run.reason}"[:200]
    for line in run.lines.filter(selected=True).select_related("variant"):
        variant = catalogue.get_variant(line.variant_id)
        current = variant.current_price if variant else None
        if (
            variant is None
            or not variant.is_active
            or ((current.id if current else None) != line.old_price_version_id)
        ):
            now = format_money(current.amount, run.currency) if current else "none"
            line.apply_note = f"The price changed since the run (now {now}); left as it is."
            line.save(update_fields=["apply_note", "updated_at"])
            kept += 1
            continue
        version = catalogue_services.change_variant_price(
            variant,
            actor=approver,
            amount=line.new_price,
            reason=reason,
            approval_request_id=run.approval_request_id,
            note={"price_run": run.number, "ran_by": str(run.ran_by_id)},
        )
        line.applied_price_version_id = version.id
        line.save(update_fields=["applied_price_version_id", "updated_at"])
        applied += 1
    run.status = Status.APPLIED
    run.decided_by, run.decided_at = approver, timezone.now()
    run.decision_note = (note or "")[:200]
    run.applied_count = applied
    run.save()
    audit.record(
        action="pricing.run_applied",
        target_type="price_run",
        target_id=run.id,
        actor=actor,
        after={"number": run.number, "applied": applied, "left_as_they_are": kept},
        approval_request_id=run.approval_request_id,
    )
    return run


@transaction.atomic
def decline_run(run_id, *, approver, device=None, reason=""):
    run = get_run(run_id, lock=True)
    if run.status != Status.WAITING_APPROVAL:
        raise DomainError("This run is not waiting for approval.", code="price_run_not_waiting")
    _may_approve(run, approver)
    reason = (reason or "").strip()
    if not reason:
        raise _invalid("Say why.", "reason")
    approvals.decide_remote(
        run.approval_request_id,
        approver=approver,
        decision="declined",
        device=device,
        reason=reason,
    )
    run.status = Status.DECLINED
    run.decided_by, run.decided_at, run.decision_note = approver, timezone.now(), reason[:200]
    run.save()
    audit.record(
        action="pricing.run_declined",
        target_type="price_run",
        target_id=run.id,
        actor=approver,
        after={"number": run.number},
        reason=reason,
        approval_request_id=run.approval_request_id,
    )
    return run


@transaction.atomic
def withdraw_run(run_id, *, actor):
    """Take back the request to choose again; the run itself is unchanged."""
    run = get_run(run_id, lock=True)
    if run.status != Status.WAITING_APPROVAL:
        raise DomainError("This run is not waiting for approval.", code="price_run_not_waiting")
    if approvals.request_status(run.approval_request_id) == "approved":
        raise DomainError("It is approved already: apply it.", code="price_run_approved")
    approvals.withdraw(run.approval_request_id, actor=actor)
    run.status = Status.READY
    run.save(update_fields=["status", "updated_at"])
    PriceRecommendationLine.objects.filter(run=run).update(selected=False)
    audit.record(
        action="pricing.run_withdrawn",
        target_type="price_run",
        target_id=run.id,
        actor=actor,
        after={"number": run.number},
        approval_request_id=run.approval_request_id,
    )
    return run


def view(run):
    """The run as the screen shows it, its waiting request brought up to date."""
    return _refresh_waiting(run)
