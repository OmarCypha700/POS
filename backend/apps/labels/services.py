"""Label templates, printing and out-of-date labels (step 7.1, doc 22 §5.2–5.4).

Rules:
- Labels are a plan feature (`features.labels`, Paid Mobile POS and up, D7-10).
- Printing for a branch needs `labels.label.print` there; templates need
  `labels.template.manage`.
- The preview and the print are the same PDF. Printing records a job with the price version
  and words of every label, so a reprint is identical and out-of-date labels can be found.
- Nothing is printed when any product does not fit: the problems are listed instead.
"""

import copy

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from apps.audit import services as audit
from apps.catalogue import barcodes as barcode_rules
from apps.catalogue.models import Barcode, Variant
from apps.organisations import selectors as org_selectors
from apps.organisations import services as orgs
from apps.platform_core.errors import DomainError, EntitlementExceeded, PermissionDeniedError
from apps.platform_core.money import format_money
from apps.platform_core.policy import check, scope_branch_ids
from apps.subscriptions import services as subscriptions

from . import layout as layouts
from . import render
from .models import (
    LabelMarkedDone,
    LabelPrintJob,
    LabelPrintLine,
    LabelTemplate,
    LabelTemplateVersion,
)

PRINT = "labels.label.print"
MANAGE = "labels.template.manage"
ENTITLEMENT = "features.labels"
MAX_LINES = 500
MAX_COPIES = 100
MAX_LABELS = 2000
MAX_TEMPLATES = 50
TITLE = "Labels"  # the same for preview and print, so the preview is the very same PDF


def _require_feature():
    if not subscriptions.feature(ENTITLEMENT):
        raise EntitlementExceeded(
            "Your plan does not include printing labels.",
            extra={"entitlement": ENTITLEMENT, "limit": None},
        )


def _currency():
    org = orgs.primary_organisation()
    return org.currency if org else "GHS"


def _business_name():
    org = orgs.primary_organisation()
    return (org.trading_name or org.legal_name) if org else ""


# ---------------------------------------------------------------- templates


def ensure_starters():
    """Every business gets the starter templates the first time it looks at labels. They
    are the system's, so no audit entry; a business's changes to them are audited."""
    if LabelTemplate.objects.exists():
        return
    try:
        with transaction.atomic():
            for code, name, layout in layouts.STARTERS:
                template = LabelTemplate.objects.create(
                    name=name,
                    kind=layout["kind"],
                    starter_code=code,
                )
                _add_version(template, layouts.clean(layout), actor=None)
    except IntegrityError:  # another request made them at the same moment
        pass


def _add_version(template, layout, *, actor):
    number = (template.versions.aggregate(n=Max("number"))["n"] or 0) + 1
    version = LabelTemplateVersion.objects.create(
        template=template, number=number, layout=layout, created_by=actor
    )
    template.current_version = version
    template.kind = layout["kind"]
    template.save(update_fields=["current_version", "kind", "updated_at"])
    return version


def _clean_name(name, exclude_id=None):
    name = " ".join(str(name or "").split())
    if not name:
        raise DomainError("Give the template a name.", code="validation_error")
    if len(name) > 80:
        raise DomainError("A template name can have up to 80 characters.", code="validation_error")
    qs = LabelTemplate.objects.filter(name__iexact=name)
    if exclude_id:
        qs = qs.exclude(pk=exclude_id)
    if qs.exists():
        raise DomainError(
            f"There is already a template called '{name}'.", code="duplicate_label_template"
        )
    return name


def _template_audit(template):
    return {
        "name": template.name,
        "kind": template.kind,
        "is_active": template.is_active,
        "version": template.current_version.number if template.current_version else None,
    }


@transaction.atomic
def create_template(*, actor, name, layout=None, copy_from=None):
    """A new template from a layout, or a copy of another template's current layout."""
    _require_feature()
    ensure_starters()
    if LabelTemplate.objects.count() >= MAX_TEMPLATES:
        raise DomainError(
            f"A business can have up to {MAX_TEMPLATES} label templates.",
            code="too_many_label_templates",
        )
    if copy_from is not None:
        source = LabelTemplate.objects.select_related("current_version").filter(pk=copy_from)
        source = source.first()
        if source is None:
            raise DomainError("Unknown label template.", code="unknown_label_template")
        layout = layout or source.current_version.layout
    if layout is None:
        raise DomainError("Give a layout or a template to copy.", code="validation_error")
    clean = layouts.clean(layout)
    template = LabelTemplate.objects.create(name=_clean_name(name), kind=clean["kind"])
    _add_version(template, clean, actor=actor)
    audit.record(
        action="labels.template_created",
        target_type="label_template",
        target_id=template.id,
        actor=actor,
        after=_template_audit(template),
    )
    return template


