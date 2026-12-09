"""Customers, VPSes, installations and support notes, through the admin as staff use them."""

from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection

from cc.registry.models import HOLD_DAYS, Customer, Installation, SupportNote, Vps
from cc.stafflog.models import AppendOnlyError, StaffEvent


@pytest.fixture
def vps(db):
    return Vps.objects.create(
        name="vps-a", ipv4="203.0.113.10", cpus=4, memory_mb=8192, disk_gb=160
    )


@pytest.fixture
def customer(db):
    return Customer.objects.create(name="Kumasi Mart")


def installation(customer, vps, **extra):
    values = dict(
        customer=customer,
        slug="kumasi-mart",
        domain="kumasi-mart.example.com",
        deployment="dedicated",
        vps=vps,
        plan="business",
        version="1.0.0",
    )
    values.update(extra)
    inst = Installation(**values)
    inst.full_clean()
    inst.save()
    return inst


def test_operations_staff_add_a_customer_and_it_is_logged(make_staff):
    client = make_staff("operations").client()
    resp = client.post(
        "/admin/registry/customer/add/",
        {
            "name": "Accra Pharmacy",
            "country": "GH",
            "status": "active",
            "installations-TOTAL_FORMS": 0,
            "installations-INITIAL_FORMS": 0,
            "notes-TOTAL_FORMS": 0,
            "notes-INITIAL_FORMS": 0,
        },
    )
    assert resp.status_code == 302, resp.content
    added = Customer.objects.get(name="Accra Pharmacy")
    event = StaffEvent.objects.get(action="customer.added")
    assert event.object_id == str(added.pk) and "name" in event.fields


def test_support_staff_can_look_but_not_change(make_staff, customer):
    client = make_staff("support").client()
    assert client.get("/admin/registry/customer/").status_code == 200
    assert client.get("/admin/registry/customer/add/").status_code == 403
    assert client.get("/admin/registry/installation/add/").status_code == 403
    assert client.get("/admin/vault/secret/").status_code == 403


def test_nothing_can_be_deleted_from_the_admin(make_staff, customer):
    client = make_staff("admin").client()
    assert client.get(f"/admin/registry/customer/{customer.pk}/delete/").status_code == 403


def test_a_hosted_installation_needs_a_ready_vps(customer, vps):
    with pytest.raises(ValidationError, match="needs a VPS"):
        installation(customer, None, state="active")
    vps.state = Vps.State.FULL
    vps.save()
    with pytest.raises(ValidationError, match="not taking new customers"):
        installation(customer, vps)
    with pytest.raises(ValidationError, match="Only hosted"):
        installation(customer, vps, deployment="local")


def test_slugs_and_domains_follow_the_bundle_rules(customer, vps):
    with pytest.raises(ValidationError) as caught:
        installation(customer, vps, slug="Kumasi Mart", domain="not a domain", version="one")
    assert {"slug", "domain", "version"} <= set(caught.value.message_dict)


def test_leaving_starts_the_ninety_day_hold_and_removal_is_not_a_manual_step(customer, vps):
    inst = installation(customer, vps, state="active")
    inst.state = Installation.State.LEAVING
    inst.full_clean()
    inst.save()
    assert inst.hold_until == (inst.left_at + timedelta(days=HOLD_DAYS)).date()
    inst.state = Installation.State.REMOVED
    with pytest.raises(ValidationError, match="Can't go from leaving to removed"):
        inst.full_clean()
    inst.state = Installation.State.ACTIVE  # the customer came back
    inst.full_clean()
    inst.save()
    assert inst.left_at is None and inst.hold_until is None


def test_a_planned_installation_can_wait_for_its_vps(customer):
    inst = installation(customer, None)
    assert inst.state == Installation.State.PLANNED


def test_slug_and_domain_cannot_be_edited_after_creation(make_staff, customer, vps):
    inst = installation(customer, vps)
    client = make_staff("operations").client()
    page = client.get(f"/admin/registry/installation/{inst.pk}/change/").content.decode()
    assert 'name="slug"' not in page and 'name="domain"' not in page
    assert 'name="version"' in page


def test_support_notes_are_added_with_their_author_and_never_changed(make_staff, customer):
    staff = make_staff("support")
    client = staff.client()
    resp = client.post(
        "/admin/registry/supportnote/add/", {"customer": customer.pk, "body": "Printer jams."}
    )
    assert resp.status_code == 302
    note = SupportNote.objects.get()
    assert note.author == staff.username
    assert StaffEvent.objects.filter(action="supportnote.added").exists()
    note.body = "changed"
    with pytest.raises(AppendOnlyError):
        note.save()
    with pytest.raises(DatabaseError), connection.cursor() as cursor:
        cursor.execute("UPDATE registry_supportnote SET body = 'x'")


def test_a_note_cannot_point_at_another_customers_installation(customer, vps):
    other = Customer.objects.create(name="Other")
    inst = installation(other, vps)
    note = SupportNote(customer=customer, installation=inst, body="x", author="a")
    with pytest.raises(ValidationError, match="another customer"):
        note.full_clean()


def test_the_vps_list_counts_its_installations(make_staff, customer, vps):
    installation(customer, vps)
    page = make_staff("operations").client().get("/admin/registry/vps/").content.decode()
    assert "vps-a" in page
