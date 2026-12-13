"""Step 9.3 (doc 25 §5.2, §5.3): a business frozen for a move.

While frozen it is read-only, and what its tills send is held, not applied. The held events
travel with the business and are applied once when the move is finished, or at the source if
the move is called off. Whatever arrives after the last delta follows in a small file.
"""

import io
import json
import threading
import uuid
import zipfile

import pytest
from django.core.management import CommandError, call_command
from django.db import connection, connections, transaction
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import Device
from apps.audit.services import verify_chain
from apps.migration import arrival, delta, freeze, held, package
from apps.organisations import services as organisations
from apps.organisations.models import Tenant
from apps.payments.models import PaymentAttempt, ProviderAccount
from apps.platform_core.context import tenant_context
from apps.platform_core.policy import PUBLIC
from apps.sales.models import Sale
from apps.sync.models import ConflictRecord, DeviceSyncState, HeldEvent, InboxEvent, SyncBatch
from conftest import PASSWORD, device_payload

from .routes import api_routes
from .sync_helpers import Till, product
from .test_data_export import TARGET, _prepare_empty_installation, shop  # noqa: F401
from .test_payments import ask, status_of, webhook
from .test_payments import shop as paying_shop  # noqa: F401

SAFE = {"get", "head", "options"}


def _till(shop_, seq=100):
    till = Till(shop_.client, shop_.register_id)
    till.seq = seq
    return till


def _soap(shop_):
    return product(shop_.client, "Move Soap", "4.00", stock=50, branch=shop_.branch_id)


def _sale(till, item, **kwargs):
    return till.sale([(item, 2)], tenders=[("cash", "8.00")], **kwargs)


def _push(till, *events, held_ok=True, expect=200):
    body = {
        "batch_id": str(uuid.uuid4()),
        "client_schema_version": 1,
        "events": list(events),
    }
    if held_ok:
        body["accepts_held"] = True
    resp = till.client.post("/api/v1/sync/push", body, format="json")
    assert resp.status_code == expect, resp.json()
    return resp.json().get("results", resp.json())


def _count(shop_, model):
    with tenant_context(shop_.tenant_id):
        return model.objects.count()


def _records(shop_):
    """What holding must leave alone."""
    return [_count(shop_, m) for m in (Sale, InboxEvent, SyncBatch)]


def _sync_states(shop_):
    with tenant_context(shop_.tenant_id):
        return list(DeviceSyncState.objects.values_list("highest_seq", "updated_at"))


def _arrived(shop_):
    """Frozen at the source and recorded as having arrived (finishing works on the
    installation's own database, so source and destination are this one)."""
    freeze.freeze(shop_.tenant_id)
    manifest = _manifest(package.package_bytes(shop_.tenant_id))
    with tenant_context(shop_.tenant_id):
        arrival.record_package(manifest)


def _manifest(data):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return json.loads(zf.read("manifest.json"))


# ---------------------------------------------------------------- held, not applied


@pytest.mark.django_db
def test_what_a_till_sends_while_frozen_is_held_and_nothing_else_changes(shop):  # noqa: F811
    item = _soap(shop)
    till = _till(shop)
    before_freeze = _sale(till, item)
    assert _push(till, before_freeze)[0]["status"] == "accepted"
    freeze.freeze(shop.tenant_id)
    records, states = _records(shop), _sync_states(shop)

    during = _sale(till, item)
    results = _push(till, before_freeze, during)
    assert [r["status"] for r in results] == ["duplicate", "held"]
    assert _push(till, during)[0]["status"] == "held"  # asked again: kept once
    assert _count(shop, HeldEvent) == 1
    assert _records(shop) == records and _sync_states(shop) == states


@pytest.mark.django_db
def test_an_older_till_is_told_to_keep_its_sales(shop):  # noqa: F811
    item = _soap(shop)
    till = _till(shop)
    freeze.freeze(shop.tenant_id)
    body = _push(till, _sale(till, item), held_ok=False, expect=423)
    assert body["code"] == "tenant_write_frozen"
    assert _count(shop, HeldEvent) == 0


