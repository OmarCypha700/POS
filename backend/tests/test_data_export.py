"""Step 3.7: data export as a migration package (doc 06 §10–11; exit criterion 7).

The owner downloads everything; the package validates (checksums, counts, relationships,
ledgers, audit trail, totals) and re-imports into an empty installation with identical totals.
"""

import io
import json
import zipfile

import pytest
from django.apps import apps

from apps.access_control.models import Permission
from apps.accounts.models import User
from apps.audit.services import verify_chain
from apps.migration import package
from apps.migration.entities import ENTITIES, EXCLUDED_MODELS, FORMAT_VERSION, PLATFORM_MODELS
from apps.subscriptions.models import Entitlement, Plan

from .sync_helpers import Till, product

TARGET = "import_target"


# ---------------------------------------------------------------- the format is explicit


def test_every_model_is_exported_or_deliberately_left_out():
    listed = {e.model for e in ENTITIES} | set(EXCLUDED_MODELS) | PLATFORM_MODELS
    project = {m._meta.label for m in apps.get_models() if m.__module__.startswith("apps.")}
    assert project - listed == set(), "add new models to apps/migration/entities.py"


@pytest.mark.parametrize("entity", ENTITIES, ids=[e.name for e in ENTITIES])
def test_every_field_is_exported_or_deliberately_left_out(entity):
    model = apps.get_model(entity.model)
    actual = {f.attname for f in model._meta.concrete_fields}
    covered = set(entity.fields) | set(entity.excluded) | set(entity.by_key)
    assert actual == covered, "update the field list in apps/migration/entities.py"


# ---------------------------------------------------------------- a real business


@pytest.fixture
def shop(make_business):
    biz = make_business()
    milo = product(
        biz.client, "Milo 400g", "35.00", stock=50, branch=biz.branch_id, cost_price="25.00"
    )
    soap = product(biz.client, "Key Soap", "6.50", stock=30, branch=biz.branch_id)
    t = Till(biz.client, biz.register_id)
    new = t.customer("Ama")
    ama = new["payload"]["customer"]["id"]
    results = t.push(
        new,
        t.sale([(milo, 2)], tenders=[("cash", "100.00")]),
        t.sale([(milo, 1), (soap, 1)], tenders=[("momo", "20.00"), ("cash", "25.00")]),
        t.sale([(milo, 2)], tenders=[("cash", "20.00"), ("credit", "50.00")], customer_id=ama),
        t.payment(ama, "30.00", method="cash"),
        t.expense("15.00"),
    )["results"]
    assert all(r["status"] == "accepted" for r in results), results
    biz.add_staff("cashier", "register", [biz.register_id], name="Kofi")
    return biz


def download(client):
    resp = client.get("/api/v1/data-export")
    assert resp.status_code == 200, getattr(resp, "data", resp)
    assert resp["Content-Type"] == "application/zip"
    assert "attachment" in resp["Content-Disposition"]
    return b"".join(resp.streaming_content)


@pytest.mark.django_db
def test_the_owner_downloads_a_package_that_validates(shop):
    data = download(shop.client)
    report = package.validate_package(io.BytesIO(data))
    assert report["ok"], report["problems"]
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        manifest = json.loads(zf.read("manifest.json"))
        inside = json.loads(zf.read("validation.json"))
        everything = b"".join(zf.read(n) for n in zf.namelist())
    assert manifest["format_version"] == FORMAT_VERSION
    assert manifest["tenant_id"] == shop.tenant_id
    counts = {e["entity"]: e["count"] for e in manifest["entities"]}
    assert counts["sales.sale"] == 3
    assert counts["accounts.user"] == 2
    assert manifest["totals"]["sales"] == {"count": 3, "total": "181.5000"}
    assert manifest["totals"]["tenders_by_method"] == {
        "cash": "111.5000",
        "credit": "50.0000",
        "momo": "20.0000",
    }
    assert manifest["totals"]["customer_balances_total"] == "20.0000"
    assert manifest["totals"]["expenses"]["total"] == "15.0000"
    assert inside["ok"] is True
    # Secrets never leave: no password hashes, PINs or sign-in tokens.
    assert "accounts.user.password" in manifest["not_included"]
    assert "accounts.DeviceToken" in manifest["not_included"]
    owner = User.objects.get(email=shop.email)
    assert owner.password.encode() not in everything
    assert b'"password"' not in everything and b"token_hash" not in everything
    assert shop.tokens["access_token"].encode() not in everything


@pytest.mark.django_db
def test_the_export_holds_only_this_business(shop, make_business):
    other = make_business("Other shop")
    Till(other.client, other.register_id)
    data = download(shop.client)
    assert other.tenant_id.encode() not in data
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert other.tenant_id.encode() not in b"".join(zf.read(n) for n in zf.namelist())
        assert b"Other shop" not in b"".join(zf.read(n) for n in zf.namelist())


