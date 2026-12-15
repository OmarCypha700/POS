"""Step 3.7: data export as a migration package (doc 06 §10–11; exit criterion 7).

The owner downloads everything; the package validates (checksums, counts, relationships,
ledgers, audit trail, totals) and re-imports into an empty installation with identical totals.
"""

import io
import json
import zipfile

import pytest
from django.apps import apps
from django.core.management import call_command

from apps.access_control.models import Permission
from apps.accounts.models import User
from apps.audit.services import verify_chain
from apps.migration import package
from apps.migration.entities import ENTITIES, EXCLUDED_MODELS, FORMAT_VERSION, PLATFORM_MODELS
from apps.platform_core.context import tenant_context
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
def test_the_export_command_puts_the_business_in_scope_itself(shop, tmp_path):
    """Outside a request nothing is in scope; on PostgreSQL row-level security then hid
    every sale and the export failed its own check (step 9.0)."""
    path = tmp_path / "business.zip"
    call_command("export_business", str(shop.tenant_id), str(path))
    with path.open("rb") as source:
        report = package.validate_package(source)
    assert report["ok"], report["problems"]
    assert report["counts"]["sales.sale"] > 0 and report["counts"]["inventory.stock_level"] > 0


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
    with tenant_context(shop.tenant_id):
        for entry in manifest["entities"]:
            entity = next(e for e in ENTITIES if e.name == entry["entity"])
            count = package.rows_of_tenant(entity, shop.tenant_id, TARGET).count()
            assert count == entry["count"], entity.name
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


# ---------------------------------------------------------------- format 1.1 (step 4.10)

# Totals added in format 1.1; a 1.0 package has none of them.
NEW_IN_1_1 = (
    "discounts_total",
    "reversals",
    "refunds_by_method",
    "shifts",
    "cash_movements_by_kind",
    "stock_movements",
    "transfers_by_status",
    "stocktakes_by_status",
    "purchase_orders_by_status",
    "goods_received",
    "approvals",
)


@pytest.fixture
def phase4_shop(make_business):
    """Every kind of Phase 4 record: sizes, a shift with a pay-out, a discount, a return and
    a void, a transfer, a stocktake, an order received in part, a supplier payment, and an
    approval."""
    biz = make_business()
    c = biz.client
    second = c.post("/api/v1/branches", {"code": "KSI", "name": "Kumasi"}, format="json")
    second = second.json()["id"]
    fanta = c.post(
        "/api/v1/products",
        {"name": "Fanta", "price": "6.00", "cost_price": "4.50", "sku": "F330"},
        format="json",
    ).json()
    size = c.post(
        f"/api/v1/products/{fanta['id']}/variants",
        {"name": "500ml", "price": "8.00", "cost_price": "6.20", "default_name": "330ml"},
        format="json",
    )
    assert size.status_code == 201, size.json()
    milo = product(c, "Milo", "35.00", stock=20, branch=biz.branch_id, cost_price="28.50")
    sugar = product(c, "Sugar", "12.00", stock=20, branch=biz.branch_id, cost_price="10.00")

    till = Till(c, biz.register_id)
    opened = till.open_shift("100.00")
    shift_id = opened["payload"]["shift"]["id"]
    sales = [
        till.sale([(milo, 2), (sugar, 1)], tendered="100.00", shift_id=shift_id),
        till.sale(
            [(milo, 1, {"discount": {"type": "percent", "value": "4"}})],
            sale_discount={"type": "amount", "value": "0.50"},
            shift_id=shift_id,
        ),
        till.sale([(sugar, 3)], tenders=[("momo", "36.00", "MP1")], shift_id=shift_id),
        till.sale([(sugar, 1)], shift_id=shift_id),
    ]
    events = [opened, *sales, till.cash_movement(shift_id, "payout", "5.00", reason="Porter")]
    events += [
        till.return_items(sales[0], [(0, 1)], shift_id=shift_id),
        till.void(sales[3], shift_id=shift_id),
    ]
    for event in events:
        pushed = till.push_one(event)
        assert pushed["status"].startswith("accepted"), pushed
    closed = till.close_shift(shift_id, counted="190.00", expected="190.00")
    assert till.push_one(closed)["status"].startswith("accepted")

    sent = c.post(
        "/api/v1/stock-transfers",
        {
            "from_branch": biz.branch_id,
            "to_branch": second,
            "lines": [{"variant": milo["variant_id"], "quantity": "3"}],
        },
        format="json",
    )
    assert sent.status_code == 201, sent.json()
    got = c.post(f"/api/v1/stock-transfers/{sent.json()['id']}/receive", {}, format="json")
    assert got.status_code == 200, got.json()
    take = c.post("/api/v1/stocktakes", {"branch": biz.branch_id}, format="json").json()
    counted = c.post(
        f"/api/v1/stocktakes/{take['id']}/count",
        {"variant": sugar["variant_id"], "counted": "15"},
        format="json",
    )
    assert counted.status_code == 200, counted.json()
    submitted = c.post(f"/api/v1/stocktakes/{take['id']}/submit", {}, format="json").json()
    if submitted["status"] == "waiting_approval":  # 5 of 20 sugar missing: over the limits
        approved = c.post(
            f"/api/v1/stocktakes/{take['id']}/approve",
            {"reason": "Counted twice"},
            format="json",
        )
        assert approved.status_code == 200, approved.json()
        submitted = approved.json()
    assert submitted["status"] == "applied", submitted

    supplier = c.post("/api/v1/suppliers", {"name": "Tema Wholesale"}, format="json").json()
    order = c.post(
        "/api/v1/purchase-orders",
        {
            "supplier": supplier["id"],
            "branch": biz.branch_id,
            "lines": [{"variant": sugar["variant_id"], "quantity": "10", "unit_cost": "9.50"}],
        },
        format="json",
    ).json()
    assert c.post(f"/api/v1/purchase-orders/{order['id']}/place").status_code == 200
    received = c.post(
        "/api/v1/goods-receipts",
        {
            "purchase_order": order["id"],
            "lines": [{"variant": sugar["variant_id"], "quantity": "6"}],
        },
        format="json",
    )
    assert received.status_code == 201, received.json()
    paid = c.post(
        f"/api/v1/suppliers/{supplier['id']}/payments",
        {"amount": "20.00", "method": "momo", "reference": "MM-1"},
        format="json",
    )
    assert paid.status_code == 201, paid.json()
    return biz


