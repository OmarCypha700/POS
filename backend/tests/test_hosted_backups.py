"""Step 8.6 (ADR-056): sealed backups of a hosted installation, the restore check, and what
the check-in reports. deploy/backup.py is tested in test_backup_script.py."""

import json
import os
import secrets
from datetime import timedelta

import jsonschema
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.utils import timezone

from apps.migration import check_in, hosted, sealed

from .test_licences import _schema
from .test_local_server import _shop

KEY = secrets.token_urlsafe(48)


# ---- The sealed format ------------------------------------------------------------------


@pytest.fixture
def small_chunks(monkeypatch):
    monkeypatch.setattr(sealed, "CHUNK", 1000)


def roundtrip(tmp_path, data, key=KEY):
    src, box, out = tmp_path / "plain", tmp_path / "box", tmp_path / "out"
    src.write_bytes(data)
    sealed.seal(src, box, KEY)
    sealed.open_sealed(box, out, key)
    return out.read_bytes()


@pytest.mark.parametrize("size", [0, 1, 999, 1000, 1001, 5500])
def test_sealing_gives_back_exactly_what_went_in(tmp_path, small_chunks, size):
    data = os.urandom(size)
    assert roundtrip(tmp_path, data) == data


def test_the_sealed_file_does_not_contain_the_data(tmp_path, small_chunks):
    src, box = tmp_path / "plain", tmp_path / "box"
    src.write_bytes(b"Kumasi Mart sales 12,345.67 " * 100)
    sealed.seal(src, box, KEY)
    assert b"Kumasi" not in box.read_bytes()
    # Two seals of the same file differ (a new salt each time).
    sealed.seal(src, tmp_path / "box2", KEY)
    assert box.read_bytes() != (tmp_path / "box2").read_bytes()


def _sealed(tmp_path, size=3500):
    src, box = tmp_path / "plain", tmp_path / "box"
    src.write_bytes(os.urandom(size))
    sealed.seal(src, box, KEY)
    return bytearray(box.read_bytes())


RECORD = 1000 + 16 + 5  # one full record: flag, length, ciphertext and tag


@pytest.mark.parametrize(
    "damage, message",
    [
        (lambda b: b.__setitem__(40, b[40] ^ 1), "changed or damaged"),  # a byte flipped
        (lambda b: b.__delitem__(slice(len(b) - 10, None)), "cut short"),  # end cut off
        (lambda b: b.__delitem__(slice(len(b) - 520, None)), "cut short"),  # last record gone
        (lambda b: b.extend(b"more"), "extra data"),
        (lambda b: b.__setitem__(0, ord("X")), "not a sealed backup"),
        # The second record dropped: the third now sits in its place and fails its check.
        (lambda b: b.__delitem__(slice(24 + RECORD, 24 + 2 * RECORD)), "changed or damaged"),
        # A middle record marked as the last one: the file would end early.
        (lambda b: b.__setitem__(24, 1), "changed or damaged"),
    ],
)
def test_any_change_to_a_sealed_backup_is_refused(tmp_path, small_chunks, damage, message):
    data = _sealed(tmp_path)
    damage(data)
    (tmp_path / "box").write_bytes(bytes(data))
    with pytest.raises(sealed.SealError, match=message):
        sealed.open_sealed(tmp_path / "box", tmp_path / "out", KEY)
    assert not (tmp_path / "out").exists()  # nothing half-opened is left behind


def test_the_wrong_key_opens_nothing(tmp_path, small_chunks):
    _sealed(tmp_path)
    with pytest.raises(sealed.SealError, match="Wrong key"):
        sealed.open_sealed(tmp_path / "box", tmp_path / "out", secrets.token_urlsafe(48))
    with pytest.raises(sealed.SealError, match="too short"):
        sealed.open_sealed(tmp_path / "box", tmp_path / "out", "short")


# ---- Backup and restore check on PostgreSQL ---------------------------------------------


def pg_test(test):
    """pg_dump and pg_restore need PostgreSQL, with the policies not forced (as hosted)."""
    for mark in (
        pytest.mark.skipif(connection.vendor != "postgresql", reason="pg_dump needs PostgreSQL"),
        pytest.mark.usefixtures("rls_unforced"),
        pytest.mark.django_db(transaction=True),
        pytest.mark.postgres,
    ):
        test = mark(test)
    return test


