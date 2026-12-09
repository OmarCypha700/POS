"""Step 7.1: price labels, barcodes and out-of-date labels (doc 22 §5.2–5.4, ADR-053).

Barcodes are decoded here from the bars ReportLab draws, with this file's own EAN/UPC tables,
so a wrong number or a wrong bar can't hide behind the library that drew it.
"""

import base64
import re
import zlib

import pytest
from reportlab.graphics.shapes import Group, Rect
from reportlab.graphics.widgetbase import Widget
from reportlab.lib.units import mm

from apps.audit.models import AuditEvent
from apps.catalogue import barcodes as rules
from apps.catalogue.models import Barcode, Variant
from apps.labels import layout as layouts
from apps.labels import render
from apps.labels.models import LabelPrintJob, LabelPrintLine, LabelTemplateVersion
from apps.platform_core.context import tenant_context
from apps.platform_core.models import AppendOnlyError

from .sync_helpers import product

pytestmark = pytest.mark.django_db

# Real retail barcodes whose check digits are printed on packs (used as worked examples).
EAN13 = "4006381333931"
UPCA = "036000291452"
EAN8 = "96385074"


# ---------------------------------------------------------------- check digits


def weighted_check(body):
    """Independent of the code under test: weights 3,1 from the right, digit to make 10."""
    total = 0
    for i, d in enumerate(reversed(body)):
        total += int(d) * (3 if i % 2 == 0 else 1)
    return (10 - total % 10) % 10


@pytest.mark.parametrize("code", [EAN13, UPCA, EAN8, "5449000000996"])
def test_real_barcodes_have_valid_check_digits(code):
    assert rules.has_valid_check_digit(code)
    assert int(code[-1]) == weighted_check(code[:-1])
    wrong = code[:-1] + str((int(code[-1]) + 1) % 10)
    assert not rules.has_valid_check_digit(wrong)
    assert "check digit" in rules.problem_with(wrong) and code[-1] in rules.problem_with(wrong)


@pytest.mark.parametrize("code", ["6001001", "RICE-KG", "12345", "ABC 123", "0123456789"])
def test_the_businesss_own_codes_are_not_checked(code):
    assert rules.problem_with(code) is None
    assert rules.kind_of(code) == "code128"


def test_in_store_codes_are_in_the_within_a_company_range():
    codes = [rules.in_store_code(n) for n in (1, 2, 99, 9_999_999_999)]
    assert codes[0] == "040000000001" + str(weighted_check("040000000001"))
    for n, code in zip((1, 2, 99, 9_999_999_999), codes, strict=True):
        assert len(code) == 13 and code.startswith("04") and rules.is_in_store(code)
        assert rules.in_store_number(code) == n and rules.kind_of(code) == "ean13"
    assert not rules.is_in_store(EAN13)
    with pytest.raises(ValueError):
        rules.in_store_code(10_000_000_000)


# ---------------------------------------------------------------- decoding the drawn bars

L_CODES = ["0001101", "0011001", "0010011", "0111101", "0100011",
           "0110001", "0101111", "0111011", "0110111", "0001011"]  # fmt: skip
G_CODES = ["".join("1" if b == "0" else "0" for b in reversed(c)) for c in L_CODES]
R_CODES = ["".join("1" if b == "0" else "0" for b in c) for c in L_CODES]
FIRST_DIGIT = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG",
               "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"]  # fmt: skip


def _bars(drawing):
    rects = []

    def walk(node):
        if isinstance(node, Widget):
            node = node.draw()
        for child in getattr(node, "contents", None) or []:
            if isinstance(child, (Group, Widget)):
                walk(child)
            elif isinstance(child, Rect) and child.fillColor is not None:  # not the background
                rects.append(child)

    walk(drawing)
    return sorted(rects, key=lambda r: r.x)


def _modules(drawing, module_mm):
    """The bar pattern as '1'/'0' modules, from the first bar to the last."""
    unit = module_mm * mm
    bars = _bars(drawing)
    start = bars[0].x
    end = max(r.x + r.width for r in bars)
    pattern = ["0"] * round((end - start) / unit)
    for r in bars:
        first = round((r.x - start) / unit)
        width = round(r.width / unit)
        assert abs(r.width - width * unit) < 0.01, "bar widths are whole modules"
        for i in range(first, first + width):
            pattern[i] = "1"
    return "".join(pattern), start / unit


