"""The reconciliation report of a move (step 9.6, doc 25 §5.5, D9-4)."""

import io
import json

import pytest
from django.core.management import CommandError, call_command
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.migration import arrival, delta, freeze, package, removal, report
from apps.migration.entities import ENTITIES
from apps.migration.models import MoveReport
from apps.organisations.models import Tenant
from apps.platform_core.context import platform_scope, tenant_context

from .sync_helpers import Till, product
from .test_data_export import shop  # noqa: F401  a populated business

EXPLAINED = {
    "reason": "Labels are printed again from the new server.",
    "staff": "Kwame",
    "owner": "Ama Mensah",
    "owner_approved_on": "2026-12-13",
}


def full_package(path, tenant_id):
    with open(path, "w+b") as out:
        package.export_package(tenant_id, out)
    return str(path)


def clear(tenant_id):
    """Take the business off this database, which then stands in for the new server."""
    from uuid import UUID

    with platform_scope():
        removal._erase(UUID(tenant_id))


def imported(shop, tmp_path, *, then=None, **options):  # noqa: F811
    freeze.freeze(shop.tenant_id)
    path = full_package(tmp_path / "full.zip", shop.tenant_id)
    clear(shop.tenant_id)
    if then:
        then()  # something the destination does differently, after the export
    with open(path, "rb") as source:
        return path, package.import_package(source, **options)


def change_a_total(monkeypatch, key, value):
    real = package.database_totals
    monkeypatch.setattr(package, "database_totals", lambda *a, **k: {**real(*a, **k), key: value})


def rows_of(tenant_id):
    with tenant_context(tenant_id):
        return MoveReport.objects.filter(tenant_id=tenant_id).count()


@pytest.mark.django_db
def test_every_total_is_named_and_judged(shop):  # noqa: F811
    totals = package.database_totals(shop.tenant_id)
    assert set(totals) <= set(report.TOTAL_LABELS)
    assert report.NOT_MONEY_TOTALS <= set(totals)
    for prefix in report.NOT_MONEY_RECORDS:
        assert any(e.name.startswith(prefix) for e in ENTITIES), prefix
    for money in ("sales", "stock_on_hand", "by_branch_day", "a_total_added_later"):
        assert report.difference("total", money, 1, 2)["money"]
    for money in ("sales.sale", "inventory.stock_movement", "accounts.user", "new.thing"):
        assert report.difference("count", money, 1, 2)["money"]
    assert not report.difference("count", "labels.print_job", 1, 2)["money"]


@pytest.mark.django_db
def test_an_import_leaves_a_report_that_holds_no_records(shop, tmp_path):  # noqa: F811
    path, done = imported(shop, tmp_path)
    data = done["report"]
    assert data["passed"] and data["differences"] == []
    assert data["package"]["sha256"] == report.file_sha256(path)
    assert {f["entity"] for f in data["package"]["files"]} == {e.name for e in ENTITIES}
    assert data["totals"]["here"] == data["totals"]["package"]
    assert data["counts"]["sales.sale"] == {"package": 3, "here": 3}
    assert rows_of(shop.tenant_id) == 1
    everything = json.dumps(data)
    for secret_or_record in ("Ama", "Milo", "password_hash"):
        assert secret_or_record not in json.dumps({**data, "business": "", "next_steps": []}), (
            secret_or_record,
            len(everything),
        )
    said = report.summary(data)
    assert said["passed"] and all(line["match"] for line in said["lines"])
    assert {"label": "Sales: amount", "source": "181.50", "destination": "181.50",
            "match": True} in said["lines"]  # fmt: skip
    assert said["branches"][0]["lines"]
    page = report.render_html(data)
    assert "Everything matches." in page and "181.50" in page


@pytest.mark.django_db
def test_money_that_differs_stops_the_move_whatever_is_said(shop, tmp_path, monkeypatch):  # noqa: F811
    with pytest.raises(package.PackageError) as caught:
        imported(
            shop,
            tmp_path,
            then=lambda: change_a_total(monkeypatch, "sale_lines_total", "1.0000"),
            explanations={"total:sale_lines_total": EXPLAINED},
        )
    assert any("stops the move" in p for p in caught.value.problems)
    assert caught.value.report["passed"] is False
    assert rows_of(shop.tenant_id) == 0
    assert "DID NOT PASS" in report.render_html(caught.value.report)


