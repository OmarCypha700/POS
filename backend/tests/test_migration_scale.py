"""Step 9.0 (doc 25 §5.8): how long a large business takes to export, check and import.

A business is built through the same sync path the tills use, so every ledger, total and
audit entry is consistent: several branches, each with its registers, hundreds of
products, and sales of one to six lines paid in cash or mobile money. It is then exported,
validated and imported into a second, empty database, which must reconcile.

Slow: excluded from the normal run. The size comes from ACPOS_SCALE_SALES (default 2,000):

    ACPOS_DB=postgres ACPOS_SCALE_SALES=50000 pytest -m slow -s tests/test_migration_scale.py

ACPOS_SCALE_REPORT=<file> also writes the figures as JSON.
"""

import ctypes
import json
import os
import random
import sys
import time
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from django.db import connection

from apps.migration import package
from apps.migration.entities import ENTITIES
from apps.platform_core.context import tenant_context

from .sync_helpers import Till, product
from .test_data_export import TARGET, _prepare_empty_installation

# Committed as it goes, as a real shop's data is. Inside one test-wide transaction PostgreSQL
# can neither clean up old row versions nor collect statistics, so the build slows to a halt.
pytestmark = [
    pytest.mark.slow,
    pytest.mark.django_db(transaction=True, databases=["default", TARGET]),
]

SALES = int(os.environ.get("ACPOS_SCALE_SALES", "2000"))
BRANCHES = 3
REGISTERS_PER_BRANCH = 2
PRODUCTS = 300
BATCH = 200
PROGRESS = 1000


def _peak_memory_mb():
    """The process's peak memory so far (Windows: peak working set; elsewhere: max RSS)."""
    if sys.platform == "win32":

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        info = kernel32.K32GetProcessMemoryInfo
        info.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
        assert info(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
        return counters.PeakWorkingSetSize / 2**20
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def _build(biz, rng):
    setup_started = time.perf_counter()
    c = biz.client
    branches = [biz.branch_id]
    for n in range(1, BRANCHES):
        resp = c.post("/api/v1/branches", {"code": f"B{n}", "name": f"Branch {n}"}, format="json")
        assert resp.status_code == 201, resp.json()
        branches.append(resp.json()["id"])
    registers = [biz.register_id]
    for b, branch in enumerate(branches):
        for r in range(REGISTERS_PER_BRANCH - (1 if branch == biz.branch_id else 0)):
            resp = c.post(
                "/api/v1/registers",
                {"branch": branch, "code": f"R{b}{r}", "name": f"Till {b}.{r}"},
                format="json",
            )
            assert resp.status_code == 201, resp.json()
            registers.append(resp.json()["id"])
    stock = SALES * 2  # enough that no sale goes below zero
    products = []
    for n in range(PRODUCTS):
        price = f"{rng.randint(100, 20000) / 100:.2f}"
        item = product(c, f"Item {n:04d}", price, stock=stock, branch=branches[0])
        for branch in branches[1:]:
            resp = c.post(
                "/api/v1/stock-adjustments",
                {"variant": item["variant_id"], "branch": branch, "counted_quantity": str(stock)},
                format="json",
            )
            assert resp.status_code == 201, resp.json()
        products.append(item)

    # One cashier's device per register, as in a real shop.
    tills = []
    for register in registers:
        cashier = biz.add_staff("cashier", "business")
        resp = cashier.post(
            "/api/v1/devices/current/register", {"register": register}, format="json"
        )
        assert resp.status_code == 200, resp.json()
        tills.append(Till(cashier, register))
    batches = [[] for _ in tills]
    lines = 0
    setup_seconds = time.perf_counter() - setup_started
    started = time.perf_counter()
    for n in range(SALES):
        items = [(p, rng.randint(1, 3)) for p in rng.sample(products, rng.randint(1, 6))]
        lines += len(items)
        t = n % len(tills)
        if rng.random() < 0.3:
            total = sum(Decimal(p["price"]).quantize(Decimal("0.01")) * q for p, q in items)
            event = tills[t].sale(items, tenders=[("momo", str(total), f"MP{n}")])
        else:
            event = tills[t].sale(items)
        batches[t].append(event)
        if len(batches[t]) == BATCH or n >= SALES - len(tills):
            if batches[t]:
                results = tills[t].push(*batches[t])["results"]
                odd = [r for r in results if r["status"] != "accepted"]
                assert not odd, [r.get("conflicts") or r.get("status") for r in odd[:2]]
                batches[t] = []
        if (n + 1) % PROGRESS == 0:
            print(f"built {n + 1} sales in {time.perf_counter() - started:.0f}s", flush=True)
    return {
        "sale_lines": lines,
        "setup_seconds": round(setup_seconds, 1),
        "sales_seconds": round(time.perf_counter() - started, 1),
    }


def test_a_large_business_exports_validates_and_imports(make_business, tmp_path, settings):
    settings.ACCESS_TOKEN_TTL = timedelta(days=1)  # building takes longer than 15 minutes
    rng = random.Random(90)  # the same business every run
    biz = make_business(plan="business")
    figures = {
        "database": connection.vendor,
        "sales": SALES,
        "branches": BRANCHES,
        "registers": BRANCHES * REGISTERS_PER_BRANCH,
        "products": PRODUCTS,
    }
    figures.update(_build(biz, rng))
    figures["memory_after_build_mb"] = round(_peak_memory_mb())

    path = tmp_path / "business.zip"
    started = time.perf_counter()
    with path.open("w+b") as out:  # read back: the export checks itself
        package.export_package(biz.tenant_id, out)
    figures["export_seconds"] = round(time.perf_counter() - started, 1)
    figures["package_mb"] = round(path.stat().st_size / 2**20, 1)
    figures["memory_after_export_mb"] = round(_peak_memory_mb())

    started = time.perf_counter()
    with path.open("rb") as source:
        report = package.validate_package(source)
    figures["validate_seconds"] = round(time.perf_counter() - started, 1)
    assert report["ok"], report["problems"]
    figures["memory_after_validate_mb"] = round(_peak_memory_mb())

    _prepare_empty_installation()
    started = time.perf_counter()
    with path.open("rb") as source:
        result = package.import_package(source, using=TARGET)
    figures["import_seconds"] = round(time.perf_counter() - started, 1)
    figures["memory_after_import_mb"] = round(_peak_memory_mb())
    assert result["ok"], result["problems"]

    with tenant_context(biz.tenant_id):
        rows = {e.name: package.rows_of_tenant(e, biz.tenant_id, TARGET).count() for e in ENTITIES}
    figures["rows"] = sum(rows.values())
    figures["largest"] = dict(sorted(rows.items(), key=lambda kv: -kv[1])[:6])
    assert package.database_totals(biz.tenant_id, using=TARGET) == package.database_totals(
        biz.tenant_id
    )

    print("\n9.0 scale: " + json.dumps(figures, indent=2))
    if os.environ.get("ACPOS_SCALE_REPORT"):
        Path(os.environ["ACPOS_SCALE_REPORT"]).write_text(json.dumps(figures, indent=2))
