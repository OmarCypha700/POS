"""The reconciliation report of a move (step 9.6, doc 25 §5.5, D9-4).

One report per package applied: what was in it, its checksums, both versions, the counts and
totals on both sides, and every difference. It holds no records, only how many and how much.

The rule: money and stock differences stop a move, whatever anyone says. A difference that
isn't money must be explained, and approved by a staff member and the owner. Anything not
listed below as "not money" is treated as money, so a total added later can't be explained
away by accident.
"""

import hashlib
import json
from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal
from html import escape
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from apps.organisations.models import Branch, Tenant
from apps.platform_core.context import current_tenant_id

from .models import MoveReport

FORMAT = "acpos-move-report"

# Records and totals that are neither money nor stock. Only these can be explained.
NOT_MONEY_RECORDS = ("labels.", "approvals.", "pricing.", "cash_management.drawer_opening")
NOT_MONEY_TOTALS = frozenset(
    {
        "approvals",
        "fee_schedules",
        "pricing_runs_by_status",
        "label_print_jobs",
        "drawer_openings_by_reason",
    }
)
EXPLANATION_FIELDS = ("reason", "staff", "owner", "owner_approved_on")

TOTAL_LABELS = {
    "sales": "Sales",
    "sale_lines_total": "Sale lines",
    "tenders_by_method": "Payments taken",
    "expenses": "Expenses",
    "customer_balances_total": "Owed by customers",
    "customer_ledger_total": "Customer account entries",
    "supplier_balances_total": "Owed to suppliers",
    "supplier_ledger_total": "Supplier account entries",
    "stock_on_hand": "Stock on hand, by item and branch",
    "discounts_total": "Discounts",
    "reversals": "Voids and returns",
    "refunds_by_method": "Refunds",
    "shifts": "Shifts",
    "cash_movements_by_kind": "Cash in and out",
    "stock_movements": "Stock movements",
    "transfers_by_status": "Stock transfers",
    "stocktakes_by_status": "Stocktakes",
    "purchase_orders_by_status": "Purchase orders",
    "goods_received": "Goods received",
    "approvals": "Approvals",
    "provider_payments": "Payments through a provider",
    "provider_refunds": "Refunds through a provider",
    "tenders_by_verification": "How payments were confirmed",
    "settlements": "Provider settlements",
    "fee_schedules": "Fee schedules",
    "pricing_runs_by_status": "Pricing runs",
    "label_print_jobs": "Label print jobs",
    "drawer_openings_by_reason": "Cash drawer openings",
    "by_branch_day": "Each branch, each day",
}

NEXT_STEPS = [
    "The owner signs in with the first password and sets their own.",
    "The owner sets new passwords for their staff.",
    "Managers set their PINs again.",
    "The owner enters the payment provider's keys again, if a provider is used.",
]


# ---------------------------------------------------------------- differences


def difference(check, key, here, expected):
    """One thing that doesn't match. `check` is count, total, audit, ledger or plan."""
    if check == "count":
        money = not key.startswith(NOT_MONEY_RECORDS)
    elif check == "total":
        money = key not in NOT_MONEY_TOTALS
    else:
        money = check != "plan"
    return {
        "id": f"{check}:{key}",
        "check": check,
        "key": key,
        "money": money,
        "here": here,
        "in_package": expected,
    }


def read_explanations(path):
    """{difference id: explanation} from the file staff write, each one complete."""
    if not path:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        for key, entry in data.items():
            missing = [f for f in EXPLANATION_FIELDS if not str(entry.get(f, "")).strip()]
            if missing:
                raise ValueError(f"{key} has no {', '.join(missing)}")
            date.fromisoformat(entry["owner_approved_on"])
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        raise ValueError(f"Cannot use the explanations file: {exc}") from exc
    return data


def judge(differences, explanations):
    """Put each explanation on its difference. Returns (problems, the differences). A move
    passes only when there are no problems."""
    explanations = explanations or {}
    problems, judged = [], []
    for found in differences:
        explanation = explanations.get(found["id"])
        if explanation and not found["money"]:
            found = {**found, "explanation": {f: explanation[f] for f in EXPLANATION_FIELDS}}
        elif found["money"]:
            problems.append(f"{found['id']}: money, stock or records, which stops the move")
        else:
            problems.append(f"{found['id']}: needs an explanation approved by staff and the owner")
        judged.append(found)
    stale = sorted(set(explanations) - {d["id"] for d in differences})
    if stale:
        problems.append(f"Explanations for differences that aren't there: {', '.join(stale)}")
    return problems, judged


# ---------------------------------------------------------------- the report


