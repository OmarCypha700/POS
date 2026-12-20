"""Business type at sign-up and local setup (doc 27 §5.4, step M.4)."""

import uuid

import pytest
from django.core.management import call_command

from apps.audit import sentences
from apps.organisations import modules
from apps.organisations.models import Organisation, Tenant
from apps.platform_core.context import tenant_context
from conftest import PASSWORD

pytestmark = pytest.mark.django_db

FEATURES = "/api/v1/organisation/features"

# Copied from the table in doc 27 §5.4, not from the code under test.
STARTS_OFF = {
    "shop": {"credit", "transfers", "pricing"},
    "supermarket": {"credit"},
    "wholesale": set(),
    "pharmacy": {"credit", "pricing"},
    "takeaway": {"transfers", "labels", "pricing"},
    "services": {"purchasing", "transfers", "labels", "pricing"},
    "other": set(),
}


def sign_up(api, **extra):
    body = {
        "business_name": f"Shop {uuid.uuid4().hex[:8]}",
        "owner_name": "Owner",
        "email": f"{uuid.uuid4().hex}@example.test",
        "password": PASSWORD,
        "device": {"installation_id": str(uuid.uuid4()), "platform": "web"},
        **extra,
    }
    return api.post("/api/v1/auth/signup", body, format="json")


def chosen_off(organisation_id, tenant_id):
    with tenant_context(tenant_id):
        org = Organisation.objects.get(pk=organisation_id)
        assert org.use_shifts is None  # a type never sets shifts
        return org.business_type, {k for k, on in org.modules.items() if not on}


@pytest.mark.parametrize("business_type", sorted(STARTS_OFF))
def test_each_type_starts_with_its_switches_off(api, business_type):
    response = sign_up(api, business_type=business_type)
    assert response.status_code == 201, response.json()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {response.json()['access_token']}")

    assert api.get("/api/v1/organisation").json()["business_type"] == business_type
    rows = [r for r in api.get(FEATURES).json() if r["key"] != "shifts"]
    assert {r["key"] for r in rows if r["choice"] is False} == STARTS_OFF[business_type]
    on = set(modules.BUSINESS_TYPE_ON.get(business_type, ()))  # doc 30: pharmacy, batches
    assert {r["key"] for r in rows if r["choice"] is True} == on
    assert all(
        r["choice"] is None for r in rows if r["key"] not in STARTS_OFF[business_type] | on
    )
    assert next(r for r in api.get(FEATURES).json() if r["key"] == "shifts")["choice"] is None


def test_no_type_changes_nothing(api):
    response = sign_up(api)
    assert response.status_code == 201, response.json()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {response.json()['access_token']}")
    assert api.get("/api/v1/organisation").json()["business_type"] == ""
    assert all(r["choice"] is None for r in api.get(FEATURES).json())


def test_an_unknown_type_is_refused(api):
    assert sign_up(api, business_type="restaurant").status_code == 400


def test_sign_up_screens_get_the_types(api):
    types = api.get("/api/v1/auth/installation").json()["business_types"]
    assert {t["value"]: set(t["starts_off"]) for t in types} == STARTS_OFF


def test_changing_the_type_later_flips_no_switch(make_business):
    owner = make_business()
    owner.client.patch(FEATURES, {"changes": {"expenses": False}}, format="json")
    response = owner.client.patch(
        "/api/v1/organisation",
        {"business_type": "services", "modules": {"purchasing": False}},
        format="json",
    )
    assert response.status_code == 200, response.json()
    assert response.json()["business_type"] == "services"
    rows = owner.client.get(FEATURES).json()
    assert {r["key"] for r in rows if r["choice"] is False} == {"expenses"}


def test_local_setup_takes_a_type(settings, monkeypatch):
    settings.DEPLOYMENT_MODE = "local"
    monkeypatch.setenv("LOCAL_OWNER_PASSWORD", PASSWORD)
    call_command(
        "setup_local",
        business="Corner Chemist",
        owner="Efua",
        email="efua@example.test",
        business_type="pharmacy",
        no_migrate=True,
    )
    with tenant_context(Tenant.objects.get(name="Corner Chemist")):
        org = Organisation.objects.get()
        assert org.business_type == "pharmacy"
        assert org.modules == {"credit": False, "pricing": False, "batches": True}


def test_the_tables_cover_every_type():
    values = set(Organisation.BusinessType.values)
    assert set(modules.BUSINESS_TYPE_OFF) == values
    assert sentences.BUSINESS_TYPE_NAMES == dict(Organisation.BusinessType.choices)
    for off in modules.BUSINESS_TYPE_OFF.values():
        assert set(off) <= set(modules.BY_KEY) - {"shifts"}
        # Nothing starts on while a module it needs starts off.
        for module in modules.MODULES:
            if module.key not in off:
                assert not set(module.requires) & set(off)


def test_a_suggestion_can_turn_on_a_module_and_the_one_it_needs_together(make_business):
    owner = make_business()
    owner.client.patch(FEATURES, {"changes": {"credit": False}}, format="json")
    owner.client.patch(FEATURES, {"changes": {"customers": False}}, format="json")
    response = owner.client.patch(
        FEATURES, {"changes": {"credit": True, "customers": True}}, format="json"
    )
    assert response.status_code == 200, response.json()
    assert all(r["on"] for r in response.json() if r["key"] in ("credit", "customers"))