def _manifest(data):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return json.loads(zf.read("manifest.json"))


@pytest.mark.django_db(databases=["default", TARGET])
def test_phase_4_records_round_trip_with_identical_totals(phase4_shop):
    """Exit criterion 9: format 1.1 re-imports with identical totals, Phase 4 included."""
    data = download(phase4_shop.client)
    assert package.validate_package(io.BytesIO(data))["ok"]
    totals = _manifest(data)["totals"]
    assert totals["reversals"]["by_kind"] == {"return": 1, "void": 1}
    assert totals["shifts"]["by_status"] == {"closed": 1}
    assert totals["shifts"]["opening_float"] == "100.0000"
    assert totals["cash_movements_by_kind"] == {"payout": "5.0000"}
    assert totals["discounts_total"] != "0.0000"
    assert totals["transfers_by_status"] == {"received": 1}
    assert totals["stocktakes_by_status"] == {"applied": 1}
    assert totals["purchase_orders_by_status"] == {"partly_received": 1}
    assert totals["goods_received"] == {"count": 1, "total": "57.0000"}
    assert totals["supplier_balances_total"] == "37.0000"
    assert set(totals["stock_movements"]["quantity_by_reason"]) >= {
        "sale",
        "return",
        "transfer_out",
        "transfer_in",
        "stocktake",
        "receipt",
    }
    _prepare_empty_installation()
    result = package.import_package(io.BytesIO(data), using=TARGET)
    assert result["ok"], result["problems"]
    assert package.database_totals(phase4_shop.tenant_id, using=TARGET) == (
        package.database_totals(phase4_shop.tenant_id)
    )


def _as_version_1_0(data):
    manifest = _manifest(data)
    manifest["format_version"] = "1.0"
    for key in NEW_IN_1_1:
        manifest["totals"].pop(key)
    return _rewrite(data, "manifest.json", lambda _b: json.dumps(manifest).encode())


@pytest.mark.django_db(databases=["default", TARGET])
def test_a_format_1_0_package_still_validates_and_imports(shop):
    old = _as_version_1_0(download(shop.client))
    assert package.validate_package(io.BytesIO(old))["ok"]
    _prepare_empty_installation()
    result = package.import_package(io.BytesIO(old), using=TARGET)
    assert result["ok"], result["problems"]


@pytest.mark.django_db
def test_a_format_1_1_package_must_carry_every_total(shop):
    data = download(shop.client)
    manifest = _manifest(data)
    del manifest["totals"]["reversals"]
    short = _rewrite(data, "manifest.json", lambda _b: json.dumps(manifest).encode())
    report = package.validate_package(io.BytesIO(short))
    assert not report["ok"]
    assert "Totals in the files do not match the manifest" in report["problems"]