@pytest.fixture
def drill_database():
    """An empty scratch database named *_drill, and this test's connection pointed at it
    while `use()` is active (as ACPOS_RESTORE_CHECK=1 does in the backup job)."""
    live = connection.settings_dict["NAME"]
    name = f"{live}_{secrets.token_hex(3)}_drill"
    with connection.cursor() as cursor:
        cursor.execute(f'CREATE DATABASE "{name}"')

    class Use:
        def __enter__(self):
            connection.close()
            connection.settings_dict["NAME"] = name

        def __exit__(self, *exc):
            connection.close()
            connection.settings_dict["NAME"] = live

    yield Use()
    with connection.cursor() as cursor:
        cursor.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _backup(tmp_path, settings, make_business):
    settings.BACKUP_KEY = KEY
    biz, _, _ = _shop(make_business)
    info = hosted.backup(tmp_path)
    stem = tmp_path / info["name"]
    return biz, info, stem


def _only_sealed(tmp_path, settings, make_business):
    _, info, stem = _backup(tmp_path, settings, make_business)
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == sorted(
        [f"{stem.name}.dump.sealed", f"{stem.name}.json.sealed", f"{stem.name}.info.json"]
    )
    described = json.loads((tmp_path / f"{stem.name}.info.json").read_text())
    assert "totals" not in described and described["businesses"] == 1
    assert info["sealed_bytes"] > 0


@pg_test
def test_backup_and_restore_check_match(tmp_path, settings, make_business, drill_database):
    _only_sealed(tmp_path, settings, make_business)
    dump = next(tmp_path.glob("*.dump.sealed"))
    with drill_database:
        result = hosted.drill(dump)
    assert result["ok"] and result["problems"] == [] and result["businesses"] == 1


@pg_test
def test_a_restore_check_notices_totals_that_differ(
    tmp_path, settings, make_business, drill_database
):
    _, _, stem = _backup(tmp_path, settings, make_business)
    # Re-seal the record with one sale fewer than the dump holds.
    meta_box = tmp_path / f"{stem.name}.json.sealed"
    sealed.open_sealed(meta_box, tmp_path / "meta.json", KEY)
    meta = json.loads((tmp_path / "meta.json").read_text())
    tenant = next(iter(meta["totals"]))
    meta["totals"][tenant]["sales"]["count"] -= 1
    (tmp_path / "meta.json").write_text(json.dumps(meta))
    sealed.seal(tmp_path / "meta.json", meta_box, KEY)
    with drill_database:
        result = hosted.drill(tmp_path / f"{stem.name}.dump.sealed")
    assert not result["ok"] and "totals differ" in result["problems"][0]


@pg_test
def test_a_restore_check_never_touches_the_live_database(tmp_path, settings, make_business):
    _, _, stem = _backup(tmp_path, settings, make_business)
    with pytest.raises(hosted.HostedBackupError, match="only on a \\*_drill database"):
        hosted.drill(tmp_path / f"{stem.name}.dump.sealed")
    with pytest.raises(CommandError, match="only on a"):
        call_command("backup_drill", str(tmp_path / f"{stem.name}.dump.sealed"))


def test_without_its_key_nothing_is_backed_up(tmp_path, settings):
    settings.BACKUP_KEY = ""
    with pytest.raises(hosted.HostedBackupError, match="BACKUP_KEY"):
        hosted.backup(tmp_path)
    assert list(tmp_path.iterdir()) == []


# ---- The check-in report ------------------------------------------------------------------


def _status(tmp_path, settings, **values):
    path = tmp_path / "status.json"
    path.write_text(json.dumps(values))
    settings.BACKUP_STATUS_FILE = str(path)


@pytest.mark.django_db
def test_the_check_in_reports_the_vps_backup_and_restore_check(tmp_path, settings):
    now = timezone.now()
    _status(
        tmp_path,
        settings,
        last_backup_at=(now - timedelta(hours=5)).isoformat(),
        last_drill_at=(now - timedelta(days=10)).isoformat(),
        last_drill_ok=True,
    )
    data = check_in.payload()
    jsonschema.validate(data, _schema())
    assert 4.9 <= data["backup_age_hours"] <= 5.1
    assert 9.9 <= data["drill_age_days"] <= 10.1 and data["drill_ok"] is True
    assert data["health"] == "ok"


@pytest.mark.django_db
def test_a_failed_restore_check_or_a_missing_report_is_not_ok(tmp_path, settings):
    now = timezone.now().isoformat()
    _status(tmp_path, settings, last_backup_at=now, last_drill_at=now, last_drill_ok=False)
    assert check_in.payload()["health"] == "degraded"
    _status(tmp_path, settings)  # nothing reported yet
    data = check_in.payload()
    jsonschema.validate(data, _schema())
    assert data["backup_age_hours"] is None and "drill_ok" not in data
    settings.BACKUP_STATUS_FILE = str(tmp_path / "missing.json")
    assert check_in.payload()["backup_age_hours"] is None
