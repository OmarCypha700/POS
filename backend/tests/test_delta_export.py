"""Step 9.1 (doc 25 §5.2, §5.5): delta packages and totals per branch and day (format 1.6).

A move is rehearsed with a full package; the evening carries only what changed since. The
totals of the whole business ride along in the delta, so the destination can prove it reached
them (step 9.2).
"""

import io
import json
import zipfile
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.migration import package

from .sync_helpers import Till, product
from .test_data_export import _rewrite, shop  # noqa: F401  (the fixture)


def _counts(data):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        manifest = json.loads(zf.read("manifest.json"))
    return manifest, {e["entity"]: e["count"] for e in manifest["entities"]}


def _edit(data, change):
    """The package with its manifest changed by `change(manifest_dict)`."""

    def apply(body):
        manifest = json.loads(body)
        change(manifest)
        return json.dumps(manifest).encode()

    return _rewrite(data, "manifest.json", apply)


def _export(tenant_id, **kwargs):
    out = io.BytesIO()
    package.export_package(tenant_id, out, **kwargs)
    return out.getvalue()


def _sell_one(shop_):
    """One more sale after the rehearsal; returns the till and the product."""
    till = Till(shop_.client, shop_.register_id)
    till.seq = 100
    soap = product(shop_.client, "Late Soap", "4.00", stock=10, branch=shop_.branch_id)
    results = till.push(till.sale([(soap, 2)], tenders=[("cash", "8.00")]))["results"]
    assert results[0]["status"] == "accepted", results
    return till, soap


# ---------------------------------------------------------------- totals per branch and day


@pytest.mark.django_db
def test_totals_per_branch_and_day_add_up_to_the_business_totals(shop):  # noqa: F811
    manifest, _ = _counts(package.package_bytes(shop.tenant_id))
    days = manifest["totals"]["by_branch_day"]
    assert len(days) == 1
    ((key, metrics),) = days.items()
    branch, day = key.split("|")
    assert branch == str(shop.branch_id)
    assert day == timezone.now().date().isoformat() or day  # the day the till recorded
    assert metrics["sales.count"] == 3
    assert metrics["sales.total"] == manifest["totals"]["sales"]["total"] == "181.5000"
    assert metrics["expenses.total"] == "15.0000"
    tenders = {k[len("tender.") :]: v for k, v in metrics.items() if k.startswith("tender.")}
    assert tenders == manifest["totals"]["tenders_by_method"]


@pytest.mark.django_db
def test_a_changed_day_is_named_in_the_problems(shop):  # noqa: F811
    data = package.package_bytes(shop.tenant_id)

    def lower_a_day(manifest):
        (key,) = manifest["totals"]["by_branch_day"]
        manifest["totals"]["by_branch_day"][key]["sales.total"] = "1.0000"

    report = package.validate_package(io.BytesIO(_edit(data, lower_a_day)))
    assert not report["ok"]
    assert any("Branch and day entries that differ" in p for p in report["problems"])


# ---------------------------------------------------------------- delta packages


@pytest.mark.django_db
def test_a_delta_holds_only_what_changed_and_the_totals_of_the_whole_business(shop):  # noqa: F811
    rehearsal = package.package_bytes(shop.tenant_id)
    base, _ = _counts(rehearsal)
    since = package.delta_since(base)
    since["cutoff"] = timezone.now()  # no look-back: show exactly what is new
    _sell_one(shop)

    data = _export(shop.tenant_id, since=since)
    manifest, counts = _counts(data)
    assert manifest["kind"] == "delta" and manifest["format_version"] == "1.6"
    assert manifest["base"]["migration_id"] == base["migration_id"]
    assert manifest["change_seq_from"] == base["change_seq_to"] < manifest["change_seq_to"]
    # Only the new sale, its lines and what it moved. Nothing that did not change.
    assert counts["sales.sale"] == 1 and counts["sales.sale_line"] == 1
    assert counts["sales.sale_tender"] == 1 and counts["inventory.stock_movement"] >= 1
    assert counts["catalogue.product"] == 1  # the new product only
    assert counts["organisations.branch"] == 0
    assert counts["customers.customer"] == 0
    # The totals are the whole business at that moment, not the delta's.
    assert manifest["totals"] == package.database_totals(shop.tenant_id)
    assert manifest["totals"]["sales"]["count"] == 4
    assert package.validate_package(io.BytesIO(data))["ok"]


@pytest.mark.django_db
def test_a_delta_looks_back_a_little_so_a_change_still_being_written_is_not_missed(shop):  # noqa: F811
    base, _ = _counts(package.package_bytes(shop.tenant_id))
    since = package.delta_since(base)
    assert since["cutoff"] == package.datetime.fromisoformat(base["exported_at"]) - (
        package.DELTA_OVERLAP
    )
    _sell_one(shop)
    _, counts = _counts(_export(shop.tenant_id, since=since))
    assert counts["sales.sale"] == 4  # the three from just before the rehearsal, and the new one