def file_sha256(source):
    """Of a package given as a path or an open file."""
    digest = hashlib.sha256()
    if hasattr(source, "read"):
        source.seek(0)
        for block in iter(lambda: source.read(1 << 20), b""):
            digest.update(block)
        source.seek(0)
    else:
        with open(source, "rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
    return digest.hexdigest()


def build(manifest, *, package_sha256, result, differences, passed, branches, business, schema):
    """The report of one package, from what reconciling it found."""
    return {
        "format": FORMAT,
        "version": 1,
        "created_at": timezone.now().isoformat(),
        "tenant_id": manifest["tenant_id"],
        "business": business,
        "passed": passed,
        "package": {
            "migration_id": manifest["migration_id"],
            "kind": manifest.get("kind", "full"),
            "exported_at": manifest["exported_at"],
            "format_version": manifest["format_version"],
            "sha256": package_sha256,
            "files": manifest["entities"],
        },
        "source": manifest["source"],
        "destination": {
            "installation_id": settings.INSTALLATION_ID,
            "deployment_mode": settings.DEPLOYMENT_MODE,
            "app_version": getattr(settings, "APP_VERSION", "dev"),
            "schema_version": schema,
        },
        "counts": result["counts"],
        "totals": {"package": manifest["totals"], "here": result["totals"]},
        "branches": branches,
        "differences": differences,
        "audit_trail": "broken" if any(d["check"] == "audit" for d in differences) else "intact",
        "next_steps": NEXT_STEPS,
        "handover": None,
    }


def assess(manifest, source, result, explanations, *, schema, using="default"):
    """Judge what reconciling a package found, and build its report. Call with the business
    in scope, inside the transaction that wrote the records: they may be rolled back next.
    Returns (problems, report)."""
    tenant_id = manifest["tenant_id"]
    problems, differences = judge(result["differences"], explanations)
    name = Tenant.objects.using(using).values_list("name", flat=True).get(pk=tenant_id)
    branches = {
        str(pk): branch
        for pk, branch in Branch.all_tenants.db_manager(using)
        .filter(tenant_id=tenant_id)
        .values_list("pk", "name")
    }
    data = build(
        manifest,
        package_sha256=file_sha256(source),
        result=result,
        differences=differences,
        passed=not problems,
        branches=branches,
        business=name,
        schema=schema,
    )
    return problems, data


def save(data, *, side="destination", using="default"):
    """Keep the report with the business. One per package applied."""
    MoveReport.objects.using(using).update_or_create(
        tenant_id=data["tenant_id"],
        migration_id=data["package"]["migration_id"],
        defaults={"side": side, "data": data},
    )


def latest():
    """The newest report of the business in context, or None."""
    row = MoveReport.objects.filter(tenant_id=current_tenant_id()).order_by("-created_at").first()
    return row.data if row else None


# ---------------------------------------------------------------- reading it


def _flat(key, value):
    """[(label, value)] for one total."""
    label = TOTAL_LABELS.get(key, key)
    if key == "sales":
        return [("Sales: number", value["count"]), ("Sales: amount", value["total"])]
    if key == "expenses":
        return [("Expenses: number", value["count"]), ("Expenses: amount", value["total"])]
    if key == "reversals":
        return [
            ("Voids and returns: number", value["count"]),
            ("Voids and returns: amount", value["refund_total"]),
        ]
    if key == "shifts":
        return [("Shifts: number", value["count"]), ("Shift differences", value["difference"])]
    if key == "provider_payments":
        return [
            ("Payments through a provider: confirmed", value["confirmed_total"]),
            *(
                (f"Payments through a provider: {status}", count)
                for status, count in value["by_status"].items()
            ),
        ]
    if key == "stock_movements":
        return [("Stock movements", value["count"])]
    if isinstance(value, dict):
        return [(f"{label}: {name}", amount) for name, amount in value.items()]
    return [(label, value)]


HEADLINES = (
    "sales",
    "discounts_total",
    "reversals",
    "tenders_by_method",
    "refunds_by_method",
    "provider_payments",
    "expenses",
    "cash_movements_by_kind",
    "shifts",
    "customer_balances_total",
    "supplier_balances_total",
    "stock_movements",
)
BRANCH_METRICS = (
    ("sales.count", "Sales"),
    ("sales.total", "Sales amount"),
    ("reversals.refund_total", "Voids and returns"),
    ("expenses.total", "Expenses"),
    ("shifts.difference", "Shift differences"),
)


def _by_branch(totals):
    out = defaultdict(lambda: defaultdict(Decimal))
    for key, metrics in (totals.get("by_branch_day") or {}).items():
        branch = key.split("|")[0]
        for metric, value in metrics.items():
            out[branch][metric] += Decimal(str(value))
    return out


def _amount(value):
    """4 decimal places are kept; 2 are shown unless more matter."""
    if isinstance(value, str):
        try:
            number = Decimal(value)
        except ArithmeticError:
            return value
        return f"{number:.2f}" if number == round(number, 2) else value
    return "-" if value is None else str(value)


def _figure(metric, value):
    return str(int(value)) if metric.endswith(".count") else _amount(str(value))


def summary(data):
    """The report as a person reads it, for the page and the printed file."""
    package, here = data["totals"]["package"], data["totals"]["here"]
    lines = []
    for key in HEADLINES:
        if key not in package:
            continue
        # The new server's own figures, never the old one's in their place: an empty value
        # is a loss to show, not something to fill in.
        old = dict(_flat(key, package[key]))
        new = dict(_flat(key, here[key])) if key in here else {}
        for label in [*old, *(n for n in new if n not in old)]:
            a, b = old.get(label), new.get(label)
            lines.append(
                {"label": label, "source": _amount(a), "destination": _amount(b), "match": a == b}
            )
    stock = package.get("stock_on_hand") or {}
    stock_here = here.get("stock_on_hand") or {}
    off = sorted(k for k in stock.keys() | stock_here.keys() if stock.get(k) != stock_here.get(k))
    lines.append(
        {
            "label": "Stock on hand: items at branches",
            "source": str(len(stock)),
            "destination": str(len(stock_here)),
            "match": not off,
        }
    )

    old_branches, new_branches = _by_branch(package), _by_branch(here)
    branches = []
    for branch in sorted(old_branches.keys() | new_branches.keys()):
        rows = []
        for metric, label in BRANCH_METRICS:
            a, b = old_branches[branch][metric], new_branches[branch][metric]
            if a or b:
                rows.append(
                    {
                        "label": label,
                        "source": _figure(metric, a),
                        "destination": _figure(metric, b),
                        "match": a == b,
                    }
                )
        branches.append({"name": data["branches"].get(branch, branch), "lines": rows})

    days, days_here = package.get("by_branch_day") or {}, here.get("by_branch_day") or {}
    wrong_days = sorted(
        k for k in days.keys() | days_here.keys() if days.get(k) != days_here.get(k)
    )
    differences = [
        {
            "what": _what(d),
            "source": _short(d["in_package"]),
            "destination": _short(d["here"]),
            "money": d["money"],
            "explanation": d.get("explanation"),
        }
        for d in data["differences"]
    ]
    handover = data.get("handover")
    records = data["counts"].values()
    return {
        "business": data["business"],
        "passed": data["passed"],
        "created_at": data["created_at"],
        "migration_id": data["package"]["migration_id"],
        "kind": data["package"]["kind"],
        "exported_at": data["package"]["exported_at"],
        "package_sha256": data["package"]["sha256"],
        "source_version": data["source"]["app_version"],
        "destination_version": data["destination"]["app_version"],
        "records": {
            "kinds": len(data["counts"]),
            "source": sum(c["package"] for c in records),
            "destination": sum(c["here"] for c in records),
        },
        "lines": lines,
        "branches": branches,
        "branch_days": {
            "compared": len(days.keys() | days_here.keys()),
            "different": [
                f"{data['branches'].get(k.split('|')[0], k)} on {k.split('|')[1]}"
                for k in wrong_days[:50]
            ],
        },
        "other_checks": len([k for k in package if k not in HEADLINES]),
        "audit_trail": data["audit_trail"],
        "differences": differences,
        "handover": handover,
        "next_steps": data["next_steps"],
    }


def _what(found):
    if found["check"] == "count":
        return f"Number of records: {found['key']}"
    if found["check"] == "total":
        return TOTAL_LABELS.get(found["key"], found["key"])
    if found["check"] == "plan":
        return f"Plan: {found['key']}"
    return {"audit": "Audit trail", "ledger": "Account entries"}.get(found["check"], found["id"])


def _short(value):
    if isinstance(value, dict):
        return f"{len(value)} entries" if len(value) > 6 else json.dumps(value, sort_keys=True)
    return _amount(value)


# ---------------------------------------------------------------- the files


def _table(rows):
    body = "".join(
        f"<tr><td>{escape(r['label'])}</td><td>{escape(r['source'])}</td>"
        f"<td>{escape(r['destination'])}</td><td>{'Yes' if r['match'] else 'NO'}</td></tr>"
        for r in rows
    )
    return (
        "<table><thead><tr><th></th><th>Old server</th><th>New server</th><th>Match</th></tr>"
        f"</thead><tbody>{body}</tbody></table>"
    )


def _when(value):
    """An ISO time as people read it: "13 Dec 2026, 15:13 UTC"."""
    try:
        at = datetime.fromisoformat(str(value))
    except ValueError:
        return str(value or "")
    at = at.astimezone(UTC) if at.tzinfo else at
    return f"{at.day} {at:%b %Y, %H:%M} UTC"


def render_html(data):
    """A page to print and keep, on either server. It needs nothing but itself."""
    s = summary(data)
    e = lambda value: escape(str(value))  # noqa: E731
    verdict = "Everything matches." if s["passed"] else "THIS MOVE DID NOT PASS."
    if s["passed"] and s["differences"]:
        verdict = "Money and stock match. The other differences are explained below."
    parts = [
        f"<h1>Move report: {e(s['business'])}</h1><p><strong>{verdict}</strong></p>",
        f"<p>Package {e(s['migration_id'])} ({e(s['kind'])}), exported "
        f"{e(_when(s['exported_at']))}."
        f"<br>Checksum (SHA-256): {e(s['package_sha256'])}<br>Versions: old server "
        f"{e(s['source_version'])}, new server {e(s['destination_version'])}."
        f"<br>Checked {e(_when(s['created_at']))}. Audit trail: {e(s['audit_trail'])}.</p>",
        f"<p>Records of {s['records']['kinds']} kinds: {s['records']['source']} on the old "
        f"server, {s['records']['destination']} on the new one.</p>",
        "<h2>Totals</h2>" + _table(s["lines"]),
        f"<p>{s['other_checks']} further checks are in the file.</p>",
    ]
    for branch in s["branches"]:
        parts.append(f"<h2>{e(branch['name'])}</h2>" + _table(branch["lines"]))
    days = s["branch_days"]
    wrong = "".join(f"<li>{e(d)}</li>" for d in days["different"])
    parts.append(
        f"<p>Each branch compared day by day (days are in UTC): {days['compared']}"
        + (f"; these differ:</p><ul>{wrong}</ul>" if wrong else "; all match.</p>")
    )
    if s["differences"]:
        items = ""
        for d in s["differences"]:
            why = d["explanation"]
            said = (
                f"{e(why['reason'])} Approved by {e(why['staff'])} (Alfa Calix) and "
                f"{e(why['owner'])} on {e(why['owner_approved_on'])}."
                if why
                else "Not explained."
            )
            items += (
                f"<li>{e(d['what'])}: old {e(d['source'])}, new {e(d['destination'])}. {said}</li>"
            )
        parts.append(f"<h2>Differences</h2><ul>{items}</ul>")
    handover = s["handover"]
    if handover:
        notes = "".join(
            f"<li>{e(n['what'])}: {e(n['explanation']['reason'])} Approved by "
            f"{e(n['explanation']['staff'])} and {e(n['explanation']['owner'])} on "
            f"{e(n['explanation']['owner_approved_on'])}.</li>"
            for n in handover["plan_notes"]
        )
        parts.append(
            f"<h2>Opened on the new server</h2><p>{e(_when(handover['at']))}, on the plan "
            f"{e(handover['plan'])}. After the check above, {handover['held_added']} records "
            "that tills sent during the move were added, and "
            f"{handover['held_refused']} were refused and wait for a manager. Sales when it "
            f"opened: {e(handover['sales_after']['count'])}, "
            f"{e(_amount(handover['sales_after']['total']))}.</p>"
        )
        if notes:
            parts.append(f"<ul>{notes}</ul>")
    steps = "".join(f"<li>{e(step)}</li>" for step in s["next_steps"])
    parts.append(f"<h2>What to do next</h2><ol>{steps}</ol>")
    style = (
        "body{font-family:system-ui,sans-serif;max-width:48rem;margin:2rem auto;padding:0 1rem;"
        "color:#111}table{border-collapse:collapse;width:100%}th,td{border:1px solid #bbb;"
        "padding:.25rem .5rem;text-align:left}td+td{text-align:right}h2{font-size:1.1rem}"
        "tr{break-inside:avoid}p{overflow-wrap:anywhere}"
    )
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f"<title>Move report: {e(s['business'])}</title><style>{style}</style></head>"
        f"<body>{''.join(parts)}</body></html>"
    )


def write(data, path):
    """The report as JSON at `path`, and the page to print beside it (.html)."""
    path = Path(path)
    if path.suffix.lower() == ".html":
        raise ValueError("Give the report a .json name: the page is written beside it.")
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    path.with_suffix(".html").write_text(render_html(data), encoding="utf-8")
    return path
