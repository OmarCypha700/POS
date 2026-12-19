"""Bulk item import from a CSV file.

Two steps share one set of checks: `check_rows` reads the file and reports, row by row, what
would be created or what is wrong, and writes nothing. `import_rows` runs the same checks
and, only if every row is fine, creates everything in one transaction (all or nothing, as
for moving a business, ADR-061). Lives above catalogue and inventory because a row can
carry opening stock.

Accepts CSV or Excel (.xlsx; first sheet). Columns (header names are not case sensitive; extra columns are ignored):
name*, price*, category, unit, sku, barcodes (separate several with ;), cost_price,
track_stock (yes/no), opening_stock.
"""

import csv
import io
from decimal import Decimal

from django.db import transaction
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from apps.catalogue import barcodes as barcode_rules
from apps.catalogue import services as catalogue
from apps.catalogue.models import Barcode, Category, Product, Variant
from apps.platform_core.errors import DomainError
from apps.platform_core.money import format_money, validate_money, validate_quantity
from apps.subscriptions import services as subscriptions

from . import services as inventory

MAX_ROWS = 2000
MAX_BYTES = 1_000_000
MAX_XLSX_BYTES = 5_000_000
COLUMNS = [
    "name",
    "price",
    "category",
    "unit",
    "sku",
    "barcodes",
    "cost_price",
    "track_stock",
    "opening_stock",
]
EXAMPLES = [
    ["Milo 400g", "35.00", "Drinks", "each", "MILO-400", "6001234567899;6001234567882", "28.50", "yes", "24"],
    ["Loose rice", "12.00", "Grocery", "kg", "", "", "9.00", "yes", "50"],
]
TEXT_COLUMNS = {"sku", "barcodes"}  # kept as text in Excel so leading zeros survive
CSV_TYPE = "text/csv; charset=utf-8"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_YES = {"yes", "y", "true", "1"}
_NO = {"no", "n", "false", "0"}


