"""Step 9.2 (doc 25 §5.2, §5.7): a delta applied onto a business imported earlier, and the
business handed over.

The source is the test database, the destination a second one. The rehearsal imports the whole
business; the evening applies what changed; finishing the move gives the owner a first
password, which only lets them choose their own.
"""

import io
import json
import zipfile

import pytest
from django.core.management import CommandError, call_command
from rest_framework.test import APIClient

from apps.access_control.models import Permission, Role, RolePermission, ScopeAssignment
from apps.access_control.services import OWNER
from apps.accounts.models import User
from apps.audit.models import AuditChainHead, AuditEvent
from apps.audit.services import verify_chain
from apps.migration import arrival, delta, package
from apps.migration.entities import BY_NAME
from apps.migration.models import Arrival
from apps.organisations.models import Tenant
from apps.platform_core.context import tenant_context
from apps.subscriptions.models import TenantSubscription
from conftest import PASSWORD, authed_client, device_payload

from .sync_helpers import Till, product
from .test_data_export import TARGET, _prepare_empty_installation, _rewrite, shop  # noqa: F401

BOTH = pytest.mark.django_db(databases=["default", TARGET])


def _manifest(data):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return json.loads(zf.read("manifest.json"))


def _delta_after(tenant_id, base):
    out = io.BytesIO()
    package.export_package(tenant_id, out, since=package.delta_since(_manifest(base)))
    return out.getvalue()


def _rehearse(tenant_id):
    """Export the whole business and import it into the empty destination."""
    data = package.package_bytes(tenant_id)
    _prepare_empty_installation()
    result = package.import_package(io.BytesIO(data), using=TARGET)
    assert result["ok"], result["problems"]
    return data


def _apply(data, **kwargs):
    return delta.apply_delta(io.BytesIO(data), using=TARGET, **kwargs)


def _count(tenant_id, name, using=TARGET):
    with tenant_context(tenant_id):
        return package.rows_of_tenant(BY_NAME[name], tenant_id, using).count()


class _Trading:
    """The shop carries on after the rehearsal."""

    def __init__(self, shop_):
        self.shop = shop_
        self.till = Till(shop_.client, shop_.register_id)
        self.till.seq = 100
        self.made = 0

    def sell(self):
        self.made += 1
        item = product(
            self.shop.client,
            f"Late Soap {self.made}",
            "4.00",
            stock=10,
            branch=self.shop.branch_id,
        )
        results = self.till.push(self.till.sale([(item, 2)], tenders=[("cash", "8.00")]))["results"]
        assert results[0]["status"] == "accepted", results


def _refused(data, words):
    with pytest.raises(package.PackageError) as caught:
        _apply(data)
    assert words in " ".join(caught.value.problems), caught.value.problems


# ---------------------------------------------------------------- applying


@BOTH
def test_a_delta_brings_the_destination_up_to_the_source_and_reruns_change_nothing(shop):  # noqa: F811
    from apps.customers.models import Customer

    rehearsal = _rehearse(shop.tenant_id)
    trading = _Trading(shop)
    trading.sell()
    with tenant_context(shop.tenant_id):
        ama = Customer.objects.get(name="Ama")
        ama.name = "Ama Serwaa"
        ama.save()
    shop.add_staff("cashier", "register", [shop.register_id], name="Yaw")

    evening = _delta_after(shop.tenant_id, rehearsal)
    done = _apply(evening)
    assert done["ok"] and not done["already_applied"]
    assert done["added"]["sales.sale"] == 1 and done["added"]["accounts.user"] == 1
    assert done["updated"]["customers.customer"] == 1
    # The look-back carried the three earlier sales too; none was added again.
    assert _count(shop.tenant_id, "sales.sale") == 4
    assert package.database_totals(shop.tenant_id, TARGET) == package.database_totals(
        shop.tenant_id
    )
    assert verify_chain(shop.tenant_id, using=TARGET) == (True, None)
    with tenant_context(shop.tenant_id):
        assert Customer.all_tenants.using(TARGET).get(pk=ama.pk).name == "Ama Serwaa"
    assert not User.objects.using(TARGET).get(display_name="Yaw").has_usable_password()

    events = _count(shop.tenant_id, "audit.event")
    again = _apply(evening)
    assert again["ok"] and again["already_applied"]
    assert _count(shop.tenant_id, "audit.event") == events

    # A second evening: a delta after the first one.
    trading.sell()
    assert _apply(_delta_after(shop.tenant_id, evening))["added"]["sales.sale"] == 1
    assert _count(shop.tenant_id, "sales.sale") == 5


