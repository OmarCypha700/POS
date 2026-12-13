"""Step 8.8: deploy/desktop_feed.py, the desktop app's update feed, and its Caddy site.
Squirrel can't run here: builds are made of small stand-in packages with real RELEASES
lines (SHA-1, name, size), which is all the feed and Squirrel's check rely on."""

import hashlib

import pytest

from .test_backup_script import _load

feed = _load("desktop_feed")


def build(folder, version, *, delta=False, previous=None):
    """A Squirrel build folder for `version`; `previous`: a published full Entry the
    build's RELEASES also lists (as a build made with remoteReleases does)."""
    folder.mkdir(parents=True, exist_ok=True)
    lines = []
    if previous:
        lines.append(previous.line())
    for kind in ("full", "delta") if delta else ("full",):
        name = f"AlfaCalixPOS-{version}-{kind}.nupkg"
        data = f"{name} contents".encode()
        (folder / name).write_bytes(data)
        lines.append(f"{hashlib.sha1(data).hexdigest().upper()} {name} {len(data)}")  # noqa: S324
    (folder / "RELEASES").write_text("﻿" + "\n".join(lines), encoding="utf-8")
    (folder / "AlfaCalixPOS-Setup.exe").write_bytes(f"installer {version}".encode())
    return folder


def run(*args):
    printed = []
    code = feed.main(list(args), out=printed.append)
    return code, "\n".join(printed)


@pytest.fixture
def root(tmp_path):
    return tmp_path / "updates"


def test_a_build_goes_to_the_test_channel_with_its_installer(tmp_path, root):
    code, text = run("add", str(build(tmp_path / "b1", "0.8.0")), "--feed", str(root))
    assert code == 0, text
    test = feed.channel_dir(root, "test")
    assert [e.name for e in feed.read_releases(test)] == ["AlfaCalixPOS-0.8.0-full.nupkg"]
    assert (test / "AlfaCalixPOS-Setup.exe").read_bytes() == b"installer 0.8.0"
    assert (test / "AlfaCalixPOS-Setup-0.8.0.exe").exists()
    assert not feed.channel_dir(root, "stable").exists()  # nothing reaches customers yet
    assert run("check", "--feed", str(root)) == (0, "The feed is intact.")


def test_deltas_are_kept_only_when_built_against_the_newest_release(tmp_path, root):
    run("add", str(build(tmp_path / "b1", "0.8.0")), "--feed", str(root))
    published = feed.newest(feed.read_releases(feed.channel_dir(root, "test")))
    code, text = run(
        "add",
        str(build(tmp_path / "b2", "0.8.1", delta=True, previous=published)),
        "--feed",
        str(root),
    )
    assert code == 0, text
    names = [e.name for e in feed.read_releases(feed.channel_dir(root, "test"))]
    assert names[-2:] == ["AlfaCalixPOS-0.8.1-full.nupkg", "AlfaCalixPOS-0.8.1-delta.nupkg"]
    # A delta made against something else would fail on the tills: left out, full kept.
    code, text = run("add", str(build(tmp_path / "b3", "0.8.2", delta=True)), "--feed", str(root))
    assert code == 0 and "Left out AlfaCalixPOS-0.8.2-delta.nupkg" in text
    assert not (feed.channel_dir(root, "test") / "AlfaCalixPOS-0.8.2-delta.nupkg").exists()


@pytest.mark.parametrize(
    ("version", "message"), [("0.8.0", "isn't newer"), ("0.7.9", "isn't newer")]
)
def test_an_old_or_repeated_version_is_refused(tmp_path, root, version, message):
    run("add", str(build(tmp_path / "b1", "0.8.0")), "--feed", str(root))
    before = (feed.channel_dir(root, "test") / "RELEASES").read_text()
    code, text = run("add", str(build(tmp_path / "b2", version)), "--feed", str(root))
    assert code == 1 and message in text and "Nothing was changed" in text
    assert (feed.channel_dir(root, "test") / "RELEASES").read_text() == before


def test_a_damaged_package_is_refused_before_anything_is_copied(tmp_path, root):
    folder = build(tmp_path / "b1", "0.8.0")
    (folder / "AlfaCalixPOS-0.8.0-full.nupkg").write_bytes(b"something else")
    code, text = run("add", str(folder), "--feed", str(root))
    assert code == 1 and "changed or damaged" in text
    assert not root.exists()


def test_promoting_copies_the_tested_release_unchanged_to_stable(tmp_path, root):
    run("add", str(build(tmp_path / "b1", "0.8.0")), "--feed", str(root))
    run("add", str(build(tmp_path / "b2", "0.8.1")), "--feed", str(root))
    code, text = run("promote", "0.8.0", "--feed", str(root))
    assert code == 0, text
    stable = feed.channel_dir(root, "stable")
    test = feed.channel_dir(root, "test")
    assert feed.read_releases(stable) == feed.read_releases(test)[:1]
    # Stable's installer is the promoted version's, not the newest test build's.
    assert (stable / "AlfaCalixPOS-Setup.exe").read_bytes() == b"installer 0.8.0"
    code, text = run("promote", "0.8.0", "--feed", str(root))
    assert code == 1 and "isn't newer than stable" in text
    code, text = run("promote", "0.9.9", "--feed", str(root))
    assert code == 1 and "isn't on the test channel" in text
    assert run("list", "--feed", str(root)) == (0, "test: 0.8.0, 0.8.1\nstable: 0.8.0")


def test_a_dry_run_changes_nothing(tmp_path, root):
    code, text = run("add", str(build(tmp_path / "b1", "0.8.0")), "--feed", str(root), "--dry-run")
    assert code == 0 and "Would copy AlfaCalixPOS-0.8.0-full.nupkg" in text
    assert not root.exists()


def test_check_finds_a_listed_package_that_is_missing_or_changed(tmp_path, root):
    run("add", str(build(tmp_path / "b1", "0.8.0")), "--feed", str(root))
    package = feed.channel_dir(root, "test") / "AlfaCalixPOS-0.8.0-full.nupkg"
    package.write_bytes(b"tampered")
    code, text = run("check", "--feed", str(root))
    assert code == 1 and "test: AlfaCalixPOS-0.8.0-full.nupkg doesn't match" in text
    package.unlink()
    assert "missing" in run("check", "--feed", str(root))[1]


def test_a_strange_releases_file_is_refused(tmp_path, root):
    folder = build(tmp_path / "b1", "0.8.0")
    (folder / "RELEASES").write_text("ABC ../../etc/passwd 12\n", encoding="utf-8")
    code, text = run("add", str(folder), "--feed", str(root))
    assert code == 1 and "not a RELEASES line" in text