@pytest.mark.django_db
def test_another_difference_needs_an_explanation_and_two_approvals(shop, tmp_path, monkeypatch):  # noqa: F811
    with pytest.raises(package.PackageError) as caught:
        imported(shop, tmp_path, then=lambda: change_a_total(monkeypatch, "fee_schedules", 7))
    assert any("needs an explanation" in p for p in caught.value.problems)
    with open(tmp_path / "full.zip", "rb") as source:
        with pytest.raises(package.PackageError, match="Reconciliation"):
            package.import_package(
                source,
                explanations={"total:fee_schedules": EXPLAINED, "total:approvals": EXPLAINED},
            )
        done = package.import_package(source, explanations={"total:fee_schedules": EXPLAINED})
    (difference,) = done["report"]["differences"]
    assert difference["explanation"] == EXPLAINED
    page = report.render_html(done["report"])
    assert "Money and stock match" in page and "Ama Mensah" in page


def test_an_explanation_file_says_who_approved_it(tmp_path):
    path = tmp_path / "why.json"
    for missing in EXPLAINED:
        entry = {k: v for k, v in EXPLAINED.items() if k != missing}
        path.write_text(json.dumps({"plan:limits.staff": entry}), encoding="utf-8")
        with pytest.raises(ValueError, match=missing):
            report.read_explanations(path)
    path.write_text(
        json.dumps({"plan:limits.staff": {**EXPLAINED, "owner_approved_on": "yes"}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="explanations file"):
        report.read_explanations(path)


@pytest.mark.django_db
def test_a_plan_that_lacks_something_must_be_explained(shop, tmp_path):  # noqa: F811
    imported(shop, tmp_path)
    tried = arrival.finish_move(shop.tenant_id, plan="free_mobile", dry_run=True)
    assert tried["needs_explaining"] == []  # 2 people fit the free plan
    from apps.subscriptions.models import Entitlement

    Entitlement.objects.filter(plan__code="free_mobile", key="limits.staff").update(value=1)
    tried = arrival.finish_move(shop.tenant_id, plan="free_mobile", dry_run=True)
    assert any("plan:limits.staff" in p for p in tried["needs_explaining"])
    with pytest.raises(package.PackageError, match="lacks something"):
        arrival.finish_move(shop.tenant_id, plan="free_mobile")
    with tenant_context(shop.tenant_id):
        assert not AuditEvent.objects.filter(action="business.arrived").exists()

    done = arrival.finish_move(
        shop.tenant_id, plan="free_mobile", explanations={"plan:limits.staff": EXPLAINED}
    )
    handover = done["report"]["handover"]
    assert handover["plan"] == "free_mobile" and handover["sales_after"]["count"] == 3
    assert handover["plan_notes"][0]["explanation"] == EXPLAINED
    with tenant_context(shop.tenant_id):
        arrived = AuditEvent.objects.get(action="business.arrived")
        assert report.latest() == done["report"]
    assert arrived.after["report"] == done["report"]["package"]["migration_id"]
    assert arrived.after["explained"] == ["plan:limits.staff"]
    assert "Opened on the new server" in report.render_html(done["report"])


@pytest.mark.django_db
def test_each_delta_has_its_own_report_and_the_commands_write_it(shop, tmp_path):  # noqa: F811
    first = full_package(tmp_path / "full.zip", shop.tenant_id)
    gum = product(shop.client, "Gum", "1.00", stock=10, branch=shop.branch_id)
    till = Till(shop.client, shop.register_id)
    till.seq = 100
    assert till.push(till.sale([(gum, 1)]))["results"][0]["status"] == "accepted"
    freeze.freeze(shop.tenant_id)
    with open(first, "rb") as earlier:
        since = package.delta_since(package.read_manifest(earlier))
    with open(tmp_path / "delta.zip", "w+b") as out:
        package.export_package(shop.tenant_id, out, since=since)
    clear(shop.tenant_id)

    wrong = tmp_path / "report.html"
    with pytest.raises(CommandError, match=".json"):
        call_command("import_package", first, report=str(wrong))
    call_command("import_package", first, report=str(tmp_path / "one.json"), stdout=io.StringIO())
    call_command(
        "apply_delta", str(tmp_path / "delta.zip"),
        report=str(tmp_path / "two.json"), stdout=io.StringIO(),
    )  # fmt: skip
    one, two = (json.loads((tmp_path / f"{n}.json").read_text("utf-8")) for n in ("one", "two"))
    assert (one["package"]["kind"], two["package"]["kind"]) == ("full", "delta")
    assert two["counts"]["sales.sale"] == {"package": 4, "here": 4}
    assert (tmp_path / "two.html").read_text("utf-8").startswith("<!doctype html>")
    assert rows_of(shop.tenant_id) == 2
    # Applied again: nothing changes, and its report can still be had.
    again = delta.apply_delta(str(tmp_path / "delta.zip"))
    assert again["already_applied"] and again["report"] == two
    call_command("move_report", shop.tenant_id, str(tmp_path / "again.json"), stdout=io.StringIO())
    assert json.loads((tmp_path / "again.json").read_text("utf-8")) == two


@pytest.mark.django_db
def test_the_old_server_keeps_a_report_only_if_it_matches_its_own_books(shop, tmp_path):  # noqa: F811
    path, done = imported(shop, tmp_path)
    data = done["report"]
    with platform_scope():
        MoveReport.objects.filter(tenant_id=shop.tenant_id).delete()
    other = {**data, "tenant_id": "00000000-0000-0000-0000-000000000000"}
    with pytest.raises(package.PackageError, match="not a move report"):
        freeze.keep_report(shop.tenant_id, other)
    with pytest.raises(package.PackageError, match="did not pass"):
        freeze.keep_report(shop.tenant_id, {**data, "passed": False})
    wrong = json.loads(json.dumps(data))
    wrong["totals"]["package"]["sales"]["total"] = "9.0000"
    with pytest.raises(package.PackageError, match="does not match"):
        freeze.keep_report(shop.tenant_id, wrong)

    (tmp_path / "report.json").write_text(json.dumps(data), encoding="utf-8")
    call_command("keep_report", shop.tenant_id, str(tmp_path / "report.json"), stdout=io.StringIO())
    with tenant_context(shop.tenant_id):
        assert MoveReport.objects.get(tenant_id=shop.tenant_id).side == "source"


@pytest.mark.django_db
def test_only_the_businesss_own_data_managers_see_its_report(shop, tmp_path, make_business):  # noqa: F811
    other = make_business("Another Shop")
    empty = shop.client.get("/api/v1/move-report")
    assert empty.status_code == 200 and empty.json() == {"report": None}
    assert shop.client.get("/api/v1/move-report/file").status_code == 404

    freeze.freeze(shop.tenant_id)
    path = full_package(tmp_path / "full.zip", shop.tenant_id)
    with tenant_context(shop.tenant_id):
        with open(path, "rb") as source:
            manifest = package.read_manifest(source)
        data = package.judged_report(manifest, path, package.reconcile(manifest), None)
        report.save(data, side="source")

    mine = shop.client.get("/api/v1/move-report")  # readable while frozen
    assert mine.status_code == 200 and mine.json()["report"]["passed"] is True
    file = shop.client.get("/api/v1/move-report/file")
    assert file.status_code == 200 and file.json() == data
    assert "attachment" in file["Content-Disposition"]

    assert other.client.get("/api/v1/move-report").json() == {"report": None}
    assert other.client.get("/api/v1/move-report/file").status_code == 404
    cashier = other.add_staff("cashier", "branch", [other.branch_id])
    for url in ("/api/v1/move-report", "/api/v1/move-report/file"):
        assert cashier.get(url).status_code == 403
        assert APIClient().get(url).status_code == 401


@pytest.mark.django_db
def test_a_loss_on_the_new_server_never_reads_as_a_match(shop, tmp_path, monkeypatch):  # noqa: F811
    lost = lambda: change_a_total(monkeypatch, "tenders_by_method", {})  # noqa: E731
    with pytest.raises(package.PackageError) as caught:
        imported(shop, tmp_path, then=lost)
    data = caught.value.report
    lines = {line["label"]: line for line in report.summary(data)["lines"]}
    cash = lines["Payments taken: cash"]
    assert (cash["destination"], cash["match"]) == ("-", False)
    assert "<td>NO</td>" in report.render_html(data)


@pytest.mark.django_db
def test_a_report_that_cannot_be_written_never_hides_the_outcome(shop, tmp_path, monkeypatch):  # noqa: F811
    from apps.migration.management import report_options

    freeze.freeze(shop.tenant_id)
    path = full_package(tmp_path / "full.zip", shop.tenant_id)
    clear(shop.tenant_id)

    # A folder that can't be written to is refused before anything is done.
    monkeypatch.setattr(report_options.os, "access", lambda *args: False)
    with pytest.raises(CommandError, match="can write"):
        call_command("import_package", path, report=str(tmp_path / "r.json"))
    assert not Tenant.objects.filter(pk=shop.tenant_id).exists()
    monkeypatch.undo()

    call_command("import_package", path, stdout=io.StringIO())

    def full_disk(*args):
        raise OSError("No space left")

    monkeypatch.setattr(report, "write", full_disk)
    out = io.StringIO()
    call_command("finish_move", shop.tenant_id, report=str(tmp_path / "f.json"), stdout=out)
    said = out.getvalue()
    assert "First password (shown only now): " in said
    assert "could not be written" in said and "move_report" in said
    assert said.index("First password") < said.index("could not be written")
