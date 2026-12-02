"""Shared test fixtures. Tests exercise the real HTTP API wherever practical."""

import itertools
import uuid
from dataclasses import dataclass, field

import pytest
from rest_framework.test import APIClient

from apps.platform_core.context import tenant_context
from apps.subscriptions.models import Plan, TenantSubscription

_counter = itertools.count(1)
PASSWORD = "correct-horse-battery"


def device_payload(label="Test device", register_id=None):
    data = {"installation_id": str(uuid.uuid4()), "platform": "pwa", "label": label}
    if register_id:
        data["register_id"] = str(register_id)
    return data


def authed_client(access_token):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access_token}")
    return client


@dataclass
class Business:
    client: APIClient
    tokens: dict
    tenant_id: str
    organisation_id: str
    branch_id: str
    register_id: str
    membership_id: str
    email: str
    extra: dict = field(default_factory=dict)

    def set_plan(self, code):
        with tenant_context(self.tenant_id):
            sub = TenantSubscription.objects.get()
            sub.plan = Plan.objects.get(code=code)
            sub.save()

    def role_id(self, template_code):
        resp = self.client.get("/api/v1/roles")
        return next(r["id"] for r in resp.json() if r["template_code"] == template_code)

    def add_staff(self, template_code, scope_type="business", scope_ids=None, name=None):
        """Create a staff member through the API and return a client signed in as them."""
        n = next(_counter)
        email = f"staff{n}@example.test"
        resp = self.client.post(
            "/api/v1/members",
            {
                "display_name": name or f"Staff {n}",
                "email": email,
                "password": PASSWORD,
                "role": self.role_id(template_code),
                "scope_type": scope_type,
                "scope_ids": [str(i) for i in (scope_ids or [])],
            },
            format="json",
        )
        assert resp.status_code == 201, resp.json()
        login = APIClient().post(
            "/api/v1/auth/login",
            {"identifier": email, "password": PASSWORD, "device": device_payload()},
            format="json",
        )
        assert login.status_code == 200, login.json()
        staff_client = authed_client(login.json()["access_token"])
        staff_client.membership_id = resp.json()["id"]
        staff_client.tokens = login.json()
        return staff_client


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def make_business(db):
    def _make(name=None, plan="business"):
        n = next(_counter)
        email = f"owner{n}@example.test"
        resp = APIClient().post(
            "/api/v1/auth/signup",
            {
                "business_name": name or f"Shop {n}",
                "owner_name": f"Owner {n}",
                "email": email,
                "password": PASSWORD,
                "device": device_payload("Owner phone"),
            },
            format="json",
        )
        assert resp.status_code == 201, resp.json()
        data = resp.json()
        business = Business(
            client=authed_client(data["access_token"]),
            tokens=data,
            tenant_id=data["tenant_id"],
            organisation_id=data["organisation_id"],
            branch_id=data["branch_id"],
            register_id=data["register_id"],
            membership_id=data["membership_id"],
            email=email,
        )
        if plan:
            business.set_plan(plan)
        return business

    return _make