@transaction.atomic
def update_template(template_id, *, actor, name=None, layout=None, is_active=None):
    """Rename, archive, or change the layout (a new version; old print jobs keep theirs)."""
    _require_feature()
    template = (
        LabelTemplate.objects.select_for_update(of=("self",))
        .select_related("current_version")
        .filter(pk=template_id)
        .first()
    )
    if template is None:
        raise DomainError("Unknown label template.", code="unknown_label_template")
    before = _template_audit(template)
    fields = []
    if name is not None and name != template.name:
        template.name = _clean_name(name, exclude_id=template.id)
        fields.append("name")
    if is_active is not None and is_active != template.is_active:
        template.is_active = is_active
        fields.append("is_active")
    if fields:
        template.save(update_fields=[*fields, "updated_at"])
    if layout is not None:
        clean = layouts.clean(layout)
        if clean != template.current_version.layout:
            _add_version(template, clean, actor=actor)
    after = _template_audit(template)
    if after != before:
        audit.record(
            action="labels.template_changed",
            target_type="label_template",
            target_id=template.id,
            actor=actor,
            before=before,
            after=after,
        )
    return template


# ---------------------------------------------------------------- printing


def _check_branch(actor, branch_id):
    if not branch_id or not org_selectors.branch_exists(branch_id):
        raise DomainError("Unknown branch.", code="invalid_branch")
    if not check(actor, PRINT, branch_id=branch_id):
        raise PermissionDeniedError("You cannot print labels for this branch.")


def _template_version(template_id):
    template = (
        LabelTemplate.objects.select_related("current_version")
        .filter(pk=template_id, is_active=True)
        .first()
    )
    if template is None:
        raise DomainError("Unknown or archived label template.", code="unknown_label_template")
    return template.current_version


def _clean_lines(lines, layout, start_position):
    if not lines:
        raise DomainError("Choose at least one product.", code="validation_error")
    if len(lines) > MAX_LINES:
        raise DomainError(
            f"Print labels for at most {MAX_LINES} products at a time.", code="too_many_labels"
        )
    merged = {}
    for line in lines:
        copies = int(line.get("copies", 1))
        if not 1 <= copies <= MAX_COPIES:
            raise DomainError(f"Copies must be from 1 to {MAX_COPIES}.", code="validation_error")
        key = str(line["variant"])
        merged[key] = merged.get(key, 0) + copies
    if sum(merged.values()) > MAX_LABELS:
        raise DomainError(f"Print at most {MAX_LABELS} labels at a time.", code="too_many_labels")
    per_page = layouts.per_page(layout)
    if not 1 <= start_position <= per_page:
        raise DomainError(f"Start at a position from 1 to {per_page}.", code="validation_error")
    return merged


def _variants(ids):
    variants = {
        str(v.id): v
        for v in Variant.objects.select_related("product", "current_price").filter(
            pk__in=ids, is_active=True, product__is_active=True
        )
    }
    unknown = [i for i in ids if i not in variants]
    if unknown:
        raise DomainError(
            "Some products are not part of this business or are not for sale.",
            code="unknown_variant",
            extra={"variants": unknown},
        )
    return variants


def _best_barcode(codes):
    """The code to print: a valid EAN-13 first, then UPC-A, EAN-8, then any other."""
    order = {"ean13": 0, "upca": 1, "ean8": 2, "code128": 3}
    printable = [(order[k], c) for c in codes if (k := barcode_rules.kind_of(c))]
    if printable:
        return min(printable)[1]
    return min(codes) if codes else ""  # none can be printed: refused below, with the reason


def _snapshot_lines(merged, layout):
    """Unsaved LabelPrintLines with what each label says now."""
    variants = _variants(list(merged))
    codes = {}
    for variant_id, code in Barcode.objects.filter(
        variant_id__in=list(merged), is_active=True
    ).values_list("variant_id", "code"):
        codes.setdefault(str(variant_id), []).append(code)
    wanted = layout["fields"]["barcode"]["type"]
    show_barcode = layout["fields"]["barcode"]["show"]
    lines, problems = [], []
    for position, (variant_id, copies) in enumerate(merged.items(), start=1):
        v = variants[variant_id]
        code = _best_barcode(codes.get(variant_id, []))
        kind, problem = render.choose_barcode(code, wanted) if code else ("", None)
        if problem and show_barcode:
            problems.append({"variant": variant_id, "name": str(v), "problem": problem})
        price = v.current_price
        lines.append(
            LabelPrintLine(
                position=position,
                variant=v,
                price_version=price,
                copies=copies,
                product_name=v.product.name,
                variant_name="" if v.is_default else v.name,
                unit=v.product.unit,
                sku=v.sku or "",
                price=price.amount if price else None,
                barcode=code,
                barcode_type=kind,
            )
        )
    if problems:
        raise DomainError(
            "Some labels cannot be printed with this template.",
            code="label_does_not_fit",
            extra={"problems": problems},
        )
    return lines


