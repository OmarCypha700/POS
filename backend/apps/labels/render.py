"""Label PDFs (step 7.1, doc 22 §5.2 and §5.4, ADR-053).

Two steps, so the layout can be tested without reading a PDF:

1. `plan(layout, items, start_position)` places every label on its page and every line of
   text and barcode inside it, in millimetres from the page's top-left corner. Anything that
   does not fit is a problem, reported for each product: nothing is printed too small.
2. `draw(layout, pages)` draws that plan with ReportLab. The preview and the print are the
   same PDF.

Barcodes:
- A code is checked here before drawing (catalogue.barcodes): ReportLab replaces a wrong
  check digit with the right one, which would print a different number than the product has.
- On a label printer (dpi set), bars are whole printer dots: the narrowest bar is 4, 3 or 2
  dots, the widest that fits. On an A4 sheet (any printer), it is 0.33 mm down to 0.25 mm.
- Quiet zones are set to the standards' widths (EAN-13: 11 and 7 modules, UPC-A: 9 and 9,
  EAN-8: 7 and 7, Code 128: 10 each side) and are part of the width that must fit.

Money is printed as "GHS 12.50" in the built-in fonts (ADR-053). Letters the built-in fonts
cannot print (outside Windows-1252, such as ɔ and ɛ) are shown as "?": a font with them is a
later decision.
"""

import io
from dataclasses import dataclass, field

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import createBarcodeDrawing, eanbc
from reportlab.graphics.shapes import Drawing
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from apps.catalogue import barcodes as rules

FONT = "Helvetica"
BOLD = "Helvetica-Bold"
LINE = 1.15  # line height as a multiple of the font size
PT = 25.4 / 72  # millimetres in a point
SHEET_MODULES_MM = [0.33, 0.30, 0.27, 0.25]
DOT_CHOICES = [4, 3, 2]
DIGITS_PT = 6  # size of the numbers under a barcode
QUIET = {"ean13": (11, 7), "upca": (9, 9), "ean8": (7, 7), "code128": (10, 10)}
RL_TYPES = {"code128": "Code128Auto", "qr": "QR"}


@dataclass
class LabelItem:
    """What one label says. Built by services from the product records or a print line."""

    key: str  # the line it came from (variant id), for reporting problems
    product_name: str
    variant_name: str = ""
    unit: str = ""
    sku: str = ""
    price: str | None = None  # "12.50"
    currency: str = "GHS"
    business_name: str = ""
    barcode: str = ""
    barcode_type: str = ""  # filled by choose_barcode


@dataclass
class Placed:
    kind: str  # "text" or "barcode"
    x: float  # mm from the label's left
    y: float  # mm from the label's top (top of the line or barcode)
    width: float
    height: float
    text: str = ""
    font: str = FONT
    size: float = 0
    barcode_type: str = ""
    module_mm: float = 0
    bar_height_mm: float = 0
    digits: bool = False


@dataclass
class PlacedLabel:
    item: LabelItem
    x: float  # mm from the page's left
    y: float  # mm from the page's top
    width: float
    height: float
    parts: list = field(default_factory=list)


class LabelProblems(Exception):
    def __init__(self, problems):
        super().__init__("Some labels cannot be printed")
        self.problems = problems  # [{"key", "name", "problem"}]


def printable(text):
    """Text the built-in fonts can draw: anything outside Windows-1252 becomes "?"."""
    return "".join(c if _encodable(c) else "?" for c in (text or ""))


def _encodable(char):
    try:
        char.encode("cp1252")
    except UnicodeEncodeError:
        return False
    return True


def money_text(item):
    if item.price is None:
        return ""
    whole, _, cents = item.price.partition(".")
    grouped = f"{int(whole):,}"
    return f"{item.currency} {grouped}.{cents}" if cents else f"{item.currency} {grouped}"


# ---------------------------------------------------------------- barcodes


def choose_barcode(code, wanted):
    """(type, problem). `wanted` is the template's type; 'auto' picks from the code."""
    if not code:
        return "", None
    found = rules.kind_of(code)
    if wanted == "qr":
        return ("qr", None) if found else ("", f"Barcode '{code}' cannot be printed.")
    if found is None:
        problem = rules.problem_with(code) or f"Barcode '{code}' cannot be printed."
        return "", problem
    if wanted in ("auto", found):
        return found, None
    if wanted == "code128":
        return "code128", None
    names = {"ean13": "EAN-13", "upca": "UPC-A", "ean8": "EAN-8"}
    return "", f"Barcode '{code}' is not an {names[wanted]} code; choose 'auto' in the template."