@pytest.mark.django_db
def test_an_event_that_could_never_be_applied_is_refused_at_once(shop):  # noqa: F811
    item = _soap(shop)
    till = _till(shop)
    freeze.freeze(shop.tenant_id)
    bad = _sale(till, item)
    del bad["payload"]["sale"]["lines"]
    assert _push(till, bad)[0]["error_code"] == "invalid_event"
    assert _count(shop, HeldEvent) == 0


# ---------------------------------------------------------------- read-only


def _write_routes():
    for route in api_routes():
        declared = getattr(route.view_class, "required_permissions", None) or {}
        for method, action in route.methods.items():
            code = declared.get(action, declared.get(method.upper()))
            if method not in SAFE and code != PUBLIC:
                yield route, method


@pytest.mark.django_db
def test_every_change_is_refused_while_frozen(shop):  # noqa: F811
    freeze.freeze(shop.tenant_id)
    allowed, refused = set(), 0
    for route, method in _write_routes():
        if getattr(route.view_class, "allowed_while_frozen", False):
            allowed.add(route.name)
            continue
        url = reverse(route.name, kwargs={k: str(uuid.uuid4()) for k in route.kwargs})
        resp = getattr(shop.client, method)(url, {}, format="json")
        assert resp.status_code == 423, f"{method.upper()} {url} -> {resp.status_code}"
        assert resp.json()["code"] == "tenant_write_frozen"
        refused += 1
    assert refused > 50
    assert allowed == {"auth-logout", "sync-push"}
    assert shop.client.get("/api/v1/products").status_code == 200


@pytest.mark.django_db
def test_waiting_payments_are_left_for_the_new_server(paying_shop, capsys):  # noqa: F811
    attempt = ask(paying_shop.extra["cashier"], paying_shop, phone="0241234569")
    freeze.freeze(paying_shop.tenant_id)
    refused = webhook(paying_shop, attempt)
    assert refused.status_code == 503  # the provider sends it again
    call_command("check_payments")
    assert "nothing waiting" in capsys.readouterr().out


@pytest.mark.django_db
def test_a_new_till_cannot_sign_in_while_frozen(shop):  # noqa: F811
    """The new server would not know it, and what it sent would be lost."""
    known = device_payload()

    def sign_in(device):
        body = {"identifier": shop.email, "password": PASSWORD, "device": device}
        return APIClient().post("/api/v1/auth/login", body, format="json")

    assert sign_in(known).status_code == 200
    freeze.freeze(shop.tenant_id)
    assert sign_in(known).status_code == 200
    refused = sign_in(device_payload())
    assert refused.status_code == 423, refused.json()
    assert refused.json()["code"] == "tenant_write_frozen"


@pytest.mark.django_db
def test_asking_about_a_payment_changes_nothing_while_frozen(paying_shop):  # noqa: F811
    till = paying_shop.extra["cashier"]
    attempt = ask(till, paying_shop)  # the provider would answer "paid"
    freeze.freeze(paying_shop.tenant_id)
    with tenant_context(paying_shop.tenant_id):
        PaymentAttempt.objects.update(last_checked_at=None)  # due to be asked about
        before = PaymentAttempt.objects.values().get(pk=attempt["id"])
    status_of(till, attempt)
    with tenant_context(paying_shop.tenant_id):
        assert PaymentAttempt.objects.values().get(pk=attempt["id"]) == before


@pytest.mark.django_db
def test_a_moved_account_without_keys_does_not_stop_the_payment_check(paying_shop, capsys):  # noqa: F811
    ask(paying_shop.extra["cashier"], paying_shop, phone="0241234569")
    with tenant_context(paying_shop.tenant_id):
        ProviderAccount.objects.update(credentials="")  # as an imported account arrives
    call_command("check_payments")
    assert "1 " in capsys.readouterr().out