@BOTH
def test_a_second_delta_since_the_rehearsal_fits_on_top_of_the_first(shop):  # noqa: F811
    rehearsal = _rehearse(shop.tenant_id)
    trading = _Trading(shop)
    trading.sell()
    assert _apply(_delta_after(shop.tenant_id, rehearsal))["ok"]
    trading.sell()
    done = _apply(_delta_after(shop.tenant_id, rehearsal))
    assert done["added"]["sales.sale"] == 1
    assert _count(shop.tenant_id, "sales.sale") == 5


@BOTH
def test_what_was_deleted_at_the_source_is_removed(shop):  # noqa: F811
    rehearsal = _rehearse(shop.tenant_id)
    with tenant_context(shop.tenant_id):
        gone = RolePermission.objects.filter(role__tenant_id=shop.tenant_id).first()
        gone_id = gone.pk
        gone.delete()
    before = _count(shop.tenant_id, "access_control.role_permission")
    done = _apply(_delta_after(shop.tenant_id, rehearsal))
    assert done["removed"] == {"access_control.role_permission": 1}
    assert _count(shop.tenant_id, "access_control.role_permission") == before - 1
    assert not RolePermission.objects.using(TARGET).filter(pk=gone_id).exists()


@BOTH
def test_a_dry_run_keeps_nothing(shop):  # noqa: F811
    rehearsal = _rehearse(shop.tenant_id)
    _Trading(shop).sell()
    evening = _delta_after(shop.tenant_id, rehearsal)
    done = _apply(evening, dry_run=True)
    assert done["ok"] and done["dry_run"] and done["added"]["sales.sale"] == 1
    assert _count(shop.tenant_id, "sales.sale") == 3
    assert not _apply(evening)["already_applied"]


@pytest.mark.django_db(databases=["default", TARGET])
def test_a_dry_run_of_the_first_import_keeps_nothing(shop):  # noqa: F811
    data = package.package_bytes(shop.tenant_id)
    _prepare_empty_installation()
    assert package.import_package(io.BytesIO(data), using=TARGET, dry_run=True)["ok"]
    assert not Tenant.objects.using(TARGET).filter(pk=shop.tenant_id).exists()


# ---------------------------------------------------------------- refusals


@BOTH
def test_an_out_of_date_delta_is_refused(shop):  # noqa: F811
    rehearsal = _rehearse(shop.tenant_id)
    trading = _Trading(shop)
    trading.sell()
    earlier = _delta_after(shop.tenant_id, rehearsal)
    trading.sell()
    assert _apply(_delta_after(shop.tenant_id, rehearsal))["ok"]
    _refused(earlier, "out of date")
    assert _count(shop.tenant_id, "sales.sale") == 5


@BOTH
def test_a_delta_must_follow_a_package_applied_here(shop):  # noqa: F811
    rehearsal = package.package_bytes(shop.tenant_id)
    _refused(_delta_after(shop.tenant_id, rehearsal), "not imported here")
    _prepare_empty_installation()
    assert package.import_package(io.BytesIO(rehearsal), using=TARGET)["ok"]
    never_imported = package.package_bytes(shop.tenant_id)
    _refused(_delta_after(shop.tenant_id, never_imported), "not applied here")


@BOTH
def test_a_business_used_at_the_destination_takes_no_delta(shop):  # noqa: F811
    rehearsal = _rehearse(shop.tenant_id)
    with tenant_context(shop.tenant_id):
        head = AuditChainHead.objects.using(TARGET).get(tenant_id=shop.tenant_id)
        head.last_seq, head.last_hash = head.last_seq + 1, "f" * 64
        head.save(using=TARGET)
    _refused(_delta_after(shop.tenant_id, rehearsal), "used here")


@BOTH
def test_a_new_person_whose_email_is_taken_here_stops_the_delta(shop):  # noqa: F811
    rehearsal = _rehearse(shop.tenant_id)
    staff = shop.add_staff("cashier", "register", [shop.register_id], name="Yaw")
    User.objects.using(TARGET).create(email=staff.email, display_name="Someone else")
    _Trading(shop).sell()
    _refused(_delta_after(shop.tenant_id, rehearsal), "already have an account")
    assert _count(shop.tenant_id, "sales.sale") == 3