def _rl_value(kind, code):
    # ReportLab takes EAN/UPC without the check digit and adds it; ours is already checked.
    return code[:-1] if kind in EAN_WIDGETS else code


EAN_WIDGETS = {
    "ean13": eanbc.Ean13BarcodeWidget,
    "upca": eanbc.UPCA,
    "ean8": eanbc.Ean8BarcodeWidget,
}


def _ean_drawing(kind, code, *, module_mm, bar_height_mm, digits):
    widget = EAN_WIDGETS[kind](
        value=_rl_value(kind, code),
        barWidth=module_mm * mm,
        barHeight=bar_height_mm * mm,
        humanReadable=digits,
        fontSize=DIGITS_PT,
    )
    # ReportLab reads these as lengths but declares them true/false, so they are set
    # directly. It rounds them down to whole modules, hence the extra half module.
    left, right = QUIET[kind]
    widget.__dict__["lquiet"] = (left + 0.5) * module_mm * mm
    widget.__dict__["rquiet"] = (right + 0.5) * module_mm * mm
    _x0, y0, _x1, y1 = widget.getBounds()
    if y0 < 0:  # keep anything drawn below the bars inside the drawing
        widget.y = -y0
    drawing = Drawing(widget.width, y1 - min(y0, 0))
    drawing.add(widget)
    return drawing


def barcode_drawing(kind, code, *, module_mm, bar_height_mm, digits):
    """The barcode as a ReportLab drawing at most `bar_height_mm` high, digits included."""
    if kind == "qr":
        size = bar_height_mm * mm
        return createBarcodeDrawing("QR", value=code, barWidth=size, barHeight=size)
    if kind in EAN_WIDGETS:
        # EAN/UPC digits sit inside the bar height (the bars are shortened under them).
        return _ean_drawing(
            kind, code, module_mm=module_mm, bar_height_mm=bar_height_mm, digits=digits
        )
    options = {
        "value": code,
        "barWidth": module_mm * mm,
        "barHeight": bar_height_mm * mm,
        "humanReadable": digits,
        "fontSize": DIGITS_PT,
        "lquiet": QUIET[kind][0] * module_mm * mm,
        "rquiet": QUIET[kind][1] * module_mm * mm,
    }
    drawing = createBarcodeDrawing(RL_TYPES[kind], **options)
    extra = drawing.height / mm - bar_height_mm  # the digits under the bars
    if extra > 0.01:  # keep the whole drawing within the height asked for
        options["barHeight"] = max(bar_height_mm - extra, 1) * mm
        drawing = createBarcodeDrawing(RL_TYPES[kind], **options)
    return drawing


def _module_choices(dpi):
    if dpi:
        dot = 25.4 / dpi
        return [n * dot for n in DOT_CHOICES]
    return SHEET_MODULES_MM


def fit_barcode(kind, code, *, width_mm, height_mm, dpi, digits):
    """(module_mm, drawing_width_mm, drawing_height_mm) of the widest bars that fit the
    width, or None when even the narrowest allowed bars do not fit."""
    if kind == "qr":
        side = min(width_mm, height_mm)
        return (0, side, side) if side >= 8 else None
    for module in _module_choices(dpi):
        drawing = barcode_drawing(
            kind, code, module_mm=module, bar_height_mm=height_mm, digits=digits
        )
        w = drawing.width / mm
        if w <= width_mm + 0.001:
            return module, w, drawing.height / mm
    return None


# ---------------------------------------------------------------- planning


def _wrap(text, font, size, width, max_lines):
    """Lines of `text` within `width` mm; the last line ends with … when cut short."""
    words = text.split()
    lines, current = [], ""
    for word in words:
        trial = f"{current} {word}".strip()
        if stringWidth(trial, font, size) * PT <= width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    lines = [_fit_line(line, font, size, width) for line in lines]
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _fit_line(lines[-1] + "…", font, size, width, ellipsis=True)
    return lines


def _fit_line(line, font, size, width, ellipsis=False):
    if stringWidth(line, font, size) * PT <= width:
        return line
    tail = "…"
    body = line.rstrip("…") if ellipsis else line
    while body and stringWidth(body + tail, font, size) * PT > width:
        body = body[:-1]
    return (body.rstrip() + tail) if body else tail