# ---------------------------------------------------------------- calling it off


@pytest.mark.django_db
def test_calling_a_move_off_applies_what_was_held_once(shop):  # noqa: F811
    item = _soap(shop)
    till = _till(shop)
    freeze.freeze(shop.tenant_id)
    events = [_sale(till, item), _sale(till, item)]
    _push(till, *events)
    sales = _count(shop, Sale)

    tried = freeze.unfreeze(shop.tenant_id, dry_run=True)
    assert tried["held"] == {"accepted": 2} and _count(shop, Sale) == sales
    done = freeze.unfreeze(shop.tenant_id)
    assert done["held"] == {"accepted": 2} and done["held_refused"] == []
    assert _count(shop, Sale) == sales + 2
    answer = _push(till, *events)  # the till asks again
    assert [r["status"] for r in answer] == ["duplicate", "duplicate"]
    assert _count(shop, Sale) == sales + 2
    with tenant_context(shop.tenant_id):
        assert verify_chain(shop.tenant_id) == (True, None)


@pytest.mark.django_db
def test_freezing_twice_and_opening_an_open_business_are_refused(shop):  # noqa: F811
    with pytest.raises(package.PackageError):
        freeze.unfreeze(shop.tenant_id)
    freeze.freeze(shop.tenant_id, dry_run=True)
    freeze.freeze(shop.tenant_id)  # the dry run froze nothing
    with pytest.raises(package.PackageError):
        freeze.freeze(shop.tenant_id)


# ---------------------------------------------------------------- the move


@pytest.mark.django_db(databases=["default", TARGET])
def test_the_held_events_travel_in_the_final_delta(shop):  # noqa: F811
    item = _soap(shop)
    till = _till(shop)
    rehearsal = package.package_bytes(shop.tenant_id)
    _prepare_empty_installation()
    package.import_package(io.BytesIO(rehearsal), using=TARGET)

    freeze.freeze(shop.tenant_id)
    _push(till, _sale(till, item))
    out = io.BytesIO()
    package.export_package(shop.tenant_id, out, since=package.delta_since(_manifest(rehearsal)))
    done = delta.apply_delta(out, using=TARGET)
    assert done["added"]["sync.held_event"] == 1
    # finish_move goes by this: the destination knows the delta came from a frozen business.
    assert Tenant.objects.using(TARGET).get(pk=shop.tenant_id).status == "write_frozen"
    with tenant_context(shop.tenant_id):
        carried = HeldEvent.all_tenants.using(TARGET).get()
        assert carried.applied_at is None
        assert not Sale.all_tenants.using(TARGET).filter(device_seq=carried.device_seq).exists()


@pytest.mark.django_db
def test_finishing_the_move_applies_what_was_held(shop):  # noqa: F811
    item = _soap(shop)
    till = _till(shop)
    freeze.freeze(shop.tenant_id)
    sale = _sale(till, item)
    _push(till, sale)
    manifest = _manifest(package.package_bytes(shop.tenant_id))
    with tenant_context(shop.tenant_id):
        arrival.record_package(manifest)
    sales = _count(shop, Sale)

    assert arrival.finish_move(shop.tenant_id, dry_run=True)["held"] == {"accepted": 1}
    assert _count(shop, Sale) == sales
    done = arrival.finish_move(shop.tenant_id)
    assert done["held"] == {"accepted": 1} and done["status"] == "active"
    assert _count(shop, Sale) == sales + 1
    with tenant_context(shop.tenant_id):
        assert HeldEvent.objects.get().outcome == "accepted"
        assert verify_chain(shop.tenant_id) == (True, None)