@BOTH
def test_a_ledger_record_is_never_rewritten(shop):  # noqa: F811
    rehearsal = _rehearse(shop.tenant_id)
    evening = _delta_after(shop.tenant_id, rehearsal)
    entity = BY_NAME["expenses.expense"]
    with zipfile.ZipFile(io.BytesIO(evening)) as zf:
        body = zf.read(entity.file)
    record = json.loads(body.splitlines()[0])
    record["note"] = "changed afterwards"
    changed = (json.dumps(record) + "\n").encode()

    def fix_checksum(text):
        manifest = json.loads(text)
        for entry in manifest["entities"]:
            if entry["entity"] == entity.name:
                entry["sha256"] = package.hashlib.sha256(changed).hexdigest()
        return json.dumps(manifest).encode()

    tampered = _rewrite(evening, entity.file, lambda _: changed)
    _refused(_rewrite(tampered, "manifest.json", fix_checksum), "never rewritten")


@BOTH
def test_a_delta_that_does_not_reconcile_changes_nothing(shop):  # noqa: F811
    rehearsal = _rehearse(shop.tenant_id)
    _Trading(shop).sell()

    def one_sale_more(text):
        manifest = json.loads(text)
        manifest["whole_counts"]["sales.sale"] += 1
        return json.dumps(manifest).encode()

    evening = _delta_after(shop.tenant_id, rehearsal)
    _refused(_rewrite(evening, "manifest.json", one_sale_more), "5 expected")
    assert _count(shop.tenant_id, "sales.sale") == 3


@BOTH
def test_a_whole_package_is_not_applied_as_a_delta(shop):  # noqa: F811
    rehearsal = _rehearse(shop.tenant_id)
    _refused(rehearsal, "not a delta")


# ---------------------------------------------------------------- finishing the move
# Finishing works on the installation's own database, so here the business that is already in
# the test database is recorded as having arrived.


def _arrived(tenant_id):
    """Recorded as arrived from a frozen business (step 9.3), as a finished move requires."""
    Tenant.objects.filter(pk=tenant_id).update(status=Tenant.Status.WRITE_FROZEN)
    manifest = _manifest(package.package_bytes(tenant_id))
    with tenant_context(tenant_id):
        arrival.record_package(manifest)
    return manifest


def _sign_in(email, password):
    response = APIClient().post(
        "/api/v1/auth/login",
        {"identifier": email, "password": password, "device": device_payload()},
        format="json",
    )
    assert response.status_code == 200, response.json()
    return response.json()


@pytest.mark.django_db
def test_the_owner_gets_a_first_password_that_only_lets_them_set_their_own(shop):  # noqa: F811
    _arrived(shop.tenant_id)
    Tenant.objects.filter(pk=shop.tenant_id).update(status=Tenant.Status.WRITE_FROZEN)
    done = arrival.finish_move(shop.tenant_id)
    assert done["status"] == "active" and done["owner"] == shop.email
    assert len(done["password"]) == 23 and done["password"].count("-") == 3
    with tenant_context(shop.tenant_id):
        event = AuditEvent.objects.get(action="business.arrived")
    assert done["password"] not in json.dumps([event.before, event.after])
    # The old password and sessions are gone.
    assert shop.client.get("/api/v1/auth/me").status_code == 401

    tokens = _sign_in(shop.email, done["password"])
    assert tokens["password_change_required"] is True
    client = authed_client(tokens["access_token"])
    refused = client.get("/api/v1/roles")
    assert refused.status_code == 403 and refused.json()["code"] == "password_change_required"
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200 and me.json()["permissions"] == []
    same = client.post(
        "/api/v1/auth/me/password",
        {"current_password": done["password"], "new_password": done["password"]},
        format="json",
    )
    assert same.json()["code"] == "same_password"
    changed = client.post(
        "/api/v1/auth/me/password",
        {"current_password": done["password"], "new_password": PASSWORD + " new"},
        format="json",
    )
    assert changed.status_code == 204, changed.json()
    assert client.get("/api/v1/roles").status_code == 200
    assert _sign_in(shop.email, PASSWORD + " new")["password_change_required"] is False
    # Once they have their own, finishing again changes nothing.
    with pytest.raises(package.PackageError):
        arrival.finish_move(shop.tenant_id)


@pytest.mark.django_db
def test_a_lost_first_password_is_replaced_and_the_move_stays_finished(shop):  # noqa: F811
    _arrived(shop.tenant_id)
    first = arrival.finish_move(shop.tenant_id)["password"]
    second = arrival.finish_move(shop.tenant_id)["password"]
    assert first != second
    _sign_in(shop.email, second)


