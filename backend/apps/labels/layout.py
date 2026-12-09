"""Label template layouts: checking them, and the starter templates (step 7.1, doc 22 §5.2).

A layout is built with a form, not drawn freehand:

    {
      "kind": "sheet" | "roll",
      "page": {"width_mm", "height_mm"},          # A4 for sheets; the label itself for rolls
      "label": {"width_mm", "height_mm"},
      "columns", "rows",                           # 1 × 1 for rolls
      "margin_top_mm", "margin_left_mm", "gap_x_mm", "gap_y_mm",
      "padding_mm",                                # inside each label
      "dpi": 203 | 300 | null,                     # the label printer's; null for A4 sheets
      "fields": {
        "business_name": {"show", "size"},  "product_name": {"show", "size"},
        "variant": {"show", "size"},        "price": {"show", "size"},
        "unit": {"show", "size"},           "sku": {"show", "size"},
        "text": {"show", "size", "value"},
        "barcode": {"show", "type", "height_mm", "digits"}
      }
    }

Sizes are in points (1/72 inch), lengths in millimetres. The starter sheet sizes are common
A4 label stock; the business measures its own sheets and copies a template to adjust it.
"""

import copy
from decimal import Decimal, InvalidOperation

from apps.platform_core.errors import DomainError

TEXT_FIELDS = ["business_name", "product_name", "variant", "price", "unit", "sku", "text"]
BARCODE_TYPES = ["auto", "ean13", "upca", "ean8", "code128", "qr"]
DPIS = [203, 300]
A4 = {"width_mm": 210, "height_mm": 297}
MIN_FONT, MAX_FONT = 4, 40
MAX_TEXT = 60


def _fields(*, business=6, name=8, variant=7, price=12, unit=6, sku=0, barcode_height=8):
    def text(size):
        return {"show": size > 0, "size": size or 6}

    return {
        "business_name": text(business),
        "product_name": text(name),
        "variant": text(variant),
        "price": text(price),
        "unit": text(unit),
        "sku": text(sku),
        "text": {"show": False, "size": 6, "value": ""},
        "barcode": {
            "show": barcode_height > 0,
            "type": "auto",
            "height_mm": barcode_height or 8,
            "digits": True,
        },
    }


def _sheet(label_w, label_h, columns, rows, top, left, gap_x, gap_y, fields):
    return {
        "kind": "sheet",
        "page": dict(A4),
        "label": {"width_mm": label_w, "height_mm": label_h},
        "columns": columns,
        "rows": rows,
        "margin_top_mm": top,
        "margin_left_mm": left,
        "gap_x_mm": gap_x,
        "gap_y_mm": gap_y,
        "padding_mm": 1.5,
        "dpi": None,
        "fields": fields,
    }


def _roll(label_w, label_h, fields, padding=1.5):
    size = {"width_mm": label_w, "height_mm": label_h}
    return {
        "kind": "roll",
        "page": dict(size),
        "label": dict(size),
        "columns": 1,
        "rows": 1,
        "margin_top_mm": 0,
        "margin_left_mm": 0,
        "gap_x_mm": 0,
        "gap_y_mm": 0,
        "padding_mm": padding,
        "dpi": 203,
        "fields": fields,
    }


# (code, name, layout). Codes never change; names can be edited by the business.
STARTERS = [
    (
        "a4_65_stickers",
        "A4 sheet, 65 stickers (38.1 × 21.2 mm)",
        _sheet(
            38.1,
            21.2,
            5,
            13,
            10.7,
            4.65,
            2.5,
            0,
            _fields(business=0, name=6, variant=0, price=8, unit=0, barcode_height=7),
        ),
    ),
    (
        "a4_21_shelf",
        "A4 sheet, 21 shelf labels (63.5 × 38.1 mm)",
        _sheet(63.5, 38.1, 3, 7, 15.15, 7.25, 2.5, 0, _fields(price=16, barcode_height=10)),
    ),
    (
        "roll_50x30_shelf",
        "Shelf label 50 × 30 mm (label printer)",
        _roll(50, 30, _fields(name=8, price=14, barcode_height=9)),
    ),
    (
        "roll_40x25_barcode",
        "Barcode sticker 40 × 25 mm (label printer)",
        _roll(40, 25, _fields(business=0, name=6, variant=0, price=8, unit=0, barcode_height=10)),
    ),
    (
        "roll_40x60_hang_tag",
        "Hang tag 40 × 60 mm (label printer)",
        _roll(40, 60, _fields(name=9, price=14, sku=6, barcode_height=12), padding=2.5),
    ),
]


def starter(code):
    for c, name, layout in STARTERS:
        if c == code:
            return name, copy.deepcopy(layout)
    raise KeyError(code)


# ---------------------------------------------------------------- checking a layout


def _problem(message):
    return DomainError(message, code="invalid_label_layout")


def _mm(value, name, low, high):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise _problem(f"{name} must be a number of millimetres.") from None
    if not number.is_finite() or number < low or number > high:
        raise _problem(f"{name} must be between {low} and {high} mm.")
    return float(round(number, 2))