# ---------------------------------------------------------------- format 1.2 (step 5.2)


def _as_version_1_1(data):
    """A package as a format 1.1 installation made it: approval rules without waiting
    times."""
    import hashlib

    policy_file = next(e.file for e in ENTITIES if e.name == "approvals.policy")
    manifest = _manifest(data)
    manifest["format_version"] = "1.1"
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        rows = [json.loads(line) for line in zf.read(policy_file).decode().splitlines() if line]
    for row in rows:
        row.pop("pending_minutes")
        row.pop("approved_minutes")
    body = "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in rows)
    entry = next(e for e in manifest["entities"] if e["file"] == policy_file)
    entry["sha256"] = hashlib.sha256(body.encode()).hexdigest()
    data = _rewrite(data, policy_file, lambda _b: body.encode())
    return _rewrite(data, "manifest.json", lambda _b: json.dumps(manifest).encode())


@pytest.mark.django_db(databases=["default", TARGET])
def test_a_format_1_1_package_without_waiting_times_imports(shop):
    changed = shop.client.patch(
        "/api/v1/approvals/policies/sales.refund", {"pending_minutes": 30}, format="json"
    )
    assert changed.status_code == 200, changed.json()
    old = _as_version_1_1(download(shop.client))
    assert package.validate_package(io.BytesIO(old))["ok"]
    _prepare_empty_installation()
    result = package.import_package(io.BytesIO(old), using=TARGET)
    assert result["ok"], result["problems"]
    from apps.approvals.models import ApprovalPolicy
    from apps.platform_core.context import tenant_context

    with tenant_context(shop.tenant_id):
        policy = ApprovalPolicy.objects.using(TARGET).get(action="sales.refund")
    assert policy.pending_minutes is None  # the default applies


# ---------------------------------------------------------------- format 1.3 (step 5.7)


@pytest.mark.django_db(databases=["default", TARGET])
def test_phase_5_records_round_trip(shop):
    """Exit criterion 8: a copied role given to someone, a changed approval rule with its
    waiting times, and who must use two-step sign-in all come back after an import."""
    from apps.access_control.models import Role, ScopeAssignment
    from apps.approvals.models import ApprovalPolicy
    from apps.organisations.models import Organisation
    from apps.platform_core.context import tenant_context

    c = shop.client
    cashier = next(r for r in c.get("/api/v1/roles").json() if r["name"] == "Cashier")
    made = c.post(
        f"/api/v1/roles/{cashier['id']}/copy",
        {"name": "Senior cashier", "description": "Cashier who can edit products"},
        format="json",
    )
    assert made.status_code == 201, made.json()
    role = made.json()
    edited = c.patch(
        f"/api/v1/roles/{role['id']}",
        {"permissions": [*role["permissions"], "catalogue.product.edit"]},
        format="json",
    )
    assert edited.status_code == 200, edited.json()
    shop.add_staff_with_role(role["id"], "branch", [shop.branch_id], name="Kojo Senior")
    rule = c.patch(
        "/api/v1/approvals/policies/sales.refund",
        {"threshold_amount": "40.00", "pending_minutes": 20, "approved_minutes": 90},
        format="json",
    )
    assert rule.status_code == 200, rule.json()
    with tenant_context(shop.tenant_id):
        Organisation.objects.filter(pk=shop.organisation_id).update(
            two_step_for=["access_control.role.edit"]
        )

    data = download(c)
    assert _manifest(data)["format_version"] == FORMAT_VERSION == "1.7"
    _prepare_empty_installation()
    result = package.import_package(io.BytesIO(data), using=TARGET)
    assert result["ok"], result["problems"]
    assert verify_chain(shop.tenant_id, using=TARGET) == (True, None)

    def snapshot(using):
        with tenant_context(shop.tenant_id):
            copied = Role.objects.using(using).get(pk=role["id"])
            policy = ApprovalPolicy.objects.using(using).get(action="sales.refund")
            return {
                "role": (
                    copied.name,
                    copied.description,
                    copied.template_code,
                    sorted(copied.template_permissions_offered),
                    sorted(copied.permissions.using(using).values_list("code", flat=True)),
                ),
                "given": ScopeAssignment.objects.using(using).filter(role_id=role["id"]).count(),
                "rule": (
                    str(policy.threshold_amount),
                    policy.pending_minutes,
                    policy.approved_minutes,
                ),
                "two_step_for": Organisation.objects.using(using)
                .get(pk=shop.organisation_id)
                .two_step_for,
            }

    before = snapshot("default")
    assert "catalogue.product.edit" in before["role"][4] and before["given"] == 1
    assert before["two_step_for"] == ["access_control.role.edit"]
    assert snapshot(TARGET) == before