@pytest.mark.django_db
def test_no_delta_is_applied_after_the_move_is_finished(shop):  # noqa: F811
    manifest = _arrived(shop.tenant_id)
    out = io.BytesIO()
    package.export_package(shop.tenant_id, out, since=package.delta_since(manifest))
    arrival.finish_move(shop.tenant_id)
    with pytest.raises(package.PackageError) as caught:
        delta.apply_delta(out)
    assert "finished" in caught.value.problems[0]


@pytest.mark.django_db
def test_the_business_arrives_on_the_plan_it_ran_on_or_the_one_asked_for(shop):  # noqa: F811
    assert _arrived(shop.tenant_id)["plan_in_force"] == "business"
    shop.set_plan("free_mobile")  # what the subscription row happens to say
    assert arrival.finish_move(shop.tenant_id)["plan"] == "business"
    with tenant_context(shop.tenant_id):
        assert TenantSubscription.objects.get().plan.code == "business"


@pytest.mark.django_db
def test_finishing_can_be_tried_first_and_the_plan_chosen(shop):  # noqa: F811
    _arrived(shop.tenant_id)
    done = arrival.finish_move(shop.tenant_id, plan="enterprise", dry_run=True)
    assert done["plan"] == "enterprise" and "password" not in done
    with tenant_context(shop.tenant_id):  # row-level security shows it only then
        assert Arrival.objects.get(tenant_id=shop.tenant_id).finished_at is None
    assert shop.client.get("/api/v1/auth/me").status_code == 200
    with pytest.raises(package.PackageError):
        arrival.finish_move(shop.tenant_id, plan="no_such_plan")


@pytest.mark.django_db
def test_with_several_owners_one_is_named(shop):  # noqa: F811
    second = shop.add_staff("general_manager", name="Second owner")
    with tenant_context(shop.tenant_id):
        ScopeAssignment.objects.create(
            membership_id=second.membership_id,
            role=Role.objects.get(template_code=OWNER, is_system=True),
            scope_type="business",
        )
    _arrived(shop.tenant_id)
    with pytest.raises(package.PackageError) as caught:
        arrival.finish_move(shop.tenant_id)
    assert second.email in caught.value.problems[0]
    assert arrival.finish_move(shop.tenant_id, owner=second.email)["owner"] == second.email


@pytest.mark.django_db
def test_a_business_that_did_not_move_here_is_not_handed_over(shop):  # noqa: F811
    with pytest.raises(package.PackageError):
        arrival.finish_move(shop.tenant_id)


@pytest.mark.django_db
def test_the_commands_finish_a_move_and_show_the_password_once(shop, capsys):  # noqa: F811
    with pytest.raises(CommandError):
        call_command("finish_move", str(shop.tenant_id))
    _arrived(shop.tenant_id)
    call_command("finish_move", str(shop.tenant_id))
    out = capsys.readouterr().out
    assert shop.email in out and "First password (shown only now):" in out


@BOTH
def test_the_apply_command(shop, tmp_path, capsys):  # noqa: F811
    rehearsal = _rehearse(shop.tenant_id)
    _Trading(shop).sell()
    path = tmp_path / "evening.zip"
    path.write_bytes(_delta_after(shop.tenant_id, rehearsal))
    for expected in ("Dry run", "Applied and reconciled.", "already applied"):
        extra = ["--dry-run"] if expected == "Dry run" else []
        call_command("apply_delta", str(path), "--database", TARGET, *extra)
        assert expected in capsys.readouterr().out
    assert Permission.objects.using(TARGET).exists()


@BOTH
def test_a_switch_changed_after_the_rehearsal_arrives_with_the_delta(shop):  # noqa: F811
    """Doc 27: the switches move with the business, also when changed during the move."""
    from apps.organisations.models import Organisation

    rehearsal = _rehearse(shop.tenant_id)
    changed = shop.client.patch(
        "/api/v1/organisation/features",
        {"changes": {"transfers": False, "shifts": True}},
        format="json",
    )
    assert changed.status_code == 200, changed.json()
    typed = shop.client.patch("/api/v1/organisation", {"business_type": "pharmacy"}, format="json")
    assert typed.status_code == 200, typed.json()

    assert _apply(_delta_after(shop.tenant_id, rehearsal))["ok"]
    with tenant_context(shop.tenant_id):
        org = Organisation.objects.using(TARGET).get(pk=shop.organisation_id)
    assert (org.business_type, org.modules, org.use_shifts) == (
        "pharmacy",
        {"transfers": False},
        True,
    )