def _int(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise _problem(f"{name} must be a whole number from {low} to {high}.")
    return value


def _bool(value, name):
    if not isinstance(value, bool):
        raise _problem(f"{name} must be true or false.")
    return value


def clean(layout):
    """A checked, normalised copy of a layout, or DomainError(invalid_label_layout)."""
    if not isinstance(layout, dict):
        raise _problem("The layout must be an object.")
    kind = layout.get("kind")
    if kind not in ("sheet", "roll"):
        raise _problem("The layout kind must be 'sheet' or 'roll'.")
    label_in = layout.get("label") or {}
    if not isinstance(label_in, dict):
        raise _problem("The label size must be an object.")
    label = {
        "width_mm": _mm(label_in.get("width_mm"), "Label width", 10, 200),
        "height_mm": _mm(label_in.get("height_mm"), "Label height", 10, 290),
    }
    padding = _mm(layout.get("padding_mm", 1.5), "Padding", 0, 10)
    if kind == "roll":
        out = {
            "kind": "roll",
            "page": dict(label),
            "label": label,
            "columns": 1,
            "rows": 1,
            "margin_top_mm": 0.0,
            "margin_left_mm": 0.0,
            "gap_x_mm": 0.0,
            "gap_y_mm": 0.0,
            "padding_mm": padding,
        }
        dpi = layout.get("dpi", 203)
        if dpi not in DPIS:
            raise _problem("The label printer's resolution must be 203 or 300 dpi.")
    else:
        page_in = layout.get("page") or A4
        if not isinstance(page_in, dict):
            raise _problem("The page size must be an object.")
        out = {
            "kind": "sheet",
            "page": {
                "width_mm": _mm(page_in.get("width_mm"), "Page width", 50, 420),
                "height_mm": _mm(page_in.get("height_mm"), "Page height", 50, 600),
            },
            "label": label,
            "columns": _int(layout.get("columns"), "Columns", 1, 20),
            "rows": _int(layout.get("rows"), "Rows", 1, 40),
            "margin_top_mm": _mm(layout.get("margin_top_mm", 0), "Top margin", 0, 100),
            "margin_left_mm": _mm(layout.get("margin_left_mm", 0), "Left margin", 0, 100),
            "gap_x_mm": _mm(layout.get("gap_x_mm", 0), "Gap across", 0, 50),
            "gap_y_mm": _mm(layout.get("gap_y_mm", 0), "Gap down", 0, 50),
            "padding_mm": padding,
        }
        dpi = layout.get("dpi")
        if dpi is not None and dpi not in DPIS:
            raise _problem("The printer's resolution must be 203 or 300 dpi, or left empty.")
        across = (
            out["margin_left_mm"]
            + out["columns"] * label["width_mm"]
            + (out["columns"] - 1) * out["gap_x_mm"]
        )
        down = (
            out["margin_top_mm"]
            + out["rows"] * label["height_mm"]
            + (out["rows"] - 1) * out["gap_y_mm"]
        )
        if across > out["page"]["width_mm"] + 0.01 or down > out["page"]["height_mm"] + 0.01:
            raise _problem("The labels do not fit on the page: check the sizes, gaps and margins.")
    if 2 * padding >= min(label["width_mm"], label["height_mm"]):
        raise _problem("The padding leaves no room on the label.")
    out["dpi"] = dpi
    out["fields"] = _clean_fields(layout.get("fields"))
    return out


def _clean_fields(fields):
    if not isinstance(fields, dict):
        raise _problem("Choose what the label shows.")
    unknown = sorted(set(fields) - set(TEXT_FIELDS) - {"barcode"})
    if unknown:
        raise _problem(f"Unknown label fields: {', '.join(unknown)}.")
    out = {}
    for name in TEXT_FIELDS:
        f = fields.get(name) or {"show": False}
        if not isinstance(f, dict):
            raise _problem(f"The {name} field must be an object.")
        size = f.get("size", 6)
        out[name] = {
            "show": _bool(f.get("show", False), f"Show {name}"),
            "size": _int(size, f"The {name} size", MIN_FONT, MAX_FONT),
        }
        if name == "text":
            value = f.get("value", "")
            if not isinstance(value, str) or len(value) > MAX_TEXT:
                raise _problem(f"The extra text can have up to {MAX_TEXT} characters.")
            out[name]["value"] = " ".join(value.split())
    b = fields.get("barcode") or {"show": False}
    if not isinstance(b, dict):
        raise _problem("The barcode field must be an object.")
    kind = b.get("type", "auto")
    if kind not in BARCODE_TYPES:
        raise _problem(f"The barcode type must be one of: {', '.join(BARCODE_TYPES)}.")
    out["barcode"] = {
        "show": _bool(b.get("show", False), "Show barcode"),
        "type": kind,
        "height_mm": _mm(b.get("height_mm", 8), "Barcode height", 3, 60),
        "digits": _bool(b.get("digits", True), "Barcode digits"),
    }
    if not any(f["show"] for f in out.values()):
        raise _problem("Show at least one thing on the label.")
    return out


def per_page(layout):
    return layout["columns"] * layout["rows"]
