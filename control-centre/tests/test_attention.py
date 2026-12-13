"""Step 8.6: backup and restore-check reports at check-in, and what needs a person."""

# The check-in fixtures come from test_licences; pytest passes them in by name.
# ruff: noqa: F811

from datetime import timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone

from cc.licensing import services
from cc.licensing.models import CheckIn

from .test_licences import GOOD, inst, post, token  # noqa: F401 - fixtures

HOSTED = {**GOOD, "drill_age_days": 12.0, "drill_ok": True}


def problems():
    return [problem for _, problem in services.attention()]


def test_a_healthy_dedicated_installation_needs_nothing(token):
    assert post(token, HOSTED).status_code == 200
    stored = CheckIn.objects.get()
    assert stored.drill_age_days == 12.0 and stored.drill_ok is True
    assert problems() == []


@pytest.mark.parametrize(
    "report, problem",
    [
        ({"backup_age_hours": 30.0}, "newest backup is 30 hours old"),
        ({"backup_age_hours": None}, "reports no backup"),
        ({"drill_ok": False}, "its last restore check failed"),
        ({"drill_age_days": 100.0}, "no restore check in the last quarter"),
    ],
)
def test_late_backups_and_failed_or_overdue_checks_are_listed(token, report, problem):
    assert post(token, {**HOSTED, **report}).status_code == 200
    assert problems() == [problem]


def test_an_older_installation_without_the_new_fields_still_checks_in(token):
    assert post(token, GOOD).status_code == 200
    assert problems() == ["no restore check in the last quarter"]


def test_silence_is_listed_too(token, inst):
    assert problems() == ["has never checked in"]
    post(token, HOSTED)
    CheckIn.objects.update(received_at=timezone.now() - timedelta(hours=30))
    assert problems() == ["last checked in 30 hours ago"]
    inst.state = "suspended"
    inst.save()
    assert problems() == ["last checked in 30 hours ago"]  # still running, still watched


def test_the_command_exits_1_when_something_needs_a_person(token, capsys):
    with pytest.raises(SystemExit) as stopped:
        call_command("attention")
    assert stopped.value.code == 1 and "never checked in" in capsys.readouterr().out
    post(token, HOSTED)
    call_command("attention")
    assert "Nothing needs attention" in capsys.readouterr().out
