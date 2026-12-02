"""Demo hosting: seed data, serving the built frontend, and the safety checks."""

from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.urls import clear_url_caches
from rest_framework.test import APIClient

from apps.onboarding import demo
from conftest import device_payload

pytestmark = pytest.mark.django_db

PASSWORD = "demo-pass-12345"


def _login(email):
    resp = APIClient().post(
        "/api/v1/auth/login",
        {"identifier": email, "password": PASSWORD, "device": device_payload()},
        format="json",
    )
    assert resp.status_code == 200, resp.json()
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.json()['access_token']}")
    return client


def test_seed_demo_creates_working_accounts_with_scoped_roles():
    out = StringIO()
    call_command("seed_demo", password=PASSWORD, stdout=out)
    assert "owner@demo.test" in out.getvalue()

    owner = _login("owner@demo.test")
    assert {b["name"] for b in owner.get("/api/v1/branches").json()["results"]} == {
        "Accra branch",
        "Kumasi branch",
    }
    assert owner.get("/api/v1/subscription").json()["plan_code"] == "business"

    branch_manager = _login("branch@demo.test")
    names = [b["name"] for b in branch_manager.get("/api/v1/branches").json()["results"]]
    assert names == ["Kumasi branch"]

    cashier = _login("cashier@demo.test")
    assert cashier.get("/api/v1/audit-events").status_code == 403
    assert [b["name"] for b in cashier.get("/api/v1/branches").json()["results"]] == [
        "Accra branch"
    ]

    manager = _login("manager@demo.test")
    assert manager.get("/api/v1/members").status_code == 200


def test_seed_demo_creates_products_with_stock_at_both_branches():
    from apps.onboarding.demo import PRODUCTS

    call_command("seed_demo", password=PASSWORD, stdout=StringIO())
    owner = _login("owner@demo.test")
    products = owner.get("/api/v1/products?page_size=200").json()["results"]
    assert len(products) == len(PRODUCTS)
    by_name = {p["name"]: p for p in products}
    assert by_name["Milo 400g"]["price"] == "35.0000"
    assert by_name["Milo 400g"]["barcodes"] == ["6001001"]
    assert by_name["Phone charging"]["track_stock"] is False

    branches = {b["name"]: b["id"] for b in owner.get("/api/v1/branches").json()["results"]}
    rice = by_name["Rice (loose)"]["variant_id"]
    levels = owner.get(f"/api/v1/stock-levels?variant={rice}").json()["results"]
    assert {lv["branch"]: lv["on_hand"] for lv in levels} == {
        branches["Accra branch"]: "50.000",
        branches["Kumasi branch"]: "35.500",
    }


def test_seed_demo_has_receipt_details_and_expense_categories():
    from apps.onboarding.demo import DEMO_ADDRESSES, DEMO_FOOTER

    call_command("seed_demo", password=PASSWORD, stdout=StringIO())
    owner = _login("owner@demo.test")
    me = owner.get("/api/v1/auth/me").json()
    assert (me["organisation"]["receipt_footer"], me["organisation"]["tin"]) == (DEMO_FOOTER, "")
    addresses = {b["address"] for b in owner.get("/api/v1/branches").json()["results"]}
    assert addresses == set(DEMO_ADDRESSES)
    categories = owner.get("/api/v1/expense-categories").json()["results"]
    assert len(categories) == 6


def test_seed_demo_is_idempotent():
    call_command("seed_demo", password=PASSWORD, stdout=StringIO())
    out = StringIO()
    call_command("seed_demo", password=PASSWORD, stdout=out)
    assert "already exists" in out.getvalue()


def test_seed_demo_generates_a_valid_password_when_none_given(monkeypatch):
    monkeypatch.delenv("DEMO_PASSWORD", raising=False)
    out = StringIO()
    call_command("seed_demo", stdout=out)
    password = out.getvalue().split("Password for all of them: ")[1].split()[0]
    assert len(password) >= 10
    assert demo.demo_exists()


def test_demo_commands_refuse_to_run_outside_demo_settings():
    with pytest.raises(CommandError, match="demo"):
        call_command("reset_demo", yes=True)
    with pytest.raises(CommandError, match="Demo settings"):
        call_command("rundemo", no_migrate=True)


@pytest.fixture
def built_frontend(tmp_path):
    (tmp_path / "index.html").write_text("<html>home</html>")
    (tmp_path / "404.html").write_text("<html>not found</html>")
    (tmp_path / "dashboard").mkdir()
    (tmp_path / "dashboard" / "index.html").write_text("<html>dashboard</html>")
    with override_settings(FRONTEND_DIST=tmp_path):
        clear_url_caches()
        import importlib

        import config.urls

        importlib.reload(config.urls)
        yield tmp_path
    clear_url_caches()
    importlib.reload(config.urls)


def test_frontend_fallback_redirects_and_serves_404(built_frontend):
    client = APIClient()
    resp = client.get("/dashboard?x=1")
    assert resp.status_code == 302
    assert resp["Location"] == "/dashboard/?x=1"
    resp = client.get("/no-such-page")
    assert resp.status_code == 404
    assert b"not found" in b"".join(resp.streaming_content)
    # API paths keep problem+json errors, never the HTML page.
    resp = client.get("/api/v1/no-such-endpoint")
    assert resp.status_code == 404
    assert resp["Content-Type"] == "application/problem+json"
    assert resp.json()["code"] == "not_found"


def test_segment_prefetch_requests_map_to_exported_files(built_frontend):
    (built_frontend / "dashboard" / "__next.dashboard").mkdir()
    (built_frontend / "dashboard" / "__next.dashboard" / "__PAGE__.txt").write_text("payload")
    resp = APIClient().get("/dashboard/__next.dashboard.__PAGE__.txt")
    assert resp.status_code == 200
    assert b"".join(resp.streaming_content) == b"payload"
    assert APIClient().get("/dashboard/__next.other.__PAGE__.txt").status_code == 404


def test_frontend_fallback_blocks_path_traversal(built_frontend):
    resp = APIClient().get("/../../etc")
    assert resp.status_code in (404, 400)