def _text_lines(layout, item):
    """(text, font, size, max_lines) from the top of the label down."""
    f = layout["fields"]
    lines = []
    if f["business_name"]["show"] and item.business_name:
        lines.append((item.business_name, FONT, f["business_name"]["size"], 1))
    if f["product_name"]["show"]:
        lines.append((item.product_name, BOLD, f["product_name"]["size"], 2))
    if f["variant"]["show"] and item.variant_name:
        lines.append((item.variant_name, FONT, f["variant"]["size"], 1))
    if f["price"]["show"] and item.price is not None:
        price = money_text(item)
        if f["unit"]["show"] and item.unit and item.unit != "each":
            price = f"{price} / {item.unit}"
        lines.append((price, BOLD, f["price"]["size"], 1))
    if f["sku"]["show"] and item.sku:
        lines.append((f"SKU {item.sku}", FONT, f["sku"]["size"], 1))
    if f["text"]["show"] and f["text"]["value"]:
        lines.append((f["text"]["value"], FONT, f["text"]["size"], 1))
    return lines


def plan_label(layout, item):
    """The parts of one label, or a problem (str)."""
    pad = layout["padding_mm"]
    width = layout["label"]["width_mm"] - 2 * pad
    height = layout["label"]["height_mm"] - 2 * pad
    parts = []
    y = pad
    for text, font, size, max_lines in _text_lines(layout, item):
        for line in _wrap(printable(text), font, size, width, max_lines):
            line_h = size * PT * LINE
            w = stringWidth(line, font, size) * PT
            parts.append(Placed("text", pad + (width - w) / 2, y, w, line_h, line, font, size))
            y += line_h
    if y > pad + height + 0.01:
        return parts, "The text does not fit this label: make it smaller or choose a bigger label."
    b = layout["fields"]["barcode"]
    if b["show"] and item.barcode:
        room = pad + height - y
        bar_h = min(b["height_mm"], room)
        if bar_h < 4:
            return parts, "There is no room left for the barcode: make the text smaller."
        fitted = fit_barcode(
            item.barcode_type,
            item.barcode,
            width_mm=width,
            height_mm=bar_h,
            dpi=layout["dpi"],
            digits=b["digits"],
        )
        if fitted is None:
            return parts, (
                f"Barcode '{item.barcode}' does not fit this label at a size that scans: "
                "choose a wider label."
            )
        module, w, h = fitted
        parts.append(
            Placed(
                "barcode",
                pad + (width - w) / 2,
                pad + height - h,
                w,
                h,
                text=item.barcode,
                barcode_type=item.barcode_type,
                module_mm=module,
                bar_height_mm=h if item.barcode_type == "qr" else bar_h,
                digits=b["digits"],
            )
        )
    return parts, None


def plan(layout, items, start_position=1):
    """Pages of placed labels. Raises LabelProblems listing every product that does not fit."""
    per_page = layout["columns"] * layout["rows"]
    if not 1 <= start_position <= per_page:
        raise ValueError("start_position outside the sheet")
    placed, problems, seen = [], [], set()
    for item in items:
        parts, problem = plan_label(layout, item)
        if problem:
            if item.key not in seen:
                seen.add(item.key)
                problems.append({"key": item.key, "name": item.product_name, "problem": problem})
            continue
        placed.append((item, parts))
    if problems:
        raise LabelProblems(problems)
    pages, slot = [], start_position - 1
    lw, lh = layout["label"]["width_mm"], layout["label"]["height_mm"]
    for item, parts in placed:
        if slot == 0 or not pages:
            pages.append([])
        row, col = divmod(slot, layout["columns"])
        x = layout["margin_left_mm"] + col * (lw + layout["gap_x_mm"])
        y = layout["margin_top_mm"] + row * (lh + layout["gap_y_mm"])
        pages[-1].append(PlacedLabel(item, x, y, lw, lh, parts))
        slot = (slot + 1) % per_page
    return pages


# ---------------------------------------------------------------- drawing


def draw(layout, pages, *, title="Labels"):
    """The PDF for planned pages (bytes)."""
    out = io.BytesIO()
    page_w = layout["page"]["width_mm"]
    page_h = layout["page"]["height_mm"]
    pdf = canvas.Canvas(out, pagesize=(page_w * mm, page_h * mm), invariant=1)
    pdf.setTitle(title)
    pdf.setCreator("Alfa Calix POS")
    for page in pages or [[]]:
        for label in page:
            for part in label.parts:
                left = (label.x + part.x) * mm
                if part.kind == "text":
                    baseline = page_h - (label.y + part.y + part.size * PT)
                    pdf.setFont(part.font, part.size)
                    pdf.drawString(left, baseline * mm, part.text)
                else:
                    drawing = barcode_drawing(
                        part.barcode_type,
                        part.text,
                        module_mm=part.module_mm,
                        bar_height_mm=part.bar_height_mm,
                        digits=part.digits,
                    )
                    bottom = page_h - (label.y + part.y + part.height)
                    renderPDF.draw(drawing, pdf, left, bottom * mm)
        pdf.showPage()
    pdf.save()
    return out.getvalue()