@pytest.mark.django_db
def test_a_held_sale_that_is_refused_is_shown_to_a_manager(shop):  # noqa: F811
    item = _soap(shop)
    till = _till(shop)
    sale_id = str(uuid.uuid4())
    assert _push(till, _sale(till, item, sale_id=sale_id))[0]["status"] == "accepted"
    freeze.freeze(shop.tenant_id)
    assert _push(till, _sale(till, item, sale_id=sale_id))[0]["status"] == "held"
    done = freeze.unfreeze(shop.tenant_id)
    assert done["held"] == {"rejected": 1}
    assert done["held_refused"][0]["error_code"] == "sale_id_conflict"
    with tenant_context(shop.tenant_id):
        flag = ConflictRecord.objects.get(type="held_event_rejected")
        assert flag.severity == "high" and flag.status == "open"


@pytest.mark.django_db
def test_a_move_is_only_finished_from_a_frozen_business(shop):  # noqa: F811
    manifest = _manifest(package.package_bytes(shop.tenant_id))
    with tenant_context(shop.tenant_id):
        arrival.record_package(manifest)
    with pytest.raises(package.PackageError) as caught:
        arrival.finish_move(shop.tenant_id)
    assert "frozen" in caught.value.problems[0]


# ---------------------------------------------------------------- late arrivals


def _late_events(shop_, till, *events):
    """Events held at the old server after the last delta, as the file it exports. The old
    server is played by freezing again here; the held rows are then dropped."""
    freeze.freeze(shop_.tenant_id)
    _push(till, *events)
    out = io.StringIO()
    assert held.export_held(shop_.tenant_id, out) == len(events)
    with tenant_context(shop_.tenant_id):
        HeldEvent.objects.all().delete()
    freeze.unfreeze(shop_.tenant_id)
    return out.getvalue()


@pytest.mark.django_db
def test_events_held_after_the_last_delta_follow_and_count_once(shop):  # noqa: F811
    item = _soap(shop)
    till = _till(shop)
    late = _late_events(shop, till, _sale(till, item))  # made before, applied after
    _arrived(shop)
    with pytest.raises(package.PackageError) as caught:  # not yet finished
        held.apply_held_file(io.StringIO(_file(shop, [])))
    assert "finish_move" in caught.value.problems[0]
    arrival.finish_move(shop.tenant_id)
    sales = _count(shop, Sale)

    assert held.apply_held_file(io.StringIO(late), dry_run=True)["held"] == {"accepted": 1}
    assert _count(shop, Sale) == sales and _count(shop, HeldEvent) == 0
    assert held.apply_held_file(io.StringIO(late))["held"] == {"accepted": 1}
    assert held.apply_held_file(io.StringIO(late))["held"] == {}
    assert _count(shop, Sale) == sales + 1


@pytest.mark.django_db
# 1200: more sales are still on their way than the list of missing numbers holds.
@pytest.mark.parametrize("before", [0, 1200])
def test_late_sales_still_count_after_the_till_has_sold_on_the_new_server(shop, before):  # noqa: F811
    """The order of a real move (9.7 rehearsal): the till switches and sells before the
    last held file is applied, so the held events arrive below its newest number."""
    item = _soap(shop)
    # A cashier works the till: finishing the move signs the owner out.
    cashier = shop.add_staff("cashier", "branch", [shop.branch_id])
    till = Till(cashier, shop.register_id)
    till.seq = before
    late = _late_events(shop, till, _sale(till, item), _sale(till, item))
    _arrived(shop)
    with tenant_context(shop.tenant_id):  # desktop tills carry on after a move
        Device.objects.update(platform=Device.Platform.ELECTRON)
    arrival.finish_move(shop.tenant_id)
    sales = _count(shop, Sale)

    assert [r["status"] for r in _push(till, _sale(till, item))] == ["accepted"]
    assert held.apply_held_file(io.StringIO(late))["held"] == {"accepted": 2}
    assert _count(shop, Sale) == sales + 3


def _file(shop_, events):
    document = {
        "format": held.FORMAT,
        "tenant_id": str(shop_.tenant_id),
        "sha256": held._checksum(events),
        "events": events,
    }
    return json.dumps(document)


