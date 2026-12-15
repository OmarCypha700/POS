"""The payment provider's keys, hardened (ADR-063): the owner alone enters them, with the
password again; they are write-only and encrypted with a key of their own; a dedicated server
may use its own key but a shared one never does; and a change shows to the owners."""

import pytest

from apps.payments.models import ProviderAccount
from apps.platform_core.context import tenant_context
from conftest import PASSWORD

from .test_payments import SECRET, WEBHOOK_SECRET, connect

pytestmark = pytest.mark.django_db

ACCOUNTS = "/api/v1/payment-accounts"


# ---------------------------------------------------------------- the owner's password again


def test_keys_are_refused_without_the_owners_password(make_business):
    biz = make_business()
    missing = connect(biz, password=None)
    assert missing.status_code == 400
    wrong = connect(biz, password="not-my-password")
    assert wrong.status_code == 400 and wrong.json()["code"] == "wrong_password"
    with tenant_context(biz.tenant_id):
        assert ProviderAccount.objects.count() == 0  # nothing was saved


def test_replacing_keys_needs_the_password_too(make_business):
    biz = make_business()
    account = connect(biz).json()
    body = {"credentials": {"secret_key": "sk_fake_NEWKEY_9999", "webhook_secret": "whsec_new_000"}}
    assert biz.client.patch(f"{ACCOUNTS}/{account['id']}", body, format="json").status_code == 400
    wrong = biz.client.patch(
        f"{ACCOUNTS}/{account['id']}", {**body, "password": "nope"}, format="json"
    )
    assert wrong.status_code == 400 and wrong.json()["code"] == "wrong_password"
    assert wrong.json().get("credentials_hint") is None
    ok = biz.client.patch(
        f"{ACCOUNTS}/{account['id']}", {**body, "password": PASSWORD}, format="json"
    )
    assert ok.status_code == 200 and ok.json()["credentials_hint"] == "…9999"


def test_other_changes_to_the_account_do_not_ask_for_it(make_business):
    biz = make_business()
    account = connect(biz).json()
    resp = biz.client.patch(f"{ACCOUNTS}/{account['id']}", {"status": "disabled"}, format="json")
    assert resp.status_code == 200 and resp.json()["status"] == "disabled"


def test_guessing_the_password_here_pauses_the_account_like_signing_in(make_business):
    biz = make_business()
    for _ in range(10):
        resp = connect(biz, password="guess")
    assert resp.status_code == 403 and resp.json()["code"] == "account_paused"
    # Paused: even the right password is not looked at until the pause ends.
    again = connect(biz)
    assert again.status_code == 403 and again.json()["code"] == "account_paused"


# ---------------------------------------------------------------- only the owner


def test_no_role_but_the_owner_can_hold_the_permission(make_business):
    biz = make_business()
    made = biz.client.post(
        "/api/v1/roles",
        {"name": "Money person", "permissions": ["payments.account.manage"]},
        format="json",
    )
    assert made.status_code == 403 and made.json()["code"] == "owner_only_permission"
    role = biz.client.post(
        "/api/v1/roles", {"name": "Helper", "permissions": ["payments.gateway.use"]}, format="json"
    )
    assert role.status_code == 201, role.json()
    added = biz.client.patch(
        f"/api/v1/roles/{role.json()['id']}",
        {"permissions": ["payments.gateway.use", "payments.account.manage"]},
        format="json",
    )
    assert added.status_code == 403 and added.json()["code"] == "owner_only_permission"


def test_a_manager_can_neither_see_nor_change_the_account(make_business):
    biz = make_business()
    account = connect(biz).json()
    manager = biz.add_staff("general_manager")
    assert manager.get(ACCOUNTS).status_code == 403
    assert manager.get(f"{ACCOUNTS}/{account['id']}").status_code == 403
    for body in (
        {"status": "disabled"},
        {"credentials": {"secret_key": "x"}, "password": PASSWORD},
    ):
        resp = manager.patch(f"{ACCOUNTS}/{account['id']}", body, format="json")
        assert resp.status_code == 403
    assert manager.post(f"{ACCOUNTS}/{account['id']}/check").status_code == 403


# ---------------------------------------------------------------- the keys at rest


def test_keys_are_encrypted_write_only_and_in_no_response_log_or_export(make_business):
    from apps.payments import crypto

    biz = make_business()
    created = connect(biz)
    assert created.status_code == 201
    shown = created.content.decode() + biz.client.get(ACCOUNTS).content.decode()
    assert (
        SECRET not in shown and WEBHOOK_SECRET not in shown and "credentials" not in created.json()
    )
    with tenant_context(biz.tenant_id):
        row = ProviderAccount.objects.get()
        assert SECRET not in row.credentials and row.key_source == "entered"
        assert crypto.decrypt(row.credentials)["secret_key"] == SECRET