def _cell(value):
    """A spreadsheet cell as text. Numbers lose a trailing .0 so a barcode typed as a number
    stays 6001234567899 (a leading zero lost in Excel cannot be recovered: keep the column
    as text, as the template does)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def table_from_csv(text):
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise DomainError("This file is too large (1 MB at most).", code="import_too_large")
    text = text.lstrip("\ufeff")
    first = text.split("\n", 1)[0]
    delimiter = ";" if first.count(";") > first.count(",") else ","
    return [list(r) for r in csv.reader(io.StringIO(text), delimiter=delimiter)]


def table_from_xlsx(data):
    if len(data) > MAX_XLSX_BYTES:
        raise DomainError("This file is too large (5 MB at most).", code="import_too_large")
    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise DomainError(
            "This is not an Excel (.xlsx) file we can read. Save it as .xlsx or CSV.",
            code="import_unreadable",
        ) from None
    sheet = book.worksheets[0]
    table = []
    for row in sheet.iter_rows(values_only=True):
        table.append([_cell(c) for c in row])
        if len(table) > MAX_ROWS + 50:
            break
    book.close()
    return table


def _read(table):
    """Rows (dicts keyed by our column names) from a table whose first row names columns."""
    if not table:
        raise DomainError("The file is empty.", code="import_empty")
    names = [str(h).strip().lower().replace(" ", "_") for h in table[0]]
    missing = [c for c in ("name", "price") if c not in names]
    if missing:
        raise DomainError(
            f"The first row must name the columns. Missing: {', '.join(missing)}.",
            code="import_columns",
        )
    rows = []
    for number, cells in enumerate(table[1:], start=2):
        if not any(str(c).strip() for c in cells):
            continue  # blank line
        row = {n: (str(cells[i]).strip() if i < len(cells) else "") for i, n in enumerate(names)}
        row["_line"] = number
        rows.append(row)
    if not rows:
        raise DomainError("The file has no items in it.", code="import_empty")
    if len(rows) > MAX_ROWS:
        raise DomainError(
            f"At most {MAX_ROWS} items at a time; this file has {len(rows)}. Split it.",
            code="import_too_many",
        )
    return rows


def _split_codes(value):
    return [c.strip() for c in value.replace("|", ";").split(";") if c.strip()]


def _check_row(row, *, currency, seen_skus, seen_codes):
    """Check one row on its own and against the rest of the file. Blank cells come back as
    None (an update leaves them alone; a new item gets the default). Returns (values or
    None, [problems])."""
    problems = []

    def attempt(label, fn):
        try:
            return fn()
        except DomainError as error:
            problems.append(f"{label}: {error.detail}")
            return None

    name = " ".join(row.get("name", "").split())
    if not name:
        problems.append("Name is empty.")
    elif len(name) > 200:
        problems.append("Name is longer than 200 characters.")

    price = None
    if row.get("price"):
        price = attempt("Price", lambda: validate_money(row["price"], currency, field="Price"))

    cost = None
    if row.get("cost_price"):
        cost = attempt(
            "Cost price", lambda: validate_money(row["cost_price"], currency, field="Cost price")
        )

    unit = row.get("unit") or None
    if unit and len(unit) > 20:
        problems.append("Unit is longer than 20 characters.")

    flag = row.get("track_stock", "").lower()
    if flag and flag not in _YES | _NO:
        problems.append("Track stock must be yes or no.")
    track_stock = None if not flag else flag not in _NO

    stock = None
    if row.get("opening_stock"):
        stock = attempt(
            "Opening stock",
            lambda: validate_quantity(
                row["opening_stock"], field="Opening stock", allow_negative=False
            ),
        )
        if track_stock is False and stock:
            problems.append("Opening stock given for an item that does not track stock.")

    sku = row.get("sku") or None
    if sku:
        if len(sku) > 64:
            problems.append("SKU is longer than 64 characters.")
        elif sku.lower() in seen_skus:
            problems.append(f"SKU '{sku}' is used again on line {seen_skus[sku.lower()]}.")
        else:
            seen_skus[sku.lower()] = row["_line"]

    codes = _split_codes(row.get("barcodes", ""))
    if len(codes) > 20:
        problems.append("More than 20 barcodes.")
    for code in codes:
        if len(code) > 64:
            problems.append(f"Barcode '{code}' is longer than 64 characters.")
        elif barcode_rules.problem_with(code):
            problems.append(barcode_rules.problem_with(code))
        elif code in seen_codes:
            problems.append(f"Barcode '{code}' is used again on line {seen_codes[code]}.")
        else:
            seen_codes[code] = row["_line"]

    category = " ".join(row.get("category", "").split())
    if len(category) > 60:
        problems.append("Category is longer than 60 characters.")

    if problems:
        return None, problems
    return {
        "name": name,
        "price": price,
        "cost_price": cost,
        "unit": unit,
        "sku": sku,
        "barcodes": codes,
        "track_stock": track_stock,
        "opening_stock": stock,
        "category": category,
    }, []


def _find_existing(values, mode, by_sku, by_code):
    """(variant or None, problem or None). In add mode any match is a problem; in update mode
    one match is the item to change and two different matches are a problem."""
    found = {}
    if values["sku"] and values["sku"] in by_sku:
        found[by_sku[values["sku"]].id] = (by_sku[values["sku"]], f"SKU '{values['sku']}'")
    for code in values["barcodes"]:
        if code in by_code:
            found.setdefault(by_code[code].id, (by_code[code], f"barcode '{code}'"))
    if not found:
        return None, None
    if mode == "add":
        _, what = next(iter(found.values()))
        return None, f"The {what} is already used by an item in your catalogue."
    if len(found) > 1:
        return None, "The SKU and barcodes belong to different items in your catalogue."
    variant, what = next(iter(found.values()))
    if not variant.is_default:
        name = variant.product.name
        return None, f"The {what} belongs to a variant of '{name}'; edit variants on screen."
    return variant, None


def _changes(values, variant, *, currency, categories, current_codes, can_see_cost, has_history):
    """What a row changes on an existing item: (apply dict, [shown changes], [problems],
    [warnings]). Blank cells change nothing."""
    product = variant.product
    apply, shown, problems, warnings = {}, [], [], []

    def show(label, old, new):
        shown.append(f"{label}: {old if old not in (None, '') else '(none)'} → {new}")

    if values["name"] != product.name:
        apply["name"] = values["name"]
        show("name", product.name, values["name"])
    if values["price"] is not None:
        old = variant.current_price.amount if variant.current_price else None
        if old is None or old != values["price"]:
            apply["price"] = values["price"]
            show("price", format_money(old, currency), format_money(values["price"], currency))
    if values["category"]:
        have = product.category.name if product.category else ""
        if have.lower() != values["category"].lower():
            apply["category"] = values["category"]
            show("category", have, values["category"])
    if values["unit"] and values["unit"] != product.unit:
        apply["unit"] = values["unit"]
        show("unit", product.unit, values["unit"])
    if values["cost_price"] is not None:
        if not can_see_cost:
            problems.append("You cannot set cost prices.")
        elif variant.cost_price is None or variant.cost_price != values["cost_price"]:
            apply["cost_price"] = values["cost_price"]
            show(
                "cost",
                format_money(variant.cost_price, currency),
                format_money(values["cost_price"], currency),
            )
    if values["track_stock"] is not None and values["track_stock"] != product.track_stock:
        apply["track_stock"] = values["track_stock"]
        show("counts stock", "yes" if product.track_stock else "no",
             "yes" if values["track_stock"] else "no")
    if values["sku"] and values["sku"] != variant.sku:
        apply["sku"] = values["sku"]
        show("SKU", variant.sku, values["sku"])
    added = [c for c in values["barcodes"] if c not in current_codes]
    if added:
        apply["barcodes"] = [*current_codes, *added]
        show("new barcodes", "", ", ".join(added))
    if values["opening_stock"]:
        if has_history:
            warnings.append("It already has stock history here, so the stock was left as it is.")
        else:
            apply["opening_stock"] = values["opening_stock"]
            show("opening stock", "", str(values["opening_stock"].normalize()))
    return apply, shown, problems, warnings


def check_rows(table, *, can_see_cost, branch=None, mode="add"):
    """Read and check the file. Writes nothing. Returns a report dict. mode "add" only adds
    new items (an item that exists is a problem); "update" also changes items found by SKU
    or barcode, leaving blank cells alone."""
    rows = _read(table)
    currency = catalogue._currency()
    categories = {c.name.lower(): c for c in Category.objects.all()}
    variants = list(
        Variant.objects.select_related("product__category", "current_price").prefetch_related(
            "barcodes"
        )
    )
    by_sku = {v.sku: v for v in variants if v.sku}
    by_code = {}
    codes_of = {}
    for v in variants:
        codes_of[v.id] = sorted(b.code for b in v.barcodes.all() if b.is_active)
        for code in codes_of[v.id]:
            by_code[code] = v
    existing_names = {n.lower() for n in Product.objects.values_list("name", flat=True)}
    with_history = set()
    if branch is not None:
        from .models import StockMovement

        with_history = set(
            StockMovement.objects.filter(branch=branch).values_list("variant_id", flat=True)
        )
    seen_skus, seen_codes = {}, {}

    items, errors, warnings = [], [], []
    new_categories = []
    for row in rows:
        values, problems = _check_row(
            row, currency=currency, seen_skus=seen_skus, seen_codes=seen_codes
        )
        variant = None
        if values is not None:
            variant, problem = _find_existing(values, mode, by_sku, by_code)
            if problem:
                problems.append(problem)
        if values is not None and not problems:
            if variant is None:
                if values["price"] is None:
                    problems.append("Price is empty.")
                if values["cost_price"] is not None and not can_see_cost:
                    problems.append("You cannot set cost prices.")
                if values["opening_stock"] and branch is None:
                    problems.append("Opening stock needs a branch to be chosen.")
            else:
                if values["opening_stock"] and branch is None:
                    problems.append("Opening stock needs a branch to be chosen.")
        if problems:
            errors.append({"line": row["_line"], "name": row.get("name", ""), "problems": problems})
            continue
        values["line"] = row["_line"]
        if variant is None:
            values["action"] = "create"
            values["changes"] = []
            if values["name"].lower() in existing_names:
                warnings.append(
                    {
                        "line": row["_line"],
                        "name": values["name"],
                        "message": "An item with this name already exists; this adds another.",
                    }
                )
        else:
            apply, shown, more, notes = _changes(
                values,
                variant,
                currency=currency,
                categories=categories,
                current_codes=codes_of[variant.id],
                can_see_cost=can_see_cost,
                has_history=variant.id in with_history,
            )
            if more:
                errors.append(
                    {"line": row["_line"], "name": row.get("name", ""), "problems": more}
                )
                continue
            for note in notes:
                warnings.append({"line": row["_line"], "name": values["name"], "message": note})
            values["action"] = "update" if apply else "unchanged"
            values["changes"] = shown
            values["variant_id"] = str(variant.id)
            values["apply"] = apply
            values["opening_stock"] = apply.get("opening_stock")
        key = values["category"].lower()
        if key and key not in categories and key not in {c.lower() for c in new_categories}:
            new_categories.append(values["category"])
        items.append(values)

    creates = sum(1 for i in items if i["action"] == "create")
    if not errors:
        active = Product.objects.filter(is_active=True).count()
        try:
            if creates:
                subscriptions.check_limit("limits.products", active + creates - 1)
        except DomainError as error:
            errors.append({"line": None, "name": "", "problems": [str(error.detail)]})
        if len(categories) + len(new_categories) > catalogue.MAX_CATEGORIES:
            errors.append(
                {
                    "line": None,
                    "name": "",
                    "problems": [
                        f"The file would take you over {catalogue.MAX_CATEGORIES} categories."
                    ],
                }
            )
    return {
        "mode": mode,
        "rows": len(rows),
        "items": items,
        "errors": errors,
        "warnings": warnings,
        "new_categories": new_categories,
        "created": creates,
        "updated": sum(1 for i in items if i["action"] == "update"),
        "unchanged": sum(1 for i in items if i["action"] == "unchanged"),
        "with_opening_stock": sum(1 for i in items if i["opening_stock"]),
    }


def _apply_update(item, *, actor, branch, categories):
    variant = Variant.objects.select_related("product").get(pk=item["variant_id"])
    product = variant.product
    apply = dict(item["apply"])
    price = apply.pop("price", None)
    stock = apply.pop("opening_stock", None)
    if "category" in apply:
        apply["category"] = categories[apply["category"].lower()].id
    if apply:
        catalogue.update_product(product, actor=actor, **apply)
    if price is not None:
        catalogue.change_price(product, actor=actor, amount=price, reason="Item import")
    if stock:
        inventory.set_opening_stock(actor=actor, variant=variant, branch=branch, quantity=stock)


@transaction.atomic
def import_rows(table, *, actor, can_see_cost, branch=None, mode="add"):
    """Create (and, in update mode, change) every item in the file, or none. Raises
    DomainError (code import_has_errors) carrying the report when any row is wrong."""
    report = check_rows(table, can_see_cost=can_see_cost, branch=branch, mode=mode)
    if report["errors"]:
        raise DomainError(
            "Some rows need fixing. Nothing was imported.",
            code="import_has_errors",
            extra={"report": _plain(report)},
        )
    categories = {c.name.lower(): c for c in Category.objects.all()}
    for name in report["new_categories"]:
        categories[name.lower()] = catalogue.create_category(actor=actor, name=name)
    typed_skus = [item["sku"] for item in report["items"] if item["sku"]]
    for item in report["items"]:
        if item["action"] == "update":
            _apply_update(item, actor=actor, branch=branch, categories=categories)
        elif item["action"] == "create":
            category = categories.get(item["category"].lower())
            product = catalogue.create_product(
                actor=actor,
                name=item["name"],
                price=item["price"],
                unit=item["unit"] or "each",
                sku=item["sku"],
                reserved_skus=typed_skus,
                barcodes=item["barcodes"],
                cost_price=item["cost_price"],
                track_stock=item["track_stock"] is not False,
                category=category.id if category else None,
            )
            if item["opening_stock"]:
                inventory.set_opening_stock(
                    actor=actor,
                    variant=catalogue.default_variant(product),
                    branch=branch,
                    quantity=item["opening_stock"],
                )
    return report


def _plain(report):
    """The report as JSON-safe data: Decimals as text, and without the internal `apply`."""
    out = dict(report)
    out["items"] = [
        {k: (str(v) if isinstance(v, Decimal) else v) for k, v in item.items() if k != "apply"}
        for item in report["items"]
    ]
    return out


def plain_report(report):
    return _plain(report)


# ---------------------------------------------------------------- files out (same columns)


def to_csv(table):
    out = io.StringIO()
    csv.writer(out, lineterminator="\r\n").writerows(table)
    return "\ufeff" + out.getvalue()  # the mark lets Excel read UTF-8


def to_xlsx(table, sheet_name="Items"):
    book = Workbook()
    sheet = book.active
    sheet.title = sheet_name
    for column, name in enumerate(COLUMNS, start=1):
        if name in TEXT_COLUMNS:
            sheet.column_dimensions[sheet.cell(row=1, column=column).column_letter].width = 28
    for r, row in enumerate(table, start=1):
        for c, value in enumerate(row, start=1):
            cell = sheet.cell(row=r, column=c, value=value)
            if COLUMNS[c - 1] in TEXT_COLUMNS:
                cell.number_format = "@"
            if r == 1:
                cell.font = Font(bold=True)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def template_table():
    return [COLUMNS, *EXAMPLES]


def export_table(*, can_see_cost, branch=None):
    """Every active product's default variant in the import columns. Opening stock holds
    what is on hand at `branch` now. Extra sizes are not included."""
    from .models import StockLevel

    currency = catalogue._currency()
    on_hand = {}
    if branch is not None:
        on_hand = dict(StockLevel.objects.filter(branch=branch).values_list("variant_id", "on_hand"))
    codes = {}
    for variant_id, code in Barcode.objects.filter(is_active=True).order_by("code").values_list(
        "variant_id", "code"
    ):
        codes.setdefault(variant_id, []).append(code)
    table = [COLUMNS]
    variants = (
        Variant.objects.filter(is_default=True, product__is_active=True)
        .select_related("product__category", "current_price")
        .order_by("product__name")
    )
    for v in variants:
        p = v.product
        table.append(
            [
                p.name,
                format_money(v.current_price.amount, currency) if v.current_price else "",
                p.category.name if p.category else "",
                p.unit,
                v.sku or "",
                ";".join(codes.get(v.id, [])),
                format_money(v.cost_price, currency) if can_see_cost and v.cost_price is not None else "",
                "yes" if p.track_stock else "no",
                format(on_hand[v.id].normalize(), "f") if p.track_stock and v.id in on_hand else "",
            ]
        )
    return table