def _items(lines, currency, business_name):
    items = []
    for line in lines:
        item = render.LabelItem(
            key=str(line.variant_id),
            product_name=line.product_name,
            variant_name=line.variant_name,
            unit=line.unit,
            sku=line.sku,
            price=format_money(line.price, currency),
            currency=currency,
            business_name=business_name,
            barcode=line.barcode,
            barcode_type=line.barcode_type or "",
        )
        items.extend([item] * line.copies)
    return items


def _render(layout, lines, start_position, currency, title):
    try:
        pages = render.plan(layout, _items(lines, currency, _business_name()), start_position)
    except render.LabelProblems as problems:
        raise DomainError(
            "Some labels cannot be printed with this template.",
            code="label_does_not_fit",
            extra={
                "problems": [
                    {"variant": p["key"], "name": p["name"], "problem": p["problem"]}
                    for p in problems.problems
                ]
            },
        ) from None
    return render.draw(layout, pages, title=title)


def _prepare(actor, *, template, branch, lines, start_position):
    _require_feature()
    _check_branch(actor, branch)
    version = _template_version(template)
    merged = _clean_lines(lines, version.layout, start_position)
    return version, _snapshot_lines(merged, version.layout)


def preview(*, actor, template, branch, lines, start_position=1):
    """The PDF the print would make. Nothing is recorded."""
    version, snapshot = _prepare(
        actor, template=template, branch=branch, lines=lines, start_position=start_position
    )
    currency = _currency()
    return _render(version.layout, snapshot, start_position, currency, TITLE)


@transaction.atomic
def print_labels(*, actor, template, branch, lines, start_position=1):
    """Record a print job (after checking every label fits) and return it."""
    version, snapshot = _prepare(
        actor, template=template, branch=branch, lines=lines, start_position=start_position
    )
    currency = _currency()
    _render(version.layout, snapshot, start_position, currency, TITLE)  # fits, or refused
    number = (LabelPrintJob.objects.aggregate(n=Max("number"))["n"] or 0) + 1
    job = LabelPrintJob.objects.create(
        number=number,
        template_version=version,
        branch_id=branch,
        start_position=start_position,
        label_count=sum(line.copies for line in snapshot),
        currency=currency,
        printed_by=actor,
    )
    for line in snapshot:  # one by one: save() sets the business (bulk_create would not)
        line.job = job
        line.save()
    audit.record(
        action="labels.printed",
        target_type="label_print_job",
        target_id=job.id,
        actor=actor,
        branch=branch,
        after={
            "number": job.number,
            "products": len(snapshot),
            "labels": job.label_count,
            "template": version.template.name,
            "template_version": version.number,
        },
    )
    return job


# Step 7.5: the label printer's test page, one label per barcode type. The codes are
# well-known valid examples, not products: the hardware session scans each one back.
TEST_CODES = [
    ("ean13", "EAN-13", "4006381333931"),
    ("ean8", "EAN-8", "96385074"),
    ("upca", "UPC-A", "036000291452"),
    ("code128", "Code 128", "ACPOS-TEST-128"),
    ("qr", "QR", "ACPOS TEST QR"),
]


def test_page(*, template):
    """A test page for the label printer at this template's size (doc 22 §5.7): the business
    name, the date and one label per barcode type. Types that don't fit the label are left
    out; nothing is recorded. Returns (pdf bytes, names of the types left out)."""
    _require_feature()
    version = _template_version(template)
    layout = copy.deepcopy(version.layout)
    fields = layout["fields"]
    fields["barcode"]["show"] = True
    fields["variant"]["show"] = True
    fields["product_name"]["show"] = True
    business = _business_name()
    today = timezone.localdate().strftime("%d %b %Y")
    fitting, left_out = [], []
    for kind, name, code in TEST_CODES:
        item = render.LabelItem(
            key=kind,
            product_name=f"Test {name}",
            variant_name=today,
            business_name=business,
            barcode=code,
            barcode_type=kind,
        )
        _parts, problem = render.plan_label(layout, item)
        (left_out if problem else fitting).append(name if problem else item)
    if not fitting:
        raise DomainError(
            "No barcode fits this label: choose a bigger template for the test page.",
            code="label_does_not_fit",
        )
    pages = render.plan(layout, fitting, 1)
    return render.draw(layout, pages, title="Label printer test page"), left_out


