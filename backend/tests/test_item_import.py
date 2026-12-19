"""Bulk item import from CSV: checked first, then all or nothing."""

import pytest

from apps.catalogue.models import Category, Product
from apps.inventory.models import StockLevel

pytestmark = pytest.mark.django_db

URL = "/api/v1/item-imports"
GOOD = (
    "name,price,category,unit,sku,barcodes,cost_price,track_stock,opening_stock\n"
    "Milo 400g,35.00,Drinks,each,MILO-400,6001234567899,28.50,yes,24\n"
    "Loose rice,12.00,Grocery,kg,,,9.00,yes,50\n"
    "Delivery,5.00,,each,,,,no,\n"
)


@pytest.fixture
def biz(make_business):
    return make_business()


def post(biz, text, dry_run=True, branch=True):
    body = {"csv": text, "dry_run": dry_run}
    if branch:
        body["branch"] = str(biz.branch_id)
    return biz.client.post(URL, body, format="json")


def test_check_writes_nothing(biz):
    resp = post(biz, GOOD)
    assert resp.status_code == 200, resp.json()
    report = resp.json()
    assert report["errors"] == []
    assert len(report["items"]) == 3
    assert sorted(report["new_categories"]) == ["Drinks", "Grocery"]
    assert report["with_opening_stock"] == 2
    assert Product.all_tenants.count() == 0


def test_import_creates_items_categories_and_opening_stock(biz):
    resp = post(biz, GOOD, dry_run=False)
    assert resp.status_code == 201, resp.json()
    assert Product.all_tenants.count() == 3
    assert Category.all_tenants.count() == 2
    milo = Product.all_tenants.get(name="Milo 400g")
    assert milo.category.name == "Drinks"
    levels = {str(l.variant.product.name): l.on_hand for l in StockLevel.all_tenants.all()}
    assert str(levels["Milo 400g"]) == "24.000"
    assert "Delivery" not in levels
    assert not Product.all_tenants.get(name="Delivery").track_stock


def test_one_bad_row_imports_nothing(biz):
    bad = GOOD + "Bad,abc,,,,,,,\n"
    assert post(biz, bad).json()["errors"][0]["line"] == 5
    resp = post(biz, bad, dry_run=False)
    assert resp.status_code == 400
    assert Product.all_tenants.count() == 0
    assert Category.all_tenants.count() == 0


def test_duplicates_inside_file_and_against_catalogue(biz):
    text = (
        "name,price,sku,barcodes\n"
        "A,1.00,S1,6001234567899\n"
        "B,1.00,S1,\n"
        "C,1.00,,6001234567899\n"
        "D,1.00,,6001234567890\n"  # wrong check digit
    )
    errors = {e["line"]: " ".join(e["problems"]) for e in post(biz, text).json()["errors"]}
    assert "SKU" in errors[3]
    assert "Barcode" in errors[4] and "line 2" in errors[4]
    assert "check digit" in errors[5]
    assert 2 not in errors

    post(biz, "name,price,sku\nA,1.00,S1\n", dry_run=False)
    again = post(biz, "name,price,sku\nZ,1.00,S1\n").json()
    assert "already used" in again["errors"][0]["problems"][0]


def test_missing_columns_and_empty_file_are_refused(biz):
    assert post(biz, "title,cost\nx,1\n").json()["code"] == "import_columns"
    assert post(biz, "").status_code == 400


def test_opening_stock_needs_a_branch(biz):
    errors = post(biz, "name,price,opening_stock\nA,1.00,5\n", branch=False).json()["errors"]
    assert "branch" in errors[0]["problems"][0]


def test_semicolon_files_and_blank_lines(biz):
    text = "name;price\n\nA;1.50\n\nB;2.00\n"
    assert len(post(biz, text).json()["items"]) == 2


def test_cashier_cannot_import(biz):
    cashier = biz.add_staff("cashier", "business")
    assert cashier.post(URL, {"csv": GOOD}, format="json").status_code == 403


def test_template_downloads(biz):
    resp = biz.client.get(URL)
    assert resp.status_code == 200
    assert resp.content.decode().lstrip("\ufeff").startswith("name,price")
    xlsx = biz.client.get(URL + "?file=xlsx")
    assert xlsx.status_code == 200
    assert xlsx["Content-Type"].endswith("spreadsheetml.sheet")


def _xlsx_b64(rows):
    import base64
    import io

    from openpyxl import Workbook

    book = Workbook()
    for row in rows:
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    return base64.b64encode(out.getvalue()).decode()


def test_excel_file_imports_with_numeric_barcodes(biz):
    rows = [
        ["Name", "Price", "Barcodes", "Opening stock"],
        ["Milo", 35, 6001234567899, 24.0],  # numbers, as Excel stores them
        ["Rice", 12.5, None, None],
    ]
    body = {"xlsx": _xlsx_b64(rows), "dry_run": False, "branch": str(biz.branch_id)}
    resp = biz.client.post(URL, body, format="json")
    assert resp.status_code == 201, resp.json()
    from apps.catalogue.models import Barcode

    assert Barcode.all_tenants.get().code == "6001234567899"
    assert Product.all_tenants.count() == 2


