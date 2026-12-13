"""Step 8.6: deploy/backup.py, the VPS's nightly backup, off-server copy, retention and
restore check. Docker, psql and rclone can't run here, so a stand-in plays them: it makes
the files the backup job would make and keeps an in-memory "bucket"."""

import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from .test_deploy_bundle import DEPLOY


def _load(name):
    spec = importlib.util.spec_from_file_location(f"acpos_{name}", DEPLOY / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


backup = _load("backup")
SLUG = "kumasi-mart"


def stem(moment):
    return f"acpos-backup-{moment:%Y%m%d-%H%M%S}-000000"


def names(*moments, parts=backup.PARTS):
    return [f"{stem(m)}.{part}" for m in moments for part in parts]


# ---- Retention and the drill rota (pure) ------------------------------------------------


def test_only_complete_backups_count():
    when = datetime(2026, 12, 8, 2, 15, tzinfo=UTC)
    listing = names(when) + names(when - timedelta(days=1), parts=("dump.sealed",))
    assert backup.backup_times(listing) == {stem(when): when}


def test_retention_keeps_7_daily_4_weekly_and_6_monthly():
    today = datetime(2026, 12, 8, 2, 15, tzinfo=UTC)
    times = {stem(today - timedelta(days=d)): today - timedelta(days=d) for d in range(400)}
    keep = backup.to_keep(times)
    kept = sorted(times[s] for s in keep)
    for d in range(7):  # every night of the last week
        assert stem(today - timedelta(days=d)) in keep
    assert kept[0] == datetime(2026, 7, 31, 2, 15, tzinfo=UTC)  # end of the 6th month back
    assert len(keep) <= 7 + 4 + 6
    # The newest is kept even after a long gap.
    assert backup.to_keep({stem(today): today}) == {stem(today)}


def test_restore_checks_cover_everyone_each_quarter():
    today = datetime(2026, 12, 8, tzinfo=UTC)
    statuses = {f"shop-{i:02d}": {} for i in range(9)}
    checked = {}
    for month in range(3):  # three monthly runs
        moment = today + timedelta(days=30 * month)
        for slug in backup.due(statuses, moment):
            checked.setdefault(slug, moment)
            statuses[slug] = {"last_drill_at": moment.isoformat()}
        if month == 0:
            # Never checked counts as overdue: all nine are due in the first month.
            assert len(checked) == 9
    assert set(checked) == set(statuses)
    # Once all are recent, a month checks the oldest third.
    later = today + timedelta(days=95)
    statuses = {f"shop-{i}": {"last_drill_at": (later - timedelta(days=i * 5)).isoformat()}
                for i in range(9)}  # fmt: skip
    assert backup.due(statuses, later) == ["shop-8", "shop-7", "shop-6"]


# ---- Running it with stand-ins ----------------------------------------------------------


class Stand:
    """The backup job, psql and rclone, faked. `bucket` is the off-server storage."""

    def __init__(self, root, now):
        self.root, self.now = root, now
        self.bucket, self.commands, self.sql = {}, [], []
        self.drill_ok, self.fail = True, ""

    def __call__(self, argv, input=None):
        self.commands.append(argv)
        text = " ".join(argv)
        if self.fail and self.fail in text:
            return 1, "", f"error from {self.fail}"
        if "psql" in argv:
            self.sql.append(input)
            return 0, "", ""
        if "backup_drill" in argv:  # the container job, or systemd-run (ADR-060)
            ok = self.drill_ok
            return (0 if ok else 1), json.dumps({"ok": ok, "problems": [], "seconds": 3.2}), ""
        if (argv[0] == "docker" and argv[-1] == "backup") or "backup_hosted" in argv:
            folder = self.root / "backups" / SLUG / "files" / "new"
            folder.mkdir(parents=True, exist_ok=True)
            for name in names(self.now):
                (folder / name).write_text("sealed")
            info = {"created_at": self.now.isoformat(), "sealed_bytes": 6}
            return 0, json.dumps(info) + "\n", ""
        if argv[:2] == ["rclone", "lsf"]:
            return 0, "\n".join(sorted(self.bucket)), ""
        if argv[:2] == ["rclone", "copyto"]:
            target = argv[3]
            if target.startswith(backup.REMOTE):
                self.bucket[target.rsplit("/", 1)[1]] = True
            else:
                Path(target).parent.mkdir(parents=True, exist_ok=True)
                Path(target).write_text("sealed")
            return 0, "", ""
        if argv[:2] == ["rclone", "deletefile"]:
            self.bucket.pop(argv[2].rsplit("/", 1)[1])
            return 0, "", ""
        if argv[:2] == ["rclone", "purge"]:
            self.bucket.clear()
            return 0, "", ""
        raise AssertionError(f"unexpected command {argv}")


@pytest.fixture(params=["docker", "native"])
def vps(request, tmp_path, monkeypatch):
    """A Docker stack (step 8.6), or the shared cloud installed by host.py (ADR-060)."""
    root = tmp_path / "srv"
    if request.param == "docker":
        (root / "customers" / SLUG).mkdir(parents=True)
        (root / "customers" / SLUG / "compose.yml").write_text("name: x\n")
    else:
        root.mkdir(parents=True)
        (root / "host.json").write_text(json.dumps({"slug": SLUG}))
    (root / "secrets").mkdir()
    (root / "secrets" / "backup-storage.env").write_text(
        (DEPLOY / "backup-storage.env.example").read_text(encoding="utf-8")
    )
    stand = Stand(root, datetime(2026, 12, 8, 2, 15, tzinfo=UTC))
    monkeypatch.setattr(backup.Runner, "call", lambda self, argv, input=None: stand(argv, input))
    monkeypatch.setattr(backup, "_now", lambda: stand.now)
    return stand


def main(stand, *args):
    printed = []
    code = backup.main([*args, "--root", str(stand.root)], out=printed.append)
    return code, "\n".join(printed)


def status(stand):
    return json.loads((stand.root / "backups" / SLUG / "status" / "status.json").read_text())


def test_a_night_backs_up_copies_off_and_records_it(vps):
    code, text = main(vps, "run", SLUG)
    assert code == 0, text
    assert sorted(vps.bucket) == sorted(names(vps.now))
    kept = vps.root / "backups" / SLUG / "files" / "kept"
    assert sorted(p.name for p in kept.iterdir()) == sorted(names(vps.now))
    assert not list((vps.root / "backups" / SLUG / "files" / "new").iterdir())
    recorded = status(vps)
    assert recorded["last_backup_at"] == vps.now.isoformat() and recorded["last_backup_error"] == ""


def test_old_backups_are_pruned_off_the_server_and_here(vps):
    for _ in range(20):
        main(vps, "run", SLUG)
        vps.now += timedelta(days=1)
    times = backup.backup_times(vps.bucket)
    assert len(times) == len(backup.to_keep(times)) < 20
    kept = vps.root / "backups" / SLUG / "files" / "kept"
    assert len(list(kept.iterdir())) == backup.LOCAL_KEEP * len(backup.PARTS)


def test_a_failed_copy_is_recorded_and_the_files_stay_for_next_time(vps):
    vps.fail = "copyto"
    code, text = main(vps, "run", SLUG)
    assert code == 1 and "FAILED" in text
    assert "copyto" in status(vps)["last_backup_error"]
    assert len(list((vps.root / "backups" / SLUG / "files" / "new").iterdir())) == 3


def test_a_restore_check_uses_the_off_server_copy_and_a_scratch_database(vps):
    main(vps, "run", SLUG)
    code, text = main(vps, "drill", SLUG)
    assert code == 0, text
    create, drop = vps.sql
    assert 'CREATE DATABASE "acpos_kumasi_mart_drill" OWNER "kumasi_mart_migrate"' in create
    assert 'DROP DATABASE IF EXISTS "acpos_kumasi_mart_drill"' in drop
    fetched = [
        c for c in vps.commands if c[:2] == ["rclone", "copyto"] and c[2].startswith("acposbk")
    ]
    assert len(fetched) == 2  # the dump and its record, from off the server
    drill = next(c for c in vps.commands if "backup_drill" in c)
    assert any(str(a).endswith("ACPOS_RESTORE_CHECK=1") for a in drill)
    assert not (vps.root / "backups" / SLUG / "files" / "drill").exists()
    assert status(vps)["last_drill_ok"] is True


def test_a_failed_restore_check_is_recorded_and_the_scratch_database_dropped(vps):
    main(vps, "run", SLUG)
    vps.drill_ok = False
    code, text = main(vps, "drill", SLUG)
    assert code == 1 and "FAILED" in text
    assert status(vps)["last_drill_ok"] is False
    assert "DROP DATABASE" in vps.sql[-1]


def test_no_off_server_storage_no_backup(vps):
    (vps.root / "secrets" / "backup-storage.env").unlink()
    code, text = main(vps, "run", SLUG)
    assert code == 1 and "isn't set up" in text
    assert vps.commands == []


def test_a_dry_run_changes_nothing(vps):
    code, text = main(vps, "run", SLUG, "--dry-run")
    assert code == 0 and "Dry run" in text
    assert not (vps.root / "backups").exists() and vps.bucket == {}
    assert all(c[:2] == ["rclone", "lsf"] for c in vps.commands)  # it only looked


def test_purge_needs_the_slug_typed_again(vps):
    main(vps, "run", SLUG)
    code, text = main(vps, "purge", SLUG)
    assert code == 2 and "--confirm kumasi-mart" in text
    code, _ = main(vps, "purge", SLUG, "--confirm", SLUG)
    assert code == 0 and vps.bucket == {}
    assert not (vps.root / "backups" / SLUG).exists()


def test_installed_directly_the_jobs_run_through_systemd_with_the_backup_key(vps):
    if not backup.native_slug(vps.root):
        pytest.skip("the Docker stack is covered above")
    assert backup.customers(vps.root) == [SLUG]
    main(vps, "run", SLUG)
    main(vps, "drill", SLUG)
    job = next(c for c in vps.commands if "backup_hosted" in c)
    assert job[0] == "systemd-run" and "--uid=acpos" in job
    assert any(str(a).endswith("backup.env") for a in job)
    assert any(str(a).startswith("ReadWritePaths=") for a in job)
    drill = next(c for c in vps.commands if "backup_drill" in c)
    assert "--setenv=ACPOS_RESTORE_CHECK=1" in drill
    psql = next(c for c in vps.commands if "psql" in c)
    assert psql[:4] == ["runuser", "-u", "postgres", "--"]
    assert not any(c[0] == "docker" for c in vps.commands)
