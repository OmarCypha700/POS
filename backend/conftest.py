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


def pytest_sessionstart(session):
    """With ACPOS_DB=postgres, stop at once with a plain message if PostgreSQL is not running,
    instead of every test failing with a connection error."""
    from django.conf import settings

    db = settings.DATABASES["default"]
    if "postgres" not in db["ENGINE"]:
        return
    import psycopg

    try:
        psycopg.connect(
            host=db["HOST"] or "localhost",
            port=db["PORT"] or 5432,
            user=db["USER"],
            password=db["PASSWORD"],
            dbname=db["NAME"],
            connect_timeout=3,
        ).close()
    except psycopg.OperationalError as exc:
        pytest.exit(
            "PostgreSQL is not reachable. Start it with: Start-Service postgresql-x64-18 "
            f"(as administrator), or unset ACPOS_DB to use SQLite.\n{exc}",
            returncode=2,
        )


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
        return self.add_staff_with_role(
            self.role_id(template_code), scope_type, scope_ids, name=name
        )

    def add_staff_with_role(self, role_id, scope_type="business", scope_ids=None, name=None):
        """Like add_staff, for any role (a custom one) by its id."""
        n = next(_counter)
        email = f"staff{n}@example.test"
        resp = self.client.post(
            "/api/v1/members",
            {
                "display_name": name or f"Staff {n}",
                "email": email,
                "password": PASSWORD,
                "role": str(role_id),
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
        staff_client.email = email
        staff_client.tokens = login.json()
        return staff_client


@pytest.fixture
def rls_unforced(transactional_db):
    """Lift FORCE ROW LEVEL SECURITY for a test that runs pg_dump. Tests connect as the
    tables' owner with the policies forced on it; a real installation dumps as the owner
    without FORCE, and pg_dump refuses (rightly) to dump a table whose rows policies
    would hide. Forced again afterwards."""
    from django.db import connection

    from apps.platform_core import rls

    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            for table, _nullable in rls.tenant_tables(connection):
                quoted = connection.ops.quote_name(table)
                cursor.execute(f"ALTER TABLE {quoted} NO FORCE ROW LEVEL SECURITY")
    yield
    if connection.vendor == "postgresql":
        rls.apply_policies(connection, force=True)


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