def test_unreadable_excel_is_refused(biz):
    import base64

    body = {"xlsx": base64.b64encode(b"not a workbook").decode()}
    assert biz.client.post(URL, body, format="json").json()["code"] == "import_unreadable"


def test_export_round_trips_through_import(biz):
    post(biz, GOOD, dry_run=False)
    text = biz.client.get("/api/v1/item-exports?branch=" + str(biz.branch_id)).content.decode()
    assert text.startswith("\ufeffname,price")
    assert "Milo 400g,35.00,Drinks,each,MILO-400,6001234567899,28.50,yes,24" in text
    assert "Loose rice,12.00,Grocery,kg,LOOS-RICE,,9.00,yes,50" in text
    # the same file read back is accepted by the checker (it only complains the items exist)
    errors = post(biz, text).json()["errors"]
    assert all("already used" in " ".join(e["problems"]) for e in errors)
    xlsx = biz.client.get("/api/v1/item-exports?file=xlsx")
    assert xlsx["Content-Type"].endswith("spreadsheetml.sheet")


def test_export_hides_cost_without_permission(biz):
    post(biz, GOOD, dry_run=False)
    cashier = biz.add_staff("cashier", "business")
    text = cashier.get("/api/v1/item-exports").content.decode()
    assert "28.50" not in text


# ---------------------------------------------------------------- updating existing items


def update(biz, text, dry_run=False):
    body = {"csv": text, "dry_run": dry_run, "existing_items": "update", "branch": str(biz.branch_id)}
    return biz.client.post(URL, body, format="json")


@pytest.fixture
def stocked(biz):
    post(biz, GOOD, dry_run=False)
    return biz


def current_price(name):
    p = Product.all_tenants.get(name=name)
    from apps.catalogue.models import Variant

    return Variant.all_tenants.get(product=p).current_price.amount


def test_update_changes_price_by_sku_and_leaves_blank_cells(stocked):
    resp = update(stocked, "name,price,category,sku\nMilo 400g,37.50,,MILO-400\n")
    assert resp.status_code == 201, resp.json()
    report = resp.json()
    assert (report["created"], report["updated"], report["unchanged"]) == (0, 1, 0)
    assert str(current_price("Milo 400g")) == "37.5000"
    milo = Product.all_tenants.get(name="Milo 400g")
    assert milo.category.name == "Drinks"  # blank category left alone
    events = stocked.client.get("/api/v1/audit-events?action=price.changed").json()["results"]
    assert len(events) == 1


def test_update_matches_by_barcode_and_adds_barcodes(stocked):
    text = "name,price,barcodes\nMilo 400g,,6001234567899;6001234567882\n"
    item = update(stocked, text, dry_run=True).json()["items"][0]
    assert item["action"] == "update"
    assert any("new barcodes" in c for c in item["changes"])
    update(stocked, text)
    from apps.catalogue.models import Barcode

    codes = sorted(Barcode.all_tenants.filter(is_active=True).values_list("code", flat=True))
    assert codes == ["6001234567882", "6001234567899"]


def test_update_mixes_new_changed_and_unchanged_rows(stocked):
    text = (
        "name,price,sku\n"
        "Milo 400g,35.00,MILO-400\n"  # same as now
        "Loose rice,13.00,\n"  # no SKU or barcode: a new item
        "Soap,3.00,SOAP\n"
    )
    report = update(stocked, text).json()
    assert (report["created"], report["updated"], report["unchanged"]) == (2, 0, 1)
    assert Product.all_tenants.count() == 5


def test_add_mode_still_refuses_existing_items(stocked):
    errors = post(stocked, "name,price,sku\nMilo,1.00,MILO-400\n").json()["errors"]
    assert "already used" in errors[0]["problems"][0]


def test_sku_and_barcode_of_different_items_is_a_problem(stocked):
    stocked.client.post(
        "/api/v1/products", {"name": "Other", "price": "1", "sku": "OTHER"}, format="json"
    )
    text = "name,price,sku,barcodes\nMilo 400g,1.00,OTHER,6001234567899\n"
    errors = update(stocked, text, dry_run=True).json()["errors"]
    assert "different items" in errors[0]["problems"][0]


def test_update_is_all_or_nothing(stocked):
    text = "name,price,sku\nMilo 400g,40.00,MILO-400\nBad,abc,\n"
    assert update(stocked, text).status_code == 400
    assert str(current_price("Milo 400g")) == "35.0000"


def test_opening_stock_is_not_reset_when_there_is_history(stocked):
    report = update(stocked, "name,price,sku,opening_stock\nMilo 400g,,MILO-400,99\n").json()
    assert report["with_opening_stock"] == 0
    assert "stock history" in report["warnings"][0]["message"]
    assert report["items"][0]["action"] == "unchanged"
