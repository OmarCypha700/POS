"""Golden calculation cases shared with the frontend (ADR-043)."""

import json
from decimal import Decimal
from pathlib import Path

import pytest
from django.conf import settings

from apps.sales import calc

CASES = json.loads(
    (Path(settings.CONTRACTS_DIR) / "test-vectors" / "sale-totals.json").read_text("utf-8")
)["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_sale_totals_vector(case):
    totals = calc.compute(
        [(Decimal(line["quantity"]), Decimal(line["unit_price"])) for line in case["lines"]],
        Decimal(case["tendered"]),
        case["currency"],
    )
    expected = case["expected"]
    assert [str(t) for t in totals.line_totals] == expected["line_totals"]
    assert str(totals.subtotal) == expected["subtotal"]
    assert str(totals.total) == expected["total"]
    assert str(totals.change) == expected["change"]


TENDER_CASES = json.loads(
    (Path(settings.CONTRACTS_DIR) / "test-vectors" / "sale-totals.json").read_text("utf-8")
)["tender_cases"]


@pytest.mark.parametrize("case", TENDER_CASES, ids=[c["name"] for c in TENDER_CASES])
def test_tender_allocation_vector(case):
    result = calc.allocate_tenders(
        Decimal(case["total"]),
        [(t["method"], Decimal(t["amount"])) for t in case["tenders"]],
        case["currency"],
    )
    expected = case["expected"]
    assert str(result.tendered) == expected["tendered"]
    assert str(result.cash) == expected["cash"]
    assert str(result.non_cash) == expected["non_cash"]
    assert str(result.change) == expected["change"]
    assert [str(c) for c in result.tender_changes] == expected["tender_changes"]
    assert result.paid_in_full is expected["paid_in_full"]
    assert result.non_cash_over_total is expected["non_cash_over_total"]


DISCOUNTS = json.loads(
    (Path(settings.CONTRACTS_DIR) / "test-vectors" / "discounts.json").read_text("utf-8")
)


@pytest.mark.parametrize("case", DISCOUNTS["cases"], ids=[c["name"] for c in DISCOUNTS["cases"]])
def test_discount_vector(case):
    priced = calc.price_sale(case["lines"], case["currency"], case["sale_discount"])
    expected = case["expected"]
    for field in ("line_totals", "line_discounts", "sale_discount_shares", "net_line_totals"):
        assert [str(v) for v in getattr(priced, field)] == expected[field], field
    for field in ("subtotal", "sale_discount", "discount_total", "total", "max_discount_percent"):
        assert str(getattr(priced, field)) == expected[field], field


@pytest.mark.parametrize(
    "case", DISCOUNTS["error_cases"], ids=[c["name"] for c in DISCOUNTS["error_cases"]]
)
def test_discount_error_vector(case):
    with pytest.raises(calc.DiscountError) as raised:
        calc.price_sale(case["lines"], case["currency"], case["sale_discount"])
    assert raised.value.code == case["error"]


REVERSALS = json.loads(
    (Path(settings.CONTRACTS_DIR) / "test-vectors" / "reversals.json").read_text("utf-8")
)


@pytest.mark.parametrize("case", REVERSALS["return_cases"], ids=lambda c: c["name"])
def test_return_vector(case):
    priced = calc.return_amounts(case["lines"], case["already"], case["items"], case["currency"])
    assert [str(a) for a in priced.line_amounts] == case["expected"]["line_amounts"]
    assert str(priced.refund_total) == case["expected"]["refund_total"]


@pytest.mark.parametrize("case", REVERSALS["return_error_cases"], ids=lambda c: c["name"])
def test_return_error_vector(case):
    with pytest.raises(calc.ReturnError) as caught:
        calc.return_amounts(case["lines"], case["already"], case["items"], case["currency"])
    assert caught.value.code == case["error"]


@pytest.mark.parametrize("case", REVERSALS["refund_cases"], ids=lambda c: c["name"])
def test_refund_vector(case):
    paid = calc.paid_by_method(case["tenders"], case["currency"])
    assert {m: str(v) for m, v in paid.items()} == case["expected"]["paid"]
    checked = calc.refund_check(paid, case["refunded_before"], case["refunds"], case["currency"])
    assert checked == {k: case["expected"][k] for k in ("remaining", "over")}