def job_pdf(job):
    """The job's PDF again, exactly as printed (its template version and recorded words)."""
    lines = list(job.lines.order_by("position"))
    return _render(
        job.template_version.layout,
        lines,
        job.start_position,
        job.currency,
        TITLE,
    )


# ---------------------------------------------------------------- out of date


def label_status(actor, *, branch=None):
    """Out-of-date and never-printed labels for the branches the actor may print for.
    Rows are (branch, variant) pairs, the most recent price change first."""
    allowed = scope_branch_ids(actor, PRINT)
    branches = list(org_selectors.active_branch_ids() if allowed is None else allowed)
    if branch:
        if str(branch) not in {str(b) for b in branches}:
            raise DomainError("Unknown branch.", code="invalid_branch")
        branches = [branch]
    branches = [str(b) for b in branches]
    variants = list(
        Variant.objects.select_related("product", "current_price").filter(
            is_active=True, product__is_active=True
        )
    )
    latest = {}  # (branch, variant) -> the newest line printed
    for line in (
        LabelPrintLine.objects.filter(job__branch_id__in=branches)
        .select_related("job", "price_version")
        .order_by("job__number", "position")
    ):
        latest[(str(line.job.branch_id), str(line.variant_id))] = line
    done = set(
        (str(b), str(v), str(p))
        for b, v, p in LabelMarkedDone.objects.filter(branch_id__in=branches).values_list(
            "branch_id", "variant_id", "price_version_id"
        )
    )
    out_of_date, never = [], []
    for b in branches:
        for v in variants:
            line = latest.get((b, str(v.id)))
            current = v.current_price
            if line is None:
                never.append(_never_row(b, v))
                continue
            if current is None or line.price_version_id == current.id:
                continue
            # Step 7.7: a price that went back to what the label shows leaves it right.
            if line.price is not None and line.price == current.amount:
                continue
            if (b, str(v.id), str(current.id)) in done:
                continue
            out_of_date.append(_stale_row(b, v, line))
    out_of_date.sort(key=lambda r: r["changed_at"], reverse=True)
    never.sort(key=lambda r: (r["branch"], r["name"].lower()))
    return {
        "out_of_date_count": len(out_of_date),
        "never_printed_count": len(never),
        "out_of_date": out_of_date,
        "never_printed": never,
    }


def _name(variant):
    return variant.product.name if variant.is_default else f"{variant.product.name} {variant.name}"


def _stale_row(branch, variant, line):
    currency = variant.current_price.currency
    return {
        "branch": branch,
        "variant": str(variant.id),
        "product": str(variant.product_id),
        "name": _name(variant),
        "printed_price": format_money(line.price, currency),
        "current_price": format_money(variant.current_price.amount, currency),
        "currency": currency,
        "printed_at": line.job.created_at.isoformat(),
        "print_job": line.job.number,
        "changed_at": variant.current_price.effective_from.isoformat(),
    }


def _never_row(branch, variant):
    current = variant.current_price
    return {
        "branch": branch,
        "variant": str(variant.id),
        "product": str(variant.product_id),
        "name": _name(variant),
        "current_price": format_money(current.amount, current.currency) if current else None,
        "currency": current.currency if current else None,
    }


@transaction.atomic
def mark_done(*, actor, branch, variants, reason=""):
    """Out-of-date labels dealt with without reprinting (for example, written on by hand).
    Only labels that are out of date now are marked; returns how many."""
    _check_branch(actor, branch)
    status = label_status(actor, branch=branch)
    stale = {r["variant"]: r for r in status["out_of_date"]}
    wanted = [str(v) for v in variants]
    chosen = [stale[v] for v in dict.fromkeys(wanted) if v in stale]
    if not chosen:
        raise DomainError("None of these labels is out of date.", code="labels_not_out_of_date")
    current = {
        str(v.id): v.current_price_id
        for v in Variant.objects.filter(pk__in=[r["variant"] for r in chosen])
    }
    reason = " ".join(str(reason or "").split())[:200]
    for r in chosen:
        LabelMarkedDone.objects.create(
            variant_id=r["variant"],
            branch_id=branch,
            price_version_id=current[r["variant"]],
            reason=reason,
            marked_by=actor,
        )
    audit.record(
        action="labels.marked_done",
        target_type="branch",
        target_id=branch,
        actor=actor,
        branch=branch,
        after={"count": len(chosen)},
        reason=reason,
    )
    return len(chosen)