@pytest.mark.django_db(databases=["default", TARGET])
def test_a_format_1_2_package_without_the_two_step_setting_imports(shop):
    import hashlib

    from apps.organisations.models import Organisation

    data = download(shop.client)
    org_file = next(e.file for e in ENTITIES if e.name == "organisations.organisation")
    manifest = _manifest(data)
    manifest["format_version"] = "1.2"
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        rows = [json.loads(line) for line in zf.read(org_file).decode().splitlines() if line]
    for row in rows:
        row.pop("two_step_for")
    body = "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in rows)
    entry = next(e for e in manifest["entities"] if e["file"] == org_file)
    entry["sha256"] = hashlib.sha256(body.encode()).hexdigest()
    old = _rewrite(data, org_file, lambda _b: body.encode())
    old = _rewrite(old, "manifest.json", lambda _b: json.dumps(manifest).encode())
    assert package.validate_package(io.BytesIO(old))["ok"]
    _prepare_empty_installation()
    result = package.import_package(io.BytesIO(old), using=TARGET)
    assert result["ok"], result["problems"]
    from apps.platform_core.context import tenant_context

    with tenant_context(shop.tenant_id):
        org = Organisation.objects.using(TARGET).get(pk=shop.organisation_id)
    assert org.two_step_for == []


@pytest.mark.django_db(databases=["default", TARGET])
@pytest.mark.parametrize("version", ["1.7", "1.6"])
def test_the_business_type_and_module_choices_move_with_the_business(shop, version):
    """Format 1.7 (step M.0). A 1.6 package has neither, and imports with no choices."""
    import hashlib

    from apps.organisations.models import Organisation
    from apps.platform_core.context import tenant_context

    with tenant_context(shop.tenant_id):
        Organisation.objects.filter(pk=shop.organisation_id).update(
            business_type="wholesale", modules={"expenses": False}
        )
    data = download(shop.client)
    if version == "1.6":
        org_file = next(e.file for e in ENTITIES if e.name == "organisations.organisation")
        manifest = _manifest(data)
        manifest["format_version"] = version
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            rows = [json.loads(line) for line in zf.read(org_file).decode().splitlines() if line]
        for row in rows:
            del row["business_type"], row["modules"]
        body = "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in rows)
        entry = next(e for e in manifest["entities"] if e["file"] == org_file)
        entry["sha256"] = hashlib.sha256(body.encode()).hexdigest()
        data = _rewrite(data, org_file, lambda _b: body.encode())
        data = _rewrite(data, "manifest.json", lambda _b: json.dumps(manifest).encode())
    assert package.validate_package(io.BytesIO(data))["ok"]
    _prepare_empty_installation()
    result = package.import_package(io.BytesIO(data), using=TARGET)
    assert result["ok"], result["problems"]
    with tenant_context(shop.tenant_id):
        org = Organisation.objects.using(TARGET).get(pk=shop.organisation_id)
    expected = ("wholesale", {"expenses": False}) if version == "1.7" else ("", {})
    assert (org.business_type, org.modules) == expected


# ------------------------------------------------ format 1.4: payments, fees, pricing

PHASE_6 = (
    "payments.account",
    "payments.attempt",
    "payments.event",
    "payments.settlement",
    "payments.settlement_item",
    "payments.refund",
    "pricing.fee_schedule",
    "pricing.run",
    "pricing.run_line",
)
NEW_TOTALS_IN_1_4 = (
    "provider_payments",
    "provider_refunds",
    "tenders_by_verification",
    "settlements",
    "fee_schedules",
    "pricing_runs_by_status",
)