@pytest.mark.django_db
def test_a_damaged_held_file_is_refused(shop):  # noqa: F811
    good = json.loads(_file(shop, []))
    good["events"] = [{"idempotency_key": "added afterwards"}]
    for text in (json.dumps(good), "not json", "{}"):
        with pytest.raises(package.PackageError):
            held.apply_held_file(io.StringIO(text))


@pytest.mark.django_db
def test_the_commands(shop, tmp_path, capsys):  # noqa: F811
    tenant = str(shop.tenant_id)
    item = _soap(shop)
    till = _till(shop)
    call_command("freeze_business", tenant, "--dry-run")
    call_command("freeze_business", tenant)
    with pytest.raises(CommandError):
        call_command("freeze_business", tenant)
    _push(till, _sale(till, item))
    path = tmp_path / "held.json"
    call_command("export_business", tenant, str(path), "--held-only")
    assert "Exported 1 held events" in capsys.readouterr().out
    with pytest.raises(CommandError):
        call_command("apply_held", str(path))  # nothing arrived here
    call_command("unfreeze_business", tenant)
    assert "Held events applied: 1 accepted." in capsys.readouterr().out


# ---------------------------------------------------------------- PostgreSQL: the moment


@pytest.mark.postgres
@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(connection.vendor != "postgresql", reason="needs PostgreSQL")
def test_freezing_waits_for_a_change_already_under_way(make_business):
    """Whatever began before the freeze is finished before it, so the final export has it;
    whatever begins afterwards sees the business frozen."""
    biz = make_business()
    writing, finish, frozen = threading.Event(), threading.Event(), threading.Event()
    errors = []

    def run(work):
        def target():
            try:
                work()
            except Exception as exc:  # noqa: BLE001 - asserted below
                errors.append(exc)
            finally:
                connections.close_all()

        thread = threading.Thread(target=target)
        thread.start()
        return thread

    def write():
        with tenant_context(biz.tenant_id), transaction.atomic():
            organisations.require_writable(biz.tenant_id)
            organisations.require_writable(biz.tenant_id)  # writers don't block each other
            writing.set()
            finish.wait(30)

    def move():
        freeze.freeze(biz.tenant_id)
        frozen.set()

    writer = run(write)
    assert writing.wait(30)
    mover = run(move)
    assert not frozen.wait(1.5), "froze while a change was still being written"
    finish.set()
    writer.join(30)
    mover.join(30)
    assert frozen.is_set() and not errors, errors
    with tenant_context(biz.tenant_id), transaction.atomic():
        with pytest.raises(organisations.BusinessFrozen):
            organisations.require_writable(biz.tenant_id)


# ---------------------------------------------------------------- moved (step 9.4)

NEW_HOME = "https://pos.example.com"


def _moved(shop_):
    freeze.freeze(shop_.tenant_id)
    freeze.mark_moved(shop_.tenant_id, NEW_HOME)


@pytest.mark.django_db
def test_only_a_frozen_business_is_marked_moved_and_it_cannot_be_reopened(shop):  # noqa: F811
    with pytest.raises(package.PackageError):
        freeze.mark_moved(shop.tenant_id, NEW_HOME)
    freeze.freeze(shop.tenant_id)
    freeze.mark_moved(shop.tenant_id, NEW_HOME, dry_run=True)
    assert organisations.moved_to(shop.tenant_id) == ""
    call_command("mark_moved", str(shop.tenant_id), "POS.example.com/")
    assert organisations.moved_to(shop.tenant_id) == NEW_HOME
    with pytest.raises(package.PackageError) as caught:
        freeze.unfreeze(shop.tenant_id)
    assert NEW_HOME in caught.value.problems[0]