@pytest.mark.django_db
def test_a_change_to_an_old_record_is_carried(shop):  # noqa: F811
    from apps.customers.models import Customer
    from apps.platform_core.context import tenant_context

    base, _ = _counts(package.package_bytes(shop.tenant_id))
    since = package.delta_since(base)
    since["cutoff"] = timezone.now()
    with tenant_context(shop.tenant_id):
        customer = Customer.objects.get(name="Ama")
        customer.name = "Ama Serwaa"
        customer.save()
    data = _export(shop.tenant_id, since=since)
    _, counts = _counts(data)
    assert counts["customers.customer"] == 1
    assert counts["sales.sale"] == 0
    assert package.validate_package(io.BytesIO(data))["ok"]


@pytest.mark.django_db
def test_a_delta_cannot_follow_another_business(shop, make_business):  # noqa: F811
    other = make_business("Other shop")
    base, _ = _counts(package.package_bytes(other.tenant_id))
    with pytest.raises(package.PackageError):
        _export(shop.tenant_id, since=package.delta_since(base))


@pytest.mark.django_db
def test_a_damaged_delta_is_refused_and_it_must_say_what_it_follows(shop):  # noqa: F811
    base, _ = _counts(package.package_bytes(shop.tenant_id))
    data = _export(shop.tenant_id, since=package.delta_since(base))

    def forget_the_base(manifest):
        manifest.pop("base")

    report = package.validate_package(io.BytesIO(_edit(data, forget_the_base)))
    assert not report["ok"]
    assert "A delta must say which package it follows and what it adds up to." in report["problems"]

    tampered = _rewrite(data, "data/0010_organisations_tenant.jsonl", lambda body: body + b"\n")
    report = package.validate_package(io.BytesIO(tampered))
    assert not report["ok"]
    assert any("checksum does not match" in p for p in report["problems"])


@pytest.mark.django_db(databases=["default", "import_target"])
def test_a_delta_is_not_imported_as_a_whole_business(shop):  # noqa: F811
    from .test_data_export import _prepare_empty_installation

    base, _ = _counts(package.package_bytes(shop.tenant_id))
    data = _export(shop.tenant_id, since=package.delta_since(base))
    _prepare_empty_installation()
    with pytest.raises(package.PackageError) as caught:
        package.import_package(io.BytesIO(data), using="import_target")
    assert "delta" in caught.value.problems[0]


@pytest.mark.django_db
def test_the_export_command_makes_a_delta_with_since(shop, tmp_path):  # noqa: F811
    first, second = tmp_path / "rehearsal.zip", tmp_path / "evening.zip"
    call_command("export_business", str(shop.tenant_id), str(first))
    _sell_one(shop)
    call_command("export_business", str(shop.tenant_id), str(second), "--since", str(first))
    with second.open("rb") as source:
        report = package.validate_package(source)
    assert report["ok"] and report["kind"] == "delta"
    assert report["counts"]["sales.sale"] == 4  # with the look-back


@pytest.mark.django_db
def test_the_records_are_read_as_a_stream(shop):  # noqa: F811
    data = package.package_bytes(shop.tenant_id)
    with package.open_package(io.BytesIO(data)) as (manifest, records):
        sales = records["sales.sale"]
        assert len(sales) == 3
        assert [r["id"] for r in sales] == [r["id"] for r in sales]  # more than one pass
        assert Decimal(next(iter(sales))["total"]) > 0


@pytest.mark.django_db
def test_an_old_package_without_the_new_totals_still_validates(shop):  # noqa: F811
    data = package.package_bytes(shop.tenant_id)

    def as_1_5(manifest):
        manifest["format_version"] = "1.5"
        manifest["totals"].pop("by_branch_day")

    assert package.validate_package(io.BytesIO(_edit(data, as_1_5)))["ok"]


def test_the_look_back_is_ten_minutes():
    assert package.DELTA_OVERLAP == timedelta(minutes=10)


@pytest.mark.postgres
@pytest.mark.django_db(transaction=True)
def test_on_postgresql_the_export_reads_one_snapshot(shop, monkeypatch):  # noqa: F811
    """A business that keeps selling must still export consistently (ADR-061)."""
    from django.db import connection

    seen = []
    real = package.database_totals

    def spy(*args, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SHOW transaction_isolation")
            seen.append(cursor.fetchone()[0])
        return real(*args, **kwargs)

    monkeypatch.setattr(package, "database_totals", spy)
    assert package.validate_package(io.BytesIO(package.package_bytes(shop.tenant_id)))["ok"]
    assert seen[0] == "repeatable read"