@pytest.fixture
def paid_shop(make_business, django_capture_on_commit_callbacks):
    """A shop with a provider account, a verified tender, a webhook, a settlement, a refund
    of a payment used on no sale, a fee schedule and a pricing run (all example values)."""
    import uuid
    from datetime import timedelta

    from django.utils import timezone

    from .sync_helpers import past
    from .test_payments import PAYS, connect, status_of, webhook

    biz = make_business()
    made = connect(biz)
    assert made.status_code == 201, made.json()
    biz.extra["account"] = made.json()
    cashier = biz.add_staff("cashier", "branch", [biz.branch_id], name="Yaw Cashier")
    manager = biz.add_staff("branch_manager", "branch", [biz.branch_id], name="Kofi Manager")
    milo = product(biz.client, "Milo", "46.00", stock=10, branch=biz.branch_id, cost_price="40.00")

    def pay():
        resp = cashier.post(
            "/api/v1/payment-attempts",
            {
                "id": str(uuid.uuid4()),
                "register": str(biz.register_id),
                "amount": "46.00",
                "channel": "momo",
                "network": "mtn",
                "phone": PAYS,
            },
            format="json",
        )
        assert resp.status_code == 201, resp.json()
        attempt = status_of(cashier, resp.json())
        assert attempt["status"] == "succeeded"
        return attempt

    used = pay()
    assert webhook(biz, used).status_code == 200  # stored with its raw body and signature
    till = Till(cashier, biz.register_id)
    event = till.sale(
        [(milo, 1)], tenders=[("momo", "46.00", used["reference"])], created_at=past(1)
    )
    event["payload"]["sale"]["tenders"][0]["payment_attempt_id"] = used["id"]
    event["schema"] = 8
    assert till.push_one(event)["status"] in ("accepted", "accepted_with_conflict")

    spare = pay()
    with django_capture_on_commit_callbacks(execute=True):
        refund = manager.post(
            f"/api/v1/payment-attempts/{spare['id']}/refund",
            {"amount": "46.00", "reason": "Paid twice; the sale was paid in cash"},
            format="json",
        )
    assert refund.status_code == 201, refund.json()
    looked = manager.get(f"/api/v1/payment-refunds/{refund.json()['id']}")
    assert looked.json()["status"] == "processed", looked.json()

    today = timezone.localdate()
    fetched = biz.client.post(
        "/api/v1/payment-settlements/fetch",
        {"date_from": str(today - timedelta(days=3)), "date_to": str(today + timedelta(days=1))},
        format="json",
    )
    assert fetched.status_code == 200 and fetched.json()["new"] == 1, fetched.json()

    card = biz.client.post(
        "/api/v1/fee-schedules",
        {
            "method": "card",
            "rate_percent": "2",
            "effective_from": "2026-01-01",
            "source": "Example only: made-up rate for a test",
            "checked_on": "2026-11-01",
        },
        format="json",
    )
    assert card.status_code == 201, card.json()
    run = biz.client.post(
        "/api/v1/price-runs",
        {
            "strategy": "keep_profit",
            "all_products": True,
            "mix": [
                {"schedule": card.json()["id"], "share_percent": "50", "label": "Card"},
                {"schedule": None, "share_percent": "50", "label": "Cash"},
            ],
            "mix_source": "Example mix",
        },
        format="json",
    )
    assert run.status_code == 201, run.json()
    biz.extra.update(used=used, spare=spare, run=run.json())
    return biz


@pytest.mark.django_db(databases=["default", TARGET])
def test_phase_6_records_round_trip_without_secrets(paid_shop):
    """Doc 21 §5.8 and exit criteria 3 and 8: payments, events, refunds, settlements, fee
    schedules and pricing runs come back; keys, raw webhook bodies and signatures stay behind;
    confirmed and recorded payments stay told apart."""
    from apps.payments import crypto
    from apps.payments.models import PaymentAttempt, ProviderAccount, ProviderEvent
    from apps.platform_core.context import tenant_context
    from apps.sales.models import SaleTender

    from .test_payments import SECRET, WEBHOOK_SECRET

    shop = paid_shop
    data = download(shop.client)
    manifest = _manifest(data)
    assert manifest["format_version"] == FORMAT_VERSION
    counts = {e["entity"]: e["count"] for e in manifest["entities"]}
    for name in PHASE_6:
        assert counts[name] >= 1, name
    assert "payments.account.credentials" in manifest["not_included"]
    assert "payments.event.raw_body" in manifest["not_included"]
    totals = manifest["totals"]
    assert totals["provider_payments"]["by_status"] == {"succeeded": 2}
    assert totals["provider_payments"]["confirmed_total"] == "92.0000"
    assert totals["provider_payments"]["used_on_sales"] == 1
    assert totals["provider_refunds"]["processed_total"] == "46.0000"
    assert totals["tenders_by_verification"]["verified"] == 1
    assert totals["settlements"]["count"] == 1
    assert totals["fee_schedules"] == 1
    assert totals["pricing_runs_by_status"] == {"ready": 1}

    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        everything = b"".join(zf.read(n) for n in zf.namelist())
    with tenant_context(shop.tenant_id):
        stored = ProviderAccount.objects.get().credentials
        event = ProviderEvent.objects.exclude(raw_body="").first()
    for secret in (SECRET, WEBHOOK_SECRET, stored, event.raw_body, event.signature_header):
        assert secret.encode() not in everything
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        records = b"".join(zf.read(n) for n in zf.namelist() if n.endswith(".jsonl"))
    assert b'"credentials"' not in records and b'"raw_body"' not in records

    _prepare_empty_installation()
    result = package.import_package(io.BytesIO(data), using=TARGET)
    assert result["ok"], result["problems"]
    assert package.database_totals(shop.tenant_id, using=TARGET) == package.database_totals(
        shop.tenant_id
    )
    assert verify_chain(shop.tenant_id, using=TARGET) == (True, None)
    with tenant_context(shop.tenant_id):
        moved = ProviderAccount.objects.using(TARGET).get()
        assert moved.status == "disabled" and moved.last_check_ok is None
        assert "enter the keys again" in moved.last_check_message
        assert crypto.decrypt(moved.credentials) is None  # no keys came with it
        tender = SaleTender.objects.using(TARGET).get(payment_attempt_id=shop.extra["used"]["id"])
        assert tender.verification == "verified"
        assert PaymentAttempt.objects.using(TARGET).count() == 2