@pytest.mark.parametrize(
    "address",
    [
        "",
        "http://pos.example.com",
        "https://user:secret@pos.example.com",
        "https://pos.example.com/login",
        "https://pos.example.com?next=1",
        "javascript:alert(1)",
        "ftp://pos.example.com",
        "https://pos.example.com:99999",
        "https://two words.example.com",
    ],
)
def test_an_address_tills_should_not_be_sent_to_is_refused(address):
    with pytest.raises(package.PackageError):
        freeze.new_address(address)


def test_an_address_on_this_computer_may_use_plain_http():
    assert freeze.new_address("http://127.0.0.1:8601") == "http://127.0.0.1:8601"


@pytest.mark.django_db
def test_a_till_is_told_where_the_business_went_and_its_sales_are_still_held(shop):  # noqa: F811
    item = _soap(shop)
    till = _till(shop)
    freeze.freeze(shop.tenant_id)
    assert "moved_to" not in _push_body(till, _sale(till, item))
    freeze.mark_moved(shop.tenant_id, NEW_HOME)
    body = _push_body(till, _sale(till, item))
    assert body["moved_to"] == NEW_HOME and body["results"][0]["status"] == "held"
    assert shop.client.get("/api/v1/auth/me").json()["moved_to"] == NEW_HOME
    # An older app knows nothing of moving: it must be told to keep its sales, as before.
    old = _push(till, _sale(till, item), held_ok=False, expect=423)
    assert old["code"] == "tenant_write_frozen"


@pytest.mark.django_db
def test_after_a_move_a_known_till_signs_in_and_a_new_one_is_sent_on(shop):  # noqa: F811
    known = device_payload()

    def sign_in(device):
        body = {"identifier": shop.email, "password": PASSWORD, "device": device}
        return APIClient().post("/api/v1/auth/login", body, format="json")

    assert sign_in(known).status_code == 200
    _moved(shop)
    assert sign_in(known).status_code == 200  # it may still have sales to hand over
    refused = sign_in(device_payload())
    assert refused.status_code == 410, refused.json()
    assert refused.json()["code"] == "business_moved" and refused.json()["moved_to"] == NEW_HOME


@pytest.mark.django_db(databases=["default", TARGET])
def test_the_new_server_never_sends_tills_onward(shop):  # noqa: F811
    _moved(shop)
    data = package.package_bytes(shop.tenant_id)
    assert NEW_HOME.encode() not in _everything(data)
    _prepare_empty_installation()
    package.import_package(io.BytesIO(data), using=TARGET)
    assert Tenant.objects.using(TARGET).get(pk=shop.tenant_id).moved_to == ""


def _everything(data):
    """Every record in a package (the audit trail excepted, which keeps the history)."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return b"".join(zf.read(n) for n in zf.namelist() if "audit" not in n)


def _push_body(till, *events):
    body = {
        "batch_id": str(uuid.uuid4()),
        "client_schema_version": 1,
        "accepts_held": True,
        "events": list(events),
    }
    resp = till.client.post("/api/v1/sync/push", body, format="json")
    assert resp.status_code == 200, resp.json()
    return resp.json()


@pytest.mark.django_db
def test_browser_tills_do_not_take_up_device_places_after_a_move(shop):  # noqa: F811
    """A browser is a new device at the new address; the desktop app is the same one."""

    def active():
        with tenant_context(shop.tenant_id):
            return sorted(Device.objects.filter(status="active").values_list("platform", flat=True))

    desktop = {**device_payload(), "platform": "electron"}
    body = {"identifier": shop.email, "password": PASSWORD, "device": desktop}
    assert APIClient().post("/api/v1/auth/login", body, format="json").status_code == 200
    before = active()
    assert "pwa" in before and "electron" in before  # test clients sign in as PWA
    _arrived(shop)
    assert arrival.finish_move(shop.tenant_id, dry_run=True)["browser_devices_retired"] > 0
    assert active() == before
    done = arrival.finish_move(shop.tenant_id)
    assert done["browser_devices_retired"] == len([p for p in before if p != "electron"])
    assert active() == ["electron"]