def _digit(chunk, tables):
    for name, table in tables:
        if chunk in table:
            return name, table.index(chunk)
    raise AssertionError(f"not a digit pattern: {chunk}")


def decode_ean(pattern, digits):
    """EAN-13 (digits 13), UPC-A (12) or EAN-8 (8) from a module pattern."""
    half = 4 if digits == 8 else 6
    assert pattern[:3] == "101" and pattern[-3:] == "101"
    left = pattern[3 : 3 + 7 * half]
    middle = pattern[3 + 7 * half : 3 + 7 * half + 5]
    right = pattern[3 + 7 * half + 5 : -3]
    assert middle == "01010" and len(right) == 7 * half
    tables = [("L", L_CODES)] if digits == 8 else [("L", L_CODES), ("G", G_CODES)]
    parity, out = "", ""
    for i in range(half):
        name, d = _digit(left[7 * i : 7 * i + 7], tables)
        parity += name
        out += str(d)
    for i in range(half):
        out += str(_digit(right[7 * i : 7 * i + 7], [("R", R_CODES)])[1])
    if digits == 13:
        out = str(FIRST_DIGIT.index(parity)) + out
    return out


@pytest.mark.parametrize(
    ("kind", "code"),
    [("ean13", EAN13), ("upca", UPCA), ("ean8", EAN8), ("ean13", rules.in_store_code(42))],
)
@pytest.mark.parametrize("module_mm", [0.33, 0.25, 3 * 25.4 / 203])
def test_drawn_barcodes_decode_to_the_products_number(kind, code, module_mm):
    drawing = render.barcode_drawing(kind, code, module_mm=module_mm, bar_height_mm=10, digits=True)
    pattern, quiet_left = _modules(drawing, module_mm)
    assert decode_ean(pattern, len(code)) == code
    # Quiet zones the standards ask for, on the left: EAN-13 11 modules, UPC-A 9, EAN-8 7.
    assert quiet_left == pytest.approx({"ean13": 11, "upca": 9, "ean8": 7}[kind], abs=0.01)
    assert len(pattern) == (67 if kind == "ean8" else 95)


def test_a_wrong_check_digit_is_never_drawn_as_the_right_one():
    # ReportLab would quietly print 4006381333931 for this: we refuse it first.
    kind, problem = render.choose_barcode(EAN13[:-1] + "2", "auto")
    assert kind == "" and "check digit" in problem


def test_bars_on_a_label_printer_are_whole_dots():
    dot = 25.4 / 203
    fitted = render.fit_barcode("ean13", EAN13, width_mm=36, height_mm=10, dpi=203, digits=True)
    module, width, _ = fitted
    assert module / dot == pytest.approx(round(module / dot)) and round(module / dot) in (2, 3, 4)
    assert width <= 36
    # Too narrow for even 2-dot bars: refused rather than printed too small to scan.
    assert (
        render.fit_barcode("ean13", EAN13, width_mm=20, height_mm=10, dpi=203, digits=True) is None
    )


# ---------------------------------------------------------------- layouts


def test_every_starter_template_is_a_valid_layout_that_fits_its_page():
    assert len(layouts.STARTERS) == 5
    for _code, _name, layout in layouts.STARTERS:
        assert layouts.clean(layout) == layouts.clean(layouts.clean(layout))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"columns": 6}, "do not fit on the page"),
        ({"label": {"width_mm": 5, "height_mm": 20}}, "between 10 and 200"),
        ({"dpi": 600}, "203 or 300"),
        ({"fields": {"barcode": {"show": True, "type": "pdf417"}}}, "barcode type"),
        ({"fields": {"text": {"show": True, "size": 6, "value": "x" * 61}}}, "60 characters"),
        ({"fields": {"price": {"show": False}}}, "at least one"),
        ({"padding_mm": 10, "label": {"width_mm": 15, "height_mm": 15}}, "padding"),
    ],
)
def test_layouts_that_cannot_work_are_refused(change, message):
    _name, layout = layouts.starter("a4_21_shelf")
    layout.update(change)
    with pytest.raises(Exception) as caught:
        layouts.clean(layout)
    assert message in str(caught.value).lower()