@pytest.mark.django_db
def test_an_account_moved_without_keys_takes_them_again_and_turns_on(paid_shop):
    """After a move the owner re-enters the keys; until then nothing breaks."""
    from apps.payments.models import ProviderAccount
    from apps.platform_core.context import tenant_context
    from conftest import PASSWORD

    from .test_payments import SECRET, WEBHOOK_SECRET

    shop = paid_shop
    account = shop.extra["account"]
    with tenant_context(shop.tenant_id):
        ProviderAccount.objects.filter(pk=account["id"]).update(
            credentials="", status="disabled", last_check_ok=None
        )
    listed = shop.client.get("/api/v1/payment-accounts")
    assert listed.status_code == 200
    check = shop.client.post(f"/api/v1/payment-accounts/{account['id']}/check")
    assert check.status_code == 400, check.json()
    assert check.json()["code"] == "provider_keys_unreadable"
    assert shop.client.get(f"/api/v1/payment-attempts/{shop.extra['used']['id']}").status_code == (
        200
    )
    changed = shop.client.patch(
        f"/api/v1/payment-accounts/{account['id']}",
        {
            "credentials": {"secret_key": SECRET, "webhook_secret": WEBHOOK_SECRET},
            "password": PASSWORD,
            "status": "active",
        },
        format="json",
    )
    assert changed.status_code == 200, changed.json()
    assert changed.json()["status"] == "active"
    checked = shop.client.post(f"/api/v1/payment-accounts/{account['id']}/check")
    assert checked.status_code == 200, checked.json()
    assert checked.json()["last_check_ok"] is True


@pytest.mark.django_db(databases=["default", TARGET])
def test_a_format_1_3_package_without_payments_imports(shop):
    """A package from before step 6.8 has no payments files; it still imports."""
    data = download(shop.client)
    manifest = _manifest(data)
    manifest["format_version"] = "1.3"
    gone = {e.file for e in ENTITIES if e.since == "1.4"}
    manifest["entities"] = [e for e in manifest["entities"] if e["file"] not in gone]
    for key in NEW_TOTALS_IN_1_4:
        manifest["totals"].pop(key)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for item in src.namelist():
            if item in gone:
                continue
            body = json.dumps(manifest).encode() if item == "manifest.json" else src.read(item)
            dst.writestr(item, body)
    old = out.getvalue()
    assert package.validate_package(io.BytesIO(old))["ok"]
    _prepare_empty_installation()
    result = package.import_package(io.BytesIO(old), using=TARGET)
    assert result["ok"], result["problems"]
    assert verify_chain(shop.tenant_id, using=TARGET) == (True, None)


# ------------------------------------------------ format 1.5: labels and the cash drawer

PHASE_7 = [
    "labels.template",
    "labels.template_version",
    "labels.print_job",
    "labels.print_line",
    "labels.marked_done",
    "cash_management.drawer_opening",
]
NEW_TOTALS_IN_1_5 = ("label_print_jobs", "drawer_openings_by_reason")