@pytest.mark.django_db
def test_only_the_owner_downloads_and_it_is_audited(shop):
    manager = shop.add_staff("general_manager")
    assert manager.get("/api/v1/data-export").status_code == 403
    download(shop.client)
    events = shop.client.get("/api/v1/audit-events").json()["results"]
    exported = [e for e in events if e["action"] == "data.exported"]
    assert len(exported) == 1 and exported[0]["after"]["counts"]["sales.sale"] == 3


# ---------------------------------------------------------------- damaged packages


def _rewrite(data, name, change):
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for item in src.namelist():
            body = src.read(item)
            dst.writestr(item, change(body) if item == name else body)
    return out.getvalue()


@pytest.mark.django_db
def test_damaged_packages_are_refused(shop):
    data = download(shop.client)
    sales_file = next(e.file for e in ENTITIES if e.name == "sales.sale")
    edited = _rewrite(data, sales_file, lambda b: b.replace(b'"70.0000"', b'"71.0000"', 1))
    report = package.validate_package(io.BytesIO(edited))
    assert not report["ok"] and "checksum" in report["problems"][0]

    def newer(body):
        manifest = json.loads(body)
        manifest["format_version"] = "2.0"
        return json.dumps(manifest).encode()

    report = package.validate_package(io.BytesIO(_rewrite(data, "manifest.json", newer)))
    assert not report["ok"] and "cannot be read" in report["problems"][0]
    assert package.validate_package(io.BytesIO(b"not a zip"))["problems"] == [
        "This is not a zip file."
    ]


@pytest.mark.django_db
def test_consistent_tampering_is_caught_by_the_totals(shop):
    data = download(shop.client)
    expense_file = next(e.file for e in ENTITIES if e.name == "expenses.expense")

    def rewrite_both(src_data):
        # Change an amount and fix the checksum, as a careful forger would.
        import hashlib

        with zipfile.ZipFile(io.BytesIO(src_data)) as zf:
            body = zf.read(expense_file).replace(b'"15.0000"', b'"1.0000"')
            manifest = json.loads(zf.read("manifest.json"))
        for entry in manifest["entities"]:
            if entry["file"] == expense_file:
                entry["sha256"] = hashlib.sha256(body).hexdigest()
        step = _rewrite(src_data, expense_file, lambda _b: body)
        return _rewrite(step, "manifest.json", lambda _b: json.dumps(manifest).encode())

    report = package.validate_package(io.BytesIO(rewrite_both(data)))
    assert not report["ok"]
    assert "Totals in the files do not match the manifest" in report["problems"]


# ---------------------------------------------------------------- re-import


def _prepare_empty_installation():
    """The destination's own platform data (normally created by its `migrate`)."""
    Permission.objects.using(TARGET).bulk_create(
        list(Permission.objects.all()), ignore_conflicts=True
    )
    for plan in Plan.objects.all():
        Plan.objects.using(TARGET).get_or_create(
            code=plan.code, defaults={"name": plan.name, "version": plan.version}
        )
    for e in Entitlement.objects.select_related("plan"):
        Entitlement.objects.using(TARGET).get_or_create(
            plan=Plan.objects.using(TARGET).get(code=e.plan.code),
            key=e.key,
            defaults={"value": e.value},
        )


@pytest.mark.django_db(databases=["default", TARGET])
def test_it_reimports_into_an_empty_installation_with_identical_totals(shop):
    data = download(shop.client)
    _prepare_empty_installation()
    result = package.import_package(io.BytesIO(data), using=TARGET)
    assert result["ok"], result["problems"]
    source = package.database_totals(shop.tenant_id)
    assert package.database_totals(shop.tenant_id, using=TARGET) == source
    assert verify_chain(shop.tenant_id, using=TARGET) == (True, None)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        manifest = json.loads(zf.read("manifest.json"))
    for entry in manifest["entities"]:
        entity = next(e for e in ENTITIES if e.name == entry["entity"])
        assert package.rows_of_tenant(entity, shop.tenant_id, TARGET).count() == entry["count"], (
            entity.name
        )
    # Records keep their ids and times; people must set a new password.
    owner = User.objects.using(TARGET).get(email=shop.email)
    assert owner.created_at == User.objects.get(email=shop.email).created_at
    assert not owner.has_usable_password()


@pytest.mark.django_db(databases=["default", TARGET])
def test_a_business_is_imported_only_once(shop):
    data = download(shop.client)
    _prepare_empty_installation()
    assert package.import_package(io.BytesIO(data), using=TARGET)["ok"]
    with pytest.raises(package.PackageError) as caught:
        package.import_package(io.BytesIO(data), using=TARGET)
    assert any("already on this installation" in p for p in caught.value.problems)


@pytest.mark.django_db(databases=["default", TARGET])
def test_import_into_an_installation_without_the_platform_data_is_refused(shop):
    data = download(shop.client)
    with pytest.raises(package.PackageError) as caught:
        package.import_package(io.BytesIO(data), using=TARGET)
    assert any("Unknown" in p for p in caught.value.problems)
    assert not User.objects.using(TARGET).exists()  # nothing half-imported