def test_the_encryption_key_is_its_own_not_the_servers_secret_key(settings):
    from apps.payments import crypto

    settings.PAYMENTS_KEY = "p" * 40
    sealed = crypto.encrypt({"secret_key": "sk_x"})
    settings.PAYMENTS_KEY = "q" * 40
    assert crypto.decrypt(sealed) is None  # a different PAYMENTS_KEY cannot open it
    settings.PAYMENTS_KEY = "p" * 40
    assert crypto.decrypt(sealed) == {"secret_key": "sk_x"}


# ---------------------------------------------------------------- a dedicated server's own key

PS_KEY = "sk_test_MADEUPKEYFORTESTS0000000000001234"


def _paystack(biz, **body):
    return biz.client.post(
        ACCOUNTS,
        {"provider": "paystack", "password": PASSWORD, **body},
        format="json",
    )


def test_a_dedicated_server_may_use_its_own_key_without_it_being_typed(make_business, settings):
    settings.DEPLOYMENT_MODE = "dedicated"
    settings.PAYSTACK_SECRET_KEY = PS_KEY
    biz = make_business()
    offered = {p["code"]: p for p in biz.client.get(f"{ACCOUNTS}/providers").json()}
    assert offered["paystack"]["server_key_mode"] == "test"
    resp = _paystack(biz, use_server_key=True)
    assert resp.status_code == 201, resp.json()
    assert resp.json()["key_source"] == "server" and resp.json()["mode"] == "test"
    assert PS_KEY not in resp.content.decode()
    with tenant_context(biz.tenant_id):
        assert ProviderAccount.objects.get().credentials == ""  # nothing stored


def test_a_shared_server_never_uses_a_key_of_its_own(make_business, settings):
    settings.DEPLOYMENT_MODE = "shared"
    settings.PAYSTACK_SECRET_KEY = PS_KEY
    biz = make_business()
    offered = {p["code"]: p for p in biz.client.get(f"{ACCOUNTS}/providers").json()}
    assert offered["paystack"]["server_key_mode"] is None
    resp = _paystack(biz, use_server_key=True)
    assert resp.status_code == 400 and resp.json()["code"] == "server_key_not_allowed"


def test_an_account_on_the_servers_key_stops_if_the_server_changes_what_it_holds(
    make_business, settings, monkeypatch
):
    from apps.payments import services

    settings.DEPLOYMENT_MODE = "dedicated"
    settings.PAYSTACK_SECRET_KEY = PS_KEY
    biz = make_business()
    account = _paystack(biz, use_server_key=True).json()
    with tenant_context(biz.tenant_id):
        row = ProviderAccount.objects.get(pk=account["id"])
        assert services._credentials(row)["secret_key"] == PS_KEY
        settings.PAYSTACK_SECRET_KEY = "sk_live_" + "x" * 30  # now a live key
        with pytest.raises(services.DomainError) as changed:
            services._credentials(row)
        assert changed.value.code == "provider_mode_changed"
        settings.PAYSTACK_SECRET_KEY = ""
        with pytest.raises(services.DomainError) as gone:
            services._credentials(row)
        assert gone.value.code == "provider_not_configured"
        settings.PAYSTACK_SECRET_KEY = PS_KEY
        settings.DEPLOYMENT_MODE = "shared"  # moved to a shared server: never
        with pytest.raises(services.DomainError):
            services._credentials(row)


def test_keys_cannot_be_typed_over_an_account_that_uses_the_servers_key(make_business, settings):
    settings.DEPLOYMENT_MODE = "dedicated"
    settings.PAYSTACK_SECRET_KEY = PS_KEY
    biz = make_business()
    account = _paystack(biz, use_server_key=True).json()
    resp = biz.client.patch(
        f"{ACCOUNTS}/{account['id']}",
        {"credentials": {"secret_key": PS_KEY}, "password": PASSWORD},
        format="json",
    )
    assert resp.status_code == 400 and resp.json()["code"] == "server_key_in_use"


# ---------------------------------------------------------------- the owner is shown a change


def _me(client):
    return client.get("/api/v1/auth/me").json()


def test_a_change_to_the_account_shows_to_the_owner_for_a_week(make_business, monkeypatch):
    from apps.payments import services

    biz = make_business()
    assert _me(biz.client)["payment_account_notice"] is None
    account = connect(biz).json()
    notice = _me(biz.client)["payment_account_notice"]
    assert notice["what"] == "connected" and notice["by_me"] is True
    biz.client.patch(
        f"{ACCOUNTS}/{account['id']}",
        {
            "credentials": {"secret_key": "sk_fake_NEWKEY_9999", "webhook_secret": "whsec_new_000"},
            "password": PASSWORD,
        },
        format="json",
    )
    assert _me(biz.client)["payment_account_notice"]["what"] == "keys_replaced"
    # Only people who can manage the account see it.
    assert _me(biz.add_staff("general_manager"))["payment_account_notice"] is None
    monkeypatch.setattr(services, "NOTICE_DAYS", 0)  # a week later
    assert _me(biz.client)["payment_account_notice"] is None
    shown = str(_me(biz.client))
    assert SECRET not in shown and "sk_fake_NEWKEY_9999" not in shown
