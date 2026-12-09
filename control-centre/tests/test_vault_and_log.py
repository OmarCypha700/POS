"""Stored secrets and the staff log."""

import io

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, connection

from cc.core import crypto
from cc.registry.models import Customer, Installation, Vps
from cc.staff.models import StaffCode
from cc.stafflog.models import AppendOnlyError, StaffEvent
from cc.stafflog.services import record, verify_chain
from cc.vault.models import Secret

VALUE = "example-database-password-0123456789"


@pytest.fixture
def inst(db):
    vps = Vps.objects.create(name="vps-a", ipv4="203.0.113.10", cpus=4, memory_mb=8192, disk_gb=160)
    customer = Customer.objects.create(name="Kumasi Mart")
    return Installation.objects.create(
        customer=customer,
        slug="kumasi-mart",
        domain="kumasi-mart.example.com",
        deployment="dedicated",
        vps=vps,
        plan="business",
        version="1.0.0",
    )


@pytest.fixture
def secret(inst):
    s = Secret(installation=inst, name=Secret.Name.DB_RUNTIME_PASSWORD)
    s.set_value(VALUE)
    s.save()
    return s


def test_a_secret_added_in_the_admin_is_stored_sealed_and_logged_without_its_value(
    make_staff, inst
):
    client = make_staff("operations").client()
    resp = client.post(
        "/admin/vault/secret/add/",
        {"installation": inst.pk, "name": "backup_passphrase", "value": VALUE},
    )
    assert resp.status_code == 302, resp.content
    stored = Secret.objects.get()
    assert VALUE not in stored.sealed and stored.value() == VALUE
    event = StaffEvent.objects.get(action="secret.added")
    assert "value" in event.fields
    assert VALUE not in str(StaffEvent.objects.values_list())


def test_the_admin_never_shows_a_value(make_staff, secret):
    client = make_staff("operations").client()
    for url in ("/admin/vault/secret/", f"/admin/vault/secret/{secret.pk}/change/"):
        assert VALUE not in client.get(url).content.decode()


def test_showing_a_secret_needs_a_new_code_and_a_reason_and_is_logged(make_staff, secret):
    staff = make_staff("operations")
    client = staff.client()
    url = f"/admin/vault/secret/{secret.pk}/reveal/"
    page = client.get(url)
    assert page.status_code == 200 and VALUE not in page.content.decode()
    assert "no-store" in page["Cache-Control"]

    last = StaffCode.objects.get(user=staff.user).last_step
    from cc.core import totp

    reused = totp.code_at(staff.secret, last)  # the code used to sign in
    resp = client.post(url, {"code": reused, "reason": "Restoring after disk failure"})
    assert VALUE not in resp.content.decode()

    resp = client.post(url, {"code": staff.code(), "reason": "short"})
    assert VALUE not in resp.content.decode()  # reason too short

    resp = client.post(url, {"code": staff.code(), "reason": "Restoring after disk failure"})
    assert VALUE in resp.content.decode()
    event = StaffEvent.objects.get(action="secret.shown")
    assert event.reason == "Restoring after disk failure" and event.actor == staff.username


def test_support_staff_cannot_show_secrets(make_staff, secret):
    client = make_staff("support").client()
    assert client.get(f"/admin/vault/secret/{secret.pk}/reveal/").status_code == 403


def test_a_secret_cannot_be_moved_to_another_installation(secret, inst):
    other = Installation.objects.create(
        customer=inst.customer,
        slug="kumasi-mart-2",
        domain="kumasi-mart-2.example.com",
        deployment="dedicated",
        vps=inst.vps,
        plan="business",
        version="1.0.0",
    )
    Secret.objects.filter(pk=secret.pk).update(installation=other)
    with pytest.raises(crypto.VaultError):
        Secret.objects.get(pk=secret.pk).value()


def test_rotating_the_key_reseals_everything(make_staff, secret, vault_key):
    staff = make_staff()
    call_command("vault_key", "add", stdout=io.StringIO())
    new_id = crypto.current_key_id()
    call_command("vault_key", "rotate", stdout=io.StringIO())
    secret.refresh_from_db()
    assert secret.key_id == new_id and secret.value() == VALUE
    assert StaffCode.objects.get(user=staff.user).key_id == new_id
    call_command("vault_key", "check", stdout=io.StringIO())
    assert StaffEvent.objects.filter(action="vault.rotated").exists()


def test_check_names_what_does_not_open(secret, vault_key):
    vault_key.write_text(crypto.new_key_line("k9") + "\n", encoding="ascii")
    with pytest.raises(CommandError, match="kumasi-mart"):
        call_command("vault_key", "check", stdout=io.StringIO())


def test_create_refuses_to_overwrite_a_key_file(vault_key):
    with pytest.raises(CommandError, match="already exists"):
        call_command("vault_key", "create", stdout=io.StringIO())


def test_create_makes_a_usable_key_file(settings, tmp_path, db):
    settings.VAULT_KEY_FILE = str(tmp_path / "new" / "vault.key")
    call_command("vault_key", "create", stdout=io.StringIO())
    assert crypto.open_sealed(*crypto.seal("x", "p"), "p") == "x"


def test_the_staff_log_is_chained_and_cannot_be_changed(db):
    for n in range(3):
        record("tester", f"test.{n}")
    assert verify_chain() == (True, None)
    event = StaffEvent.objects.order_by("seq").first()
    event.reason = "edited"
    with pytest.raises(AppendOnlyError):
        event.save()
    with pytest.raises(AppendOnlyError):
        event.delete()
    for sql in ("UPDATE stafflog_staffevent SET reason = 'x'", "DELETE FROM stafflog_staffevent"):
        with pytest.raises(DatabaseError), connection.cursor() as cursor:
            cursor.execute(sql)


def test_the_chain_check_notices_a_missing_tail(db):
    for n in range(3):
        record("tester", f"test.{n}")
    from cc.stafflog.models import LogHead

    LogHead.objects.filter(pk=1).update(last_seq=4)
    assert verify_chain() == (False, 4)


def test_the_log_is_read_only_in_the_admin(make_staff):
    client = make_staff("admin").client()
    event = StaffEvent.objects.first()
    assert client.get("/admin/stafflog/staffevent/").status_code == 200
    assert client.get("/admin/stafflog/staffevent/add/").status_code == 403
    page = client.get(f"/admin/stafflog/staffevent/{event.pk}/change/").content.decode()
    assert 'type="submit"' not in page or "Save" not in page
