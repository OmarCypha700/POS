"""Email and SMS through Brevo (doc 30, ADR-065): queued with the change, sent afterwards,
safe when the provider is down, and off when the server has no key."""

from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone

from apps.messaging import brevo, services
from apps.messaging.models import OutboundMessage
from apps.platform_core.context import tenant_context

from .test_payments import connect

pytestmark = pytest.mark.django_db

ON = {
    "BREVO_API_KEY": "xkeysib-test-0000",
    "BREVO_SENDER_EMAIL": "alerts@example.test",
    "BREVO_SMS_SENDER": "AlfaCalix",
}


@pytest.fixture
def brevo_calls(monkeypatch):
    calls = []

    def fake(path, payload):
        calls.append((path, payload))
        return {"messageId": 1234}

    monkeypatch.setattr(brevo, "_post", fake)
    return calls


def _queued(biz):
    with tenant_context(biz.tenant_id):
        return list(OutboundMessage.objects.order_by("channel"))


def test_nothing_is_queued_when_the_server_has_no_key(make_business):
    biz = make_business()
    assert connect(biz).status_code == 201
    assert _queued(biz) == []


@override_settings(**ON)
def test_connecting_the_account_queues_an_email_for_the_owner_and_no_sms_without_a_phone(
    make_business,
):
    biz = make_business()
    assert connect(biz).status_code == 201
    messages = _queued(biz)
    assert [m.channel for m in messages] == ["email"]
    assert messages[0].subject == "Payment account changed"
    assert "was connected" in messages[0].body and "check Payments" in messages[0].body
    assert "xkeysib" not in messages[0].body


@override_settings(**ON)
def test_a_change_to_the_account_queues_again_and_the_same_event_only_once(make_business):
    biz = make_business()
    account = connect(biz).json()
    with tenant_context(biz.tenant_id):
        first = services.notify_people_who_can(
            "payments.account.manage", kind="x", event_id="same", subject="s", text="t"
        )
        second = services.notify_people_who_can(
            "payments.account.manage", kind="x", event_id="same", subject="s", text="t"
        )
    assert first == 1 and second == 0
    resp = biz.client.patch(
        f"/api/v1/payment-accounts/{account['id']}", {"status": "disabled"}, format="json"
    )
    assert resp.status_code == 200
    assert len(_queued(biz)) == 3  # connected, the test one, the change


@override_settings(**ON)
def test_sending_uses_brevos_endpoints_and_marks_the_message_sent(make_business, brevo_calls):
    biz = make_business()
    connect(biz)
    with tenant_context(biz.tenant_id):
        OutboundMessage.objects.create(
            channel="sms",
            kind="x",
            to="+233241234567",
            body="Hello",
            dedupe_key="sms1",
            next_attempt_at=timezone.now(),
        )
    out = StringIO()
    call_command("send_messages", stdout=out)
    assert "sent 2" in out.getvalue()
    paths = sorted(path for path, _ in brevo_calls)
    assert paths == ["/smtp/email", "/transactionalSMS/send"]
    sms = dict(brevo_calls)["/transactionalSMS/send"]
    assert sms == {
        "sender": "AlfaCalix",
        "recipient": "233241234567",
        "content": "Hello",
        "type": "transactional",
    }
    email = dict(brevo_calls)["/smtp/email"]
    assert email["sender"]["email"] == "alerts@example.test" and email["to"][0]["email"]
    assert {m.status for m in _queued(biz)} == {"sent"}
    assert {m.provider_message_id for m in _queued(biz)} == {"1234"}


@override_settings(**ON)
def test_an_unreachable_provider_is_retried_later_and_finally_given_up(make_business, monkeypatch):
    biz = make_business()
    connect(biz)

    def down(path, payload):
        raise brevo.Transient("Could not reach Brevo (URLError)")

    monkeypatch.setattr(brevo, "_post", down)
    now = timezone.now()
    assert services.deliver_due(now=now) == {"sent": 0, "failed": 0, "waiting": 1}
    message = _queued(biz)[0]
    assert message.status == "queued" and message.attempts == 1
    assert message.next_attempt_at > now
    assert services.deliver_due(now=now) == {"sent": 0, "failed": 0, "waiting": 0}  # not due yet
    later = now
    for _ in range(len(services.BACKOFF_MINUTES) - 1):
        later += timedelta(hours=7)
        services.deliver_due(now=later)
    message = _queued(biz)[0]
    assert message.status == "failed" and message.attempts == len(services.BACKOFF_MINUTES)
    assert "Could not reach" in message.error


@override_settings(**ON)
def test_a_refusal_is_final_and_one_failure_does_not_stop_the_rest(make_business, monkeypatch):
    biz = make_business()
    with tenant_context(biz.tenant_id):
        for n, to in enumerate(["bad@example.test", "good@example.test"]):
            OutboundMessage.objects.create(
                channel="email",
                kind="x",
                to=to,
                subject="s",
                body="b",
                dedupe_key=f"k{n}",
                next_attempt_at=timezone.now(),
            )

    def post(path, payload):
        if payload["to"][0]["email"].startswith("bad"):
            raise brevo.Permanent("Brevo answered 400: invalid_parameter")
        return {"messageId": "m1"}

    monkeypatch.setattr(brevo, "_post", post)
    assert services.deliver_due() == {"sent": 1, "failed": 1, "waiting": 0}
    assert services.deliver_due() == {"sent": 0, "failed": 0, "waiting": 0}  # nothing is retried


@override_settings(**ON, MESSAGING_SMS_DAILY_CAP=1)
def test_the_daily_sms_limit_stops_more_from_being_queued(make_business):
    biz = make_business()
    with tenant_context(biz.tenant_id):
        a = services.queue(channel="sms", kind="x", to="+233241111111", body="a", key="a")
        b = services.queue(channel="sms", kind="x", to="+233242222222", body="b", key="b")
    assert a is not None and b is None


@override_settings(**ON)
def test_the_key_never_reaches_the_message_log_or_the_error(make_business, monkeypatch):
    biz = make_business()
    connect(biz)
    monkeypatch.setattr(
        brevo, "_post", lambda p, d: (_ for _ in ()).throw(brevo.Permanent("Brevo answered 401"))
    )
    services.deliver_due()
    for m in _queued(biz):
        assert "xkeysib" not in m.error and "xkeysib" not in m.body


def test_sms_sender_keeps_only_letters_and_digits_up_to_eleven():
    with override_settings(BREVO_SMS_SENDER="Alfa Calix POS-Ghana"):
        assert brevo.sms_sender() == "AlfaCalixPO"


def test_a_failure_while_queuing_never_breaks_the_change(make_business, monkeypatch):
    biz = make_business()
    with override_settings(**ON):
        monkeypatch.setattr(
            services, "queue", lambda **k: (_ for _ in ()).throw(RuntimeError("boom"))
        )
        assert connect(biz).status_code == 201
