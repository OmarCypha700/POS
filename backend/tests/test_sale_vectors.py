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