@pytest.fixture
def labelled_shop(shop):
    """The shop with Phase 7 records: a 58 mm till, a changed label template, a print job,
    labels marked done after a price change, and drawer openings with and without a sale."""
    from apps.labels.models import LabelTemplate
    from apps.platform_core.context import tenant_context

    client = shop.client
    assert (
        client.patch(
            f"/api/v1/registers/{shop.register_id}", {"receipt_paper": "58mm"}, format="json"
        ).status_code
        == 200
    )
    templates = client.get("/api/v1/label-templates").json()["results"]
    starter = next(t for t in templates if t["name"].startswith("Shelf label 50"))
    copied = client.post(
        "/api/v1/label-templates",
        {"name": "Our shelf label", "copy_from": starter["id"]},
        format="json",
    )
    assert copied.status_code == 201, copied.json()
    milo = client.get("/api/v1/products?search=Milo").json()["results"][0]
    job = client.post(
        "/api/v1/label-print-jobs",
        {
            "template": copied.json()["id"],
            "branch": shop.branch_id,
            "lines": [{"variant": milo["variant_id"], "copies": 3}],
        },
        format="json",
    )
    assert job.status_code == 201, job.json()
    assert client.post(
        f"/api/v1/products/{milo['id']}/price", {"amount": "36.00"}, format="json"
    ).status_code in (200, 201)
    done = client.post(
        "/api/v1/label-status/mark-done",
        {"branch": shop.branch_id, "variants": [milo["variant_id"]], "reason": "By hand"},
        format="json",
    )
    assert done.status_code == 200, done.json()
    till = Till(client, shop.register_id)
    till.seq = 100  # the shop's till already sent events from this device
    opened = till.open_shift("50.00")
    shift_id = opened["payload"]["shift"]["id"]
    sale = till.sale([(milo, 1)], tenders=[("cash", "40.00")], shift_id=shift_id)
    results = till.push(opened, sale)["results"]
    assert all(r["status"] == "accepted" for r in results), results
    sale_id = sale["payload"]["sale"]["id"]
    results = till.push(
        till.drawer_opened("cash_sale", shift_id=shift_id, sale_id=sale_id),
        till.drawer_opened("no_sale", shift_id=shift_id, note="Change for a customer"),
    )["results"]
    assert all(r["status"] == "accepted" for r in results), results
    with tenant_context(shop.tenant_id):
        assert LabelTemplate.objects.count() >= 6  # the starters and the copy
    return shop


@pytest.mark.django_db(databases=["default", TARGET])
def test_phase_7_records_round_trip(labelled_shop):
    """Doc 22 §5.8 and exit criterion 9: label templates with their versions, print jobs,
    labels marked done, drawer openings and the till's paper come back unchanged."""
    from apps.cash_management.models import DrawerOpening
    from apps.labels.models import LabelPrintJob, LabelTemplate
    from apps.organisations.models import Register
    from apps.platform_core.context import tenant_context

    shop = labelled_shop
    data = download(shop.client)
    manifest = _manifest(data)
    assert manifest["format_version"] == "1.7"
    counts = {e["entity"]: e["count"] for e in manifest["entities"]}
    for name in PHASE_7:
        assert counts[name] >= 1, name
    totals = manifest["totals"]
    assert totals["label_print_jobs"] == {"count": 1, "labels": 3}
    assert totals["drawer_openings_by_reason"] == {"cash_sale": 1, "no_sale": 1}
    assert package.validate_package(io.BytesIO(data))["ok"]

    _prepare_empty_installation()
    result = package.import_package(io.BytesIO(data), using=TARGET)
    assert result["ok"], result["problems"]
    assert package.database_totals(shop.tenant_id, using=TARGET) == package.database_totals(
        shop.tenant_id
    )
    assert verify_chain(shop.tenant_id, using=TARGET) == (True, None)

    def snapshot(using):
        with tenant_context(shop.tenant_id):
            templates = {
                t.name: (t.kind, t.starter_code, t.current_version.number, t.current_version.layout)
                for t in LabelTemplate.objects.using(using).select_related("current_version")
            }
            job = LabelPrintJob.objects.using(using).get()
            lines = list(
                job.lines.using(using).values("product_name", "price", "barcode", "copies")
            )
            openings = sorted(
                DrawerOpening.objects.using(using).values_list(
                    "reason", "sale_id", "shift_id", "note", "occurred_at"
                )
            )
            paper = Register.objects.using(using).get(pk=shop.register_id).receipt_paper
            return templates, (job.number, job.template_version.number, lines), openings, paper

    assert snapshot(TARGET) == snapshot("default")
    assert snapshot(TARGET)[3] == "58mm"