def _item(key, name="Milo 400g", **extra):
    item = render.LabelItem(key=key, product_name=name, price="35.00", **extra)
    if item.barcode:
        item.barcode_type = render.choose_barcode(item.barcode, "auto")[0]
    return item


@pytest.mark.parametrize("code", [c for c, _n, _l in layouts.STARTERS])
def test_every_label_and_part_stays_inside_its_label_and_page(code):
    _name, raw = layouts.starter(code)
    layout = layouts.clean(raw)
    items = [_item(str(i), f"Product number {i} with a long name", barcode=EAN13) for i in range(9)]
    pages = render.plan(layout, items)
    page_w, page_h = layout["page"]["width_mm"], layout["page"]["height_mm"]
    for page in pages:
        for label in page:
            assert label.x >= 0 and label.y >= 0
            assert label.x + label.width <= page_w + 0.01
            assert label.y + label.height <= page_h + 0.01
            for part in label.parts:
                assert part.x >= 0 and part.y >= 0
                assert part.x + part.width <= label.width + 0.01
                assert part.y + part.height <= label.height + 0.01
    per_page = layouts.per_page(layout)
    assert len(pages) == -(-len(items) // per_page)


def test_a_half_used_sheet_starts_at_the_chosen_position():
    layout = layouts.clean(layouts.starter("a4_21_shelf")[1])  # 3 across, 7 down
    pages = render.plan(layout, [_item(str(i)) for i in range(3)], start_position=20)
    first, second = pages
    assert [(round(lb.x, 2), round(lb.y, 2)) for lb in first] == [(73.25, 243.75), (139.25, 243.75)]
    assert len(second) == 1 and (second[0].x, second[0].y) == (7.25, 15.15)


def test_names_are_wrapped_to_two_lines_and_letters_the_font_lacks_show_as_a_question_mark():
    layout = layouts.clean(layouts.starter("roll_40x25_barcode")[1])
    label = render.plan(layout, [_item("a", "Kɔkɔ " + "very long words " * 6)])[0][0]
    names = [p.text for p in label.parts if p.kind == "text" and p.font == render.BOLD][:2]
    assert names[0].startswith("K?k?") and names[1].endswith("…")


def test_text_too_big_for_the_label_is_refused_for_that_product():
    _name, raw = layouts.starter("roll_40x25_barcode")
    raw["fields"]["product_name"]["size"] = 40
    with pytest.raises(render.LabelProblems) as caught:
        render.plan(layouts.clean(raw), [_item("a", barcode=EAN13)])
    assert caught.value.problems[0]["key"] == "a"


# ---------------------------------------------------------------- the shop


@pytest.fixture
def shop(make_business):
    biz = make_business()
    biz.gm = biz.add_staff("general_manager", name="Kwame GM")
    biz.stock = biz.add_staff("inventory_manager", name="Esi Stock")
    biz.cashier = biz.add_staff("cashier", "branch", [biz.branch_id])
    other = biz.client.post("/api/v1/branches", {"code": "KS", "name": "Kumasi"}, format="json")
    assert other.status_code == 201, other.json()
    biz.kumasi = other.json()["id"]
    biz.supervisor = biz.add_staff("supervisor", "branch", [biz.branch_id], name="Ama Sup")
    biz.milo = product(biz.client, "Milo 400g", "35.00", barcodes=[EAN13], sku="MILO-400")
    biz.rice = product(biz.client, "Rice (loose)", "14.00", unit="kg", barcodes=["RICE-KG"])
    biz.soap = product(biz.client, "Key Soap", "6.50")
    templates = biz.client.get("/api/v1/label-templates").json()["results"]
    biz.templates = {t["starter_code"]: t for t in templates}
    return biz


def body(shop, *items, template="a4_21_shelf", branch=None, **extra):
    return {
        "template": shop.templates[template]["id"],
        "branch": branch or shop.branch_id,
        "lines": [{"variant": p["variant_id"], "copies": c} for p, c in items],
        **extra,
    }


def print_job(shop, *items, client=None, **extra):
    resp = (client or shop.client).post(
        "/api/v1/label-print-jobs", body(shop, *items, **extra), format="json"
    )
    assert resp.status_code == 201, resp.json()
    return resp.json()


def pdf_text(content):
    """Text drawn in a PDF (ReportLab writes page content as ASCII85 of zlib)."""
    text = []
    for stream in re.findall(rb"stream\r?\n(.*?)endstream", content, re.S):
        data = stream.strip()
        if data.endswith(b"~>"):
            data = base64.a85decode(data.removeprefix(b"<~").removesuffix(b"~>"))
        try:
            data = zlib.decompress(data)
        except zlib.error:
            pass
        text += [t.decode("latin-1") for t in re.findall(rb"\((.*?)\) Tj", data)]
    return text


def media_boxes(content):
    return [
        tuple(round(float(n) / 72 * 25.4, 1) for n in box.split()[2:])
        for box in re.findall(rb"/MediaBox \[ ([\d. ]+) \]", content)
    ]


def test_every_business_gets_the_starter_templates_once(shop):
    assert sorted(shop.templates) == sorted(c for c, _n, _l in layouts.STARTERS)
    again = shop.client.get("/api/v1/label-templates").json()["results"]
    assert len(again) == 5
    assert all(t["version"] == 1 and t["is_active"] for t in again)


def test_preview_is_the_same_pdf_as_the_print_and_a_reprint(shop):
    request = body(shop, (shop.milo, 2), (shop.rice, 1), (shop.soap, 1))
    preview = shop.client.post("/api/v1/label-print-jobs/preview", request, format="json")
    assert preview.status_code == 200 and preview["Content-Type"] == "application/pdf"
    with tenant_context(shop.tenant_id):
        assert LabelPrintJob.objects.count() == 0  # a preview records nothing
    job = print_job(shop, (shop.milo, 2), (shop.rice, 1), (shop.soap, 1))
    assert job["number"] == 1 and job["label_count"] == 4 and job["template_version"] == 1
    again = shop.client.get(f"/api/v1/label-print-jobs/{job['id']}/pdf")
    assert again.status_code == 200 and again.content == preview.content
    assert media_boxes(preview.content) == [(210.0, 297.0)]
    text = pdf_text(preview.content)
    assert text.count("Milo 400g") == 2 and "GHS 35.00" in text
    assert "GHS 14.00 / kg" in text and "Key Soap" in text and "GHS 6.50" in text


def test_thermal_labels_are_one_page_per_label_at_the_labels_size(shop):
    preview = shop.client.post(
        "/api/v1/label-print-jobs/preview",
        body(shop, (shop.milo, 3), template="roll_50x30_shelf"),
        format="json",
    )
    assert preview.status_code == 200, preview.content[:200]
    assert media_boxes(preview.content) == [(50.0, 30.0)] * 3


def test_a_print_job_keeps_what_the_labels_said(shop):
    job = print_job(shop, (shop.milo, 2))
    detail = shop.client.get(f"/api/v1/label-print-jobs/{job['id']}").json()
    (line,) = detail["lines"]
    assert line["product_name"] == "Milo 400g" and line["copies"] == 2
    assert line["barcode"] == EAN13 and line["barcode_type"] == "ean13"
    assert line["price"] == "35.0000" and line["price_version"]
    price = shop.client.post(
        f"/api/v1/products/{shop.milo['id']}/price", {"amount": "37.00"}, format="json"
    )
    assert price.status_code == 200, price.json()
    reprint = pdf_text(shop.client.get(f"/api/v1/label-print-jobs/{job['id']}/pdf").content)
    assert "GHS 35.00" in reprint  # the job as it was printed
    with tenant_context(shop.tenant_id):
        printed = LabelPrintLine.objects.get()
        with pytest.raises(AppendOnlyError):
            printed.save()
        event = AuditEvent.objects.filter(action="labels.printed").get()
    assert event.after == {
        "number": 1,
        "products": 1,
        "labels": 2,
        "template": "A4 sheet, 21 shelf labels (63.5 × 38.1 mm)",
        "template_version": 1,
    }


def test_nothing_prints_when_a_barcode_does_not_fit_and_every_problem_is_listed(shop):
    long_code = product(shop.client, "Long code", "1.00", barcodes=["ABCDEFGHIJKLMNOPQRSTU"])
    resp = shop.client.post(
        "/api/v1/label-print-jobs",
        body(shop, (shop.milo, 1), (long_code, 1), template="roll_40x25_barcode"),
        format="json",
    )
    assert resp.status_code == 400 and resp.json()["code"] == "label_does_not_fit"
    (problem,) = resp.json()["problems"]
    assert problem["variant"] == long_code["variant_id"] and "does not fit" in problem["problem"]
    with tenant_context(shop.tenant_id):
        assert LabelPrintJob.objects.count() == 0


def test_a_stored_barcode_with_a_wrong_check_digit_is_refused_not_corrected(shop):
    with tenant_context(shop.tenant_id):  # from before step 7.1, or an import
        Barcode.objects.filter(variant_id=shop.milo["variant_id"]).update(code=EAN13[:-1] + "2")
    resp = shop.client.post(
        "/api/v1/label-print-jobs/preview", body(shop, (shop.milo, 1)), format="json"
    )
    assert resp.status_code == 400 and resp.json()["code"] == "label_does_not_fit"
    assert "check digit" in resp.json()["problems"][0]["problem"]


def test_start_position_copies_and_size_limits_are_checked(shop):
    for extra, code in [
        ({"start_position": 22}, "validation_error"),
        ({"lines": [{"variant": shop.milo["variant_id"], "copies": 101}]}, "validation_error"),
    ]:
        resp = shop.client.post(
            "/api/v1/label-print-jobs", {**body(shop, (shop.milo, 1)), **extra}, format="json"
        )
        assert resp.status_code == 400 and resp.json()["code"] == code, resp.json()


# ---------------------------------------------------------------- templates


def test_changing_a_layout_makes_a_new_version_and_old_jobs_keep_theirs(shop):
    template = shop.templates["a4_21_shelf"]
    job = print_job(shop, (shop.milo, 1))
    layout = dict(template["layout"], margin_top_mm=12)
    changed = shop.stock.patch(
        f"/api/v1/label-templates/{template['id']}", {"layout": layout}, format="json"
    )
    assert changed.status_code == 200, changed.json()
    assert changed.json()["version"] == 2 and changed.json()["layout"]["margin_top_mm"] == 12
    same = shop.stock.patch(
        f"/api/v1/label-templates/{template['id']}", {"layout": layout}, format="json"
    )
    assert same.json()["version"] == 2  # nothing changed, no new version
    assert shop.client.get(f"/api/v1/label-print-jobs/{job['id']}").json()["template_version"] == 1
    with tenant_context(shop.tenant_id):
        assert LabelTemplateVersion.objects.filter(template_id=template["id"]).count() == 2


def test_templates_are_copied_renamed_and_archived(shop):
    copy = shop.stock.post(
        "/api/v1/label-templates",
        {"name": "Our shelf labels", "copy_from": shop.templates["roll_50x30_shelf"]["id"]},
        format="json",
    )
    assert copy.status_code == 201, copy.json()
    assert copy.json()["layout"] == shop.templates["roll_50x30_shelf"]["layout"]
    dup = shop.stock.post(
        "/api/v1/label-templates",
        {"name": "our SHELF labels", "copy_from": shop.templates["roll_50x30_shelf"]["id"]},
        format="json",
    )
    assert dup.json()["code"] == "duplicate_label_template"
    archived = shop.stock.patch(
        f"/api/v1/label-templates/{copy.json()['id']}", {"is_active": False}, format="json"
    )
    assert archived.json()["is_active"] is False
    refused = shop.client.post(
        "/api/v1/label-print-jobs",
        {**body(shop, (shop.milo, 1)), "template": copy.json()["id"]},
        format="json",
    )
    assert refused.json()["code"] == "unknown_label_template"
    bad = shop.stock.post(
        "/api/v1/label-templates",
        {"name": "Broken", "layout": {"kind": "sheet", "label": {"width_mm": 300}}},
        format="json",
    )
    assert bad.status_code == 400 and bad.json()["code"] == "invalid_label_layout"


def test_who_may_print_and_who_may_change_templates(shop):
    template = shop.templates["a4_21_shelf"]
    assert shop.cashier.get("/api/v1/label-templates").status_code == 403
    assert (
        shop.cashier.post(
            "/api/v1/label-print-jobs", body(shop, (shop.milo, 1)), format="json"
        ).status_code
        == 403
    )
    assert (
        shop.supervisor.patch(
            f"/api/v1/label-templates/{template['id']}", {"name": "Mine"}, format="json"
        ).status_code
        == 403
    )
    assert (
        shop.gm.patch(
            f"/api/v1/label-templates/{template['id']}", {"name": "Shelf (ours)"}, format="json"
        ).status_code
        == 200
    )
    # A supervisor of Accra prints for Accra, not Kumasi, and sees only Accra's jobs.
    print_job(shop, (shop.milo, 1), branch=shop.kumasi)
    print_job(shop, (shop.milo, 1), client=shop.supervisor)
    refused = shop.supervisor.post(
        "/api/v1/label-print-jobs", body(shop, (shop.milo, 1), branch=shop.kumasi), format="json"
    )
    assert refused.status_code == 403
    seen = shop.supervisor.get("/api/v1/label-print-jobs").json()["results"]
    assert [j["branch"] for j in seen] == [shop.branch_id]
    status = shop.supervisor.get("/api/v1/label-status").json()
    assert {r["branch"] for r in status["never_printed"]} == {shop.branch_id}


def test_labels_are_a_paid_plan_feature(shop):
    shop.set_plan("free_mobile")
    resp = shop.client.post(
        "/api/v1/label-print-jobs/preview", body(shop, (shop.milo, 1)), format="json"
    )
    assert resp.status_code == 403 and resp.json()["entitlement"] == "features.labels"
    shop.set_plan("paid_mobile")
    resp = shop.client.post(
        "/api/v1/label-print-jobs/preview", body(shop, (shop.milo, 1)), format="json"
    )
    assert resp.status_code == 200


# ---------------------------------------------------------------- out of date


def status_of(shop, client=None, branch=None):
    resp = (client or shop.client).get("/api/v1/label-status", {"branch": branch or shop.branch_id})
    assert resp.status_code == 200, resp.json()
    return resp.json()


def test_a_price_change_makes_printed_labels_out_of_date_until_reprinted(shop):
    before = status_of(shop)
    assert before["out_of_date_count"] == 0 and before["never_printed_count"] == 3
    print_job(shop, (shop.milo, 2), (shop.rice, 1))
    after_print = status_of(shop)
    assert after_print["never_printed_count"] == 1 and after_print["out_of_date_count"] == 0
    shop.client.post(
        f"/api/v1/products/{shop.milo['id']}/price", {"amount": "37.00"}, format="json"
    )
    (row,) = status_of(shop)["out_of_date"]
    assert row["variant"] == shop.milo["variant_id"]
    assert (row["printed_price"], row["current_price"], row["print_job"]) == ("35.00", "37.00", 1)
    # Kumasi never printed Milo: it is "never printed" there, not out of date.
    kumasi = status_of(shop, branch=shop.kumasi)
    assert kumasi["out_of_date_count"] == 0 and kumasi["never_printed_count"] == 3
    print_job(shop, (shop.milo, 1))
    assert status_of(shop)["out_of_date_count"] == 0


def test_a_price_that_goes_back_to_the_printed_one_leaves_the_label_right(shop):
    """Step 7.7 (found in the demo rehearsal): the label shows 35.00; the price goes to
    37.00 and back to 35.00. The label is right again, so it isn't listed as out of date."""
    print_job(shop, (shop.milo, 1))
    for amount in ("37.00", "35.00"):
        shop.client.post(
            f"/api/v1/products/{shop.milo['id']}/price", {"amount": amount}, format="json"
        )
    assert status_of(shop)["out_of_date_count"] == 0
    shop.client.post(
        f"/api/v1/products/{shop.milo['id']}/price", {"amount": "36.00"}, format="json"
    )
    (row,) = status_of(shop)["out_of_date"]
    assert (row["printed_price"], row["current_price"]) == ("35.00", "36.00")


def test_prices_from_the_pricing_assistant_make_labels_out_of_date(shop):
    print_job(shop, (shop.milo, 1))
    with tenant_context(shop.tenant_id):
        Variant.objects.filter(pk=shop.milo["variant_id"]).update(cost_price="30.00")
    run = shop.stock.post(
        "/api/v1/price-runs",
        {
            "strategy": "change_percent",
            "change_percent": "10",
            "product_ids": [shop.milo["id"]],
            "mix": [{"schedule": None, "share_percent": "100", "label": "Cash"}],
            "mix_source": "Example mix",
        },
        format="json",
    )
    assert run.status_code == 201, run.json()
    line_ids = [line["id"] for line in run.json()["lines"] if line["status"] == "change"]
    asked = shop.stock.post(
        f"/api/v1/price-runs/{run.json()['id']}/ask",
        {"line_ids": line_ids, "reason": "New stock costs more"},
        format="json",
    )
    assert asked.status_code == 200, asked.json()
    assert shop.gm.post(f"/api/v1/price-runs/{run.json()['id']}/approve").status_code == 200
    (row,) = status_of(shop)["out_of_date"]
    assert row["printed_price"] == "35.00" and row["current_price"] != "35.00"


def test_marking_labels_done_clears_them_until_the_next_price_change(shop):
    print_job(shop, (shop.milo, 1), (shop.rice, 1))
    shop.client.post(
        f"/api/v1/products/{shop.milo['id']}/price", {"amount": "37.00"}, format="json"
    )
    nothing = shop.client.post(
        "/api/v1/label-status/mark-done",
        {"branch": shop.branch_id, "variants": [shop.rice["variant_id"]]},
        format="json",
    )
    assert nothing.json()["code"] == "labels_not_out_of_date"
    done = shop.supervisor.post(
        "/api/v1/label-status/mark-done",
        {
            "branch": shop.branch_id,
            "variants": [shop.milo["variant_id"]],
            "reason": "Written by hand",
        },
        format="json",
    )
    assert done.status_code == 200 and done.json() == {"marked": 1}
    assert status_of(shop)["out_of_date_count"] == 0
    shop.client.post(
        f"/api/v1/products/{shop.milo['id']}/price", {"amount": "38.00"}, format="json"
    )
    assert status_of(shop)["out_of_date_count"] == 1
    other_branch = shop.supervisor.post(
        "/api/v1/label-status/mark-done",
        {"branch": shop.kumasi, "variants": [shop.milo["variant_id"]]},
        format="json",
    )
    assert other_branch.status_code == 403
    with tenant_context(shop.tenant_id):
        event = AuditEvent.objects.filter(action="labels.marked_done").get()
    assert event.after == {"count": 1} and event.reason == "Written by hand"


# ---------------------------------------------------------------- barcodes on products


def test_a_wrong_check_digit_is_refused_when_entered(shop):
    resp = shop.client.post(
        "/api/v1/products",
        {"name": "Typo", "price": "1.00", "barcodes": [EAN13[:-1] + "0"]},
        format="json",
    )
    assert resp.status_code == 400 and resp.json()["code"] == "invalid_barcode"
    assert "last digit should be 1" in resp.json()["detail"]
    ok = shop.client.post(
        "/api/v1/products",
        {"name": "Own code", "price": "1.00", "barcodes": ["6001001"]},
        format="json",
    )
    assert ok.status_code == 201


def test_a_code_the_product_already_has_is_left_as_it_is(shop):
    with tenant_context(shop.tenant_id):
        Barcode.objects.filter(variant_id=shop.milo["variant_id"]).update(code="4006381333932")
    resp = shop.client.patch(
        f"/api/v1/products/{shop.milo['id']}",
        {"name": "Milo tin", "barcodes": ["4006381333932"]},
        format="json",
    )
    assert resp.status_code == 200, resp.json()


def test_products_without_a_barcode_are_given_in_store_ones_on_request(shop):
    resp = shop.stock.post(
        "/api/v1/products/give-barcodes",
        {"variants": [shop.soap["variant_id"], shop.milo["variant_id"]]},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    (given,) = resp.json()["given"]
    assert given["variant"] == shop.soap["variant_id"] and given["code"] == rules.in_store_code(1)
    assert resp.json()["skipped"] == [
        {"variant": shop.milo["variant_id"], "reason": "already_has_barcode"}
    ]
    extra = product(shop.client, "Sugar 1kg", "18.00")
    next_one = shop.stock.post(
        "/api/v1/products/give-barcodes", {"variants": [extra["variant_id"]]}, format="json"
    )
    assert next_one.json()["given"][0]["code"] == rules.in_store_code(2)
    assert (
        shop.cashier.post(
            "/api/v1/products/give-barcodes", {"variants": [extra["variant_id"]]}, format="json"
        ).status_code
        == 403
    )
    soap = shop.client.get(f"/api/v1/products/{shop.soap['id']}").json()
    assert soap["barcodes"] == [rules.in_store_code(1)]
    with tenant_context(shop.tenant_id):
        event = AuditEvent.objects.filter(action="product.barcodes_given").first()
    assert event.after["count"] == 1