@pytest.mark.django_db(databases=["default", TARGET])
def test_a_format_1_4_package_without_labels_or_drawer_openings_imports(labelled_shop):
    """A package from before step 7.7 has no Phase 7 files and no paper setting: it imports,
    and the till's paper is the default, 80 mm."""
    from apps.organisations.models import Register
    from apps.platform_core.context import tenant_context

    shop = labelled_shop
    data = download(shop.client)
    manifest = _manifest(data)
    manifest["format_version"] = "1.4"
    gone = {e.file for e in ENTITIES if e.since == "1.5"}
    manifest["entities"] = [e for e in manifest["entities"] if e["file"] not in gone]
    for key in NEW_TOTALS_IN_1_5:
        manifest["totals"].pop(key)
    import hashlib

    register_file = next(e.file for e in ENTITIES if e.name == "organisations.register")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        rows = [json.loads(line) for line in zf.read(register_file).decode().splitlines() if line]
    for row in rows:
        row.pop("receipt_paper")
    registers = "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in rows)
    entry = next(e for e in manifest["entities"] if e["file"] == register_file)
    entry["sha256"] = hashlib.sha256(registers.encode()).hexdigest()
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for item in src.namelist():
            if item in gone:
                continue
            if item == "manifest.json":
                body = json.dumps(manifest).encode()
            elif item == register_file:
                body = registers.encode()
            else:
                body = src.read(item)
            dst.writestr(item, body)
    old = out.getvalue()
    assert package.validate_package(io.BytesIO(old))["ok"]
    _prepare_empty_installation()
    result = package.import_package(io.BytesIO(old), using=TARGET)
    assert result["ok"], result["problems"]
    with tenant_context(shop.tenant_id):
        assert Register.objects.using(TARGET).get(pk=shop.register_id).receipt_paper == "80mm"


@pytest.mark.django_db
def test_pins_two_step_secrets_and_recovery_codes_never_leave(shop):
    """Doc 25 §7, criterion 8: searched for by value, not only left out by rule."""
    from apps.accounts.models import Membership, RecoveryCode, TwoStep, User
    from apps.approvals.models import ManagerPin
    from apps.platform_core.context import tenant_context

    values = [
        "pbkdf2_sha256$manager-pin-marker",
        "pbkdf2_sha256$cashier-pin-marker",
        "two-step-secret-marker",
        "recovery-code-marker",
    ]
    with tenant_context(shop.tenant_id):
        member = Membership.objects.order_by("created_at").first()
        ManagerPin.objects.create(membership=member, pin_hash=values[0])
        member.pin_hash = values[1]
        member.save(update_fields=["pin_hash"])
    user = User.objects.get(pk=member.user_id)
    TwoStep.objects.create(user=user, secret=values[2])
    RecoveryCode.objects.create(user=user, code_hash=values[3])

    data = download(shop.client)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        everything = b"".join(zf.read(n) for n in zf.namelist())
    assert str(member.pk).encode() in everything  # the person themself does travel
    for value in (*values, user.password):
        assert value.encode() not in everything, value


@pytest.mark.django_db(databases=["default", TARGET])
def test_the_logo_and_promotions_move_with_the_business(shop):
    """Format 1.7 (step 29.3, doc 29): the logo is in the business record; slides are records."""
    import base64

    from apps.organisations.models import DisplaySlide, Organisation
    from apps.platform_core.context import tenant_context

    logo = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * 20).decode()
    assert (
        shop.client.patch("/api/v1/organisation/display", {"logo": logo}, format="json").status_code
        == 200
    )
    made = shop.client.post(
        "/api/v1/display-slides",
        {"kind": "text", "headline": "Fresh bread", "ends_on": "2026-12-31"},
        format="json",
    )
    assert made.status_code == 201, made.json()
    data = download(shop.client)
    assert package.validate_package(io.BytesIO(data))["ok"]
    _prepare_empty_installation()
    result = package.import_package(io.BytesIO(data), using=TARGET)
    assert result["ok"], result["problems"]
    with tenant_context(shop.tenant_id):
        assert Organisation.objects.using(TARGET).get(pk=shop.organisation_id).display_logo == logo
        slide = DisplaySlide.objects.using(TARGET).get()
    assert (slide.headline, str(slide.ends_on), slide.position) == ("Fresh bread", "2026-12-31", 0)
