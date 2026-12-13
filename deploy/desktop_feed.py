"""The desktop app's update feed (step 8.8, ADR-059): static files Squirrel.Windows reads.

    python3 desktop_feed.py add BUILD_DIR --feed ROOT [--dry-run]
    python3 desktop_feed.py promote VERSION --feed ROOT [--dry-run]
    python3 desktop_feed.py check --feed ROOT
    python3 desktop_feed.py list --feed ROOT

ROOT holds desktop/win32/x64/<channel>/: RELEASES, the .nupkg packages and the installer.
On the VPS it is /srv/acpos/updates, served by Caddy as https://<updates domain>/desktop/.

- `add` puts a new build (electron/out/make/squirrel.windows/x64) on the **test** channel:
  every release is tried on your own tills first. It checks each package's size and SHA-1
  against the build's RELEASES and refuses a version that isn't newer than the channel's
  newest. A delta package is kept only if it was built against the channel's newest release
  (the build's RELEASES lists that exact package); otherwise tills take the full package.
- `promote VERSION` copies that tested release, unchanged, from test to **stable**: the full
  package only (stable's previous release may not be the delta's base) and its installer.
- Packages are copied first and RELEASES is replaced last, in one rename: a till never reads
  a RELEASES that names a package not there yet. Nothing already published is changed.
- A bad release is fixed by publishing a newer one that undoes it (ADR-059).

Standard library only, like provision.py and backup.py.
"""

import argparse
import hashlib
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

APP = "AlfaCalixPOS"
SETUP = f"{APP}-Setup.exe"
CHANNELS = ("test", "stable")
PACKAGE = re.compile(rf"^{APP}-(\d+)\.(\d+)\.(\d+)-(full|delta)\.nupkg$")


class FeedError(Exception):
    """Refused: nothing was changed."""


@dataclass(frozen=True)
class Entry:
    sha1: str
    name: str
    size: int

    @property
    def version(self):
        return tuple(int(n) for n in PACKAGE.match(self.name).groups()[:3])

    @property
    def kind(self):
        return PACKAGE.match(self.name).group(4)

    def line(self):
        return f"{self.sha1} {self.name} {self.size}"


def version_text(version):
    return ".".join(str(n) for n in version)


def parse_releases(text, where):
    """RELEASES lines "SHA1 NAME SIZE" (Squirrel may start the file with a BOM)."""
    entries = []
    for number, raw in enumerate(text.lstrip("﻿").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        parts = line.split()
        if (
            len(parts) != 3
            or not re.fullmatch(r"[0-9A-Fa-f]{40}", parts[0])
            or not PACKAGE.match(parts[1])
            or not parts[2].isdigit()
        ):
            raise FeedError(f"{where}, line {number}: not a RELEASES line for {APP}: {line[:80]}")
        entries.append(Entry(parts[0].upper(), parts[1], int(parts[2])))
    return entries


def read_releases(folder):
    path = folder / "RELEASES"
    if not path.exists():
        return []
    return parse_releases(path.read_text(encoding="utf-8"), str(path))


def sha1_of(path):
    digest = hashlib.sha1()  # noqa: S324  Squirrel's RELEASES format names packages by SHA-1
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def verify(folder, entry):
    path = folder / entry.name
    if not path.is_file():
        raise FeedError(f"{entry.name} is listed but missing from {folder}")
    if path.stat().st_size != entry.size or sha1_of(path) != entry.sha1:
        raise FeedError(f"{entry.name} doesn't match its RELEASES line (changed or damaged)")


def channel_dir(root, channel):
    return Path(root) / "desktop" / "win32" / "x64" / channel


def newest(entries, kind="full"):
    full = [e for e in entries if e.kind == kind]
    return max(full, key=lambda e: e.version) if full else None


# ---- Changes, planned then applied -----------------------------------------------------


@dataclass
class Plan:
    folder: Path
    copies: list  # (source, name in folder)
    releases: list  # the channel's RELEASES afterwards
    notes: list


def _copy_into(folder, source, name):
    target = folder / name
    if target.exists():
        if name != SETUP and sha1_of(target) != sha1_of(source):
            raise FeedError(f"{name} is already published with different content: refused")
        if name != SETUP:
            return
    temporary = folder / f".{name}.part"
    shutil.copyfile(source, temporary)
    os.replace(temporary, target)


def apply(plan):
    plan.folder.mkdir(parents=True, exist_ok=True)
    for source, name in plan.copies:
        _copy_into(plan.folder, source, name)
    temporary = plan.folder / ".RELEASES.part"
    temporary.write_text("".join(e.line() + "\n" for e in plan.releases), encoding="utf-8")
    os.replace(temporary, plan.folder / "RELEASES")


def plan_add(build_dir, root):
    build_dir = Path(build_dir)
    built = read_releases(build_dir)
    if not built:
        raise FeedError(f"No RELEASES in {build_dir}: build the installer first (npm run make)")
    version = max(e.version for e in built)
    new = [e for e in built if e.version == version]
    if not any(e.kind == "full" for e in new):
        raise FeedError(f"The build has no full package for {version_text(version)}")
    for entry in new:
        verify(build_dir, entry)

    folder = channel_dir(root, "test")
    feed = read_releases(folder)
    latest = newest(feed)
    if latest and version <= latest.version:
        raise FeedError(
            f"{version_text(version)} isn't newer than the test channel's "
            f"{version_text(latest.version)}: raise the version in electron/package.json"
        )
    notes = []
    keep = [e for e in new if e.kind == "full"]
    for delta in (e for e in new if e.kind == "delta"):
        if latest and latest in built:
            keep.append(delta)
        else:
            notes.append(
                f"Left out {delta.name}: it wasn't built against the test channel's newest "
                "release, so tills take the full package"
            )
    installer = build_dir / SETUP
    if not installer.is_file():
        raise FeedError(f"No {SETUP} in {build_dir}")
    versioned = f"{APP}-Setup-{version_text(version)}.exe"
    copies = [(build_dir / e.name, e.name) for e in keep]
    copies += [(installer, versioned), (installer, SETUP)]
    return Plan(folder, copies, feed + keep, notes)


def plan_promote(version_text_, root):
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version_text_ or "")
    if not match:
        raise FeedError("Give the version as 1.2.3")
    version = tuple(int(n) for n in match.groups())
    test = channel_dir(root, "test")
    entry = next(
        (e for e in read_releases(test) if e.version == version and e.kind == "full"), None
    )
    if entry is None:
        raise FeedError(f"{version_text_} isn't on the test channel: add it there first")
    verify(test, entry)
    installer = test / f"{APP}-Setup-{version_text_}.exe"
    if not installer.is_file():
        raise FeedError(f"{installer.name} is missing from the test channel")
    folder = channel_dir(root, "stable")
    feed = read_releases(folder)
    latest = newest(feed)
    if latest and version <= latest.version:
        raise FeedError(f"{version_text_} isn't newer than stable's {version_text(latest.version)}")
    copies = [(test / entry.name, entry.name), (installer, installer.name), (installer, SETUP)]
    return Plan(folder, copies, [*feed, entry], [])


def check(root):
    """Problems with the published feed: [] when every listed package is there and intact."""
    problems = []
    for channel in CHANNELS:
        folder = channel_dir(root, channel)
        try:
            for entry in read_releases(folder):
                verify(folder, entry)
        except FeedError as error:
            problems.append(f"{channel}: {error}")
    return problems


def listing(root):
    lines = []
    for channel in CHANNELS:
        entries = read_releases(channel_dir(root, channel))
        versions = sorted({e.version for e in entries if e.kind == "full"})
        shown = ", ".join(version_text(v) for v in versions) or "nothing yet"
        lines.append(f"{channel}: {shown}")
    return lines


# ---- Command line ----------------------------------------------------------------------


def main(argv=None, out=print):
    parser = argparse.ArgumentParser(description="The desktop app's update feed (step 8.8).")
    parser.add_argument("action", choices=["add", "promote", "check", "list"])
    parser.add_argument("what", nargs="?", help="add: the build folder; promote: the version")
    parser.add_argument("--feed", required=True, help="the feed's root folder")
    parser.add_argument("--dry-run", action="store_true", help="show what would change")
    args = parser.parse_args(argv)
    try:
        if args.action == "check":
            problems = check(args.feed)
            for problem in problems:
                out(problem)
            out("The feed is intact." if not problems else "The feed has problems.")
            return 1 if problems else 0
        if args.action == "list":
            for line in listing(args.feed):
                out(line)
            return 0
        if not args.what:
            raise FeedError(
                f"{args.action} needs "
                + ("a build folder" if args.action == "add" else "a version")
            )
        plan = (
            plan_add(args.what, args.feed)
            if args.action == "add"
            else plan_promote(args.what, args.feed)
        )
    except FeedError as error:
        out(f"Refused: {error}. Nothing was changed.")
        return 1
    for note in plan.notes:
        out(note)
    for _, name in plan.copies:
        out(f"{'Would copy' if args.dry_run else 'Copy'} {name} -> {plan.folder}")
    if args.dry_run:
        out("Dry run: nothing was changed.")
        return 0
    try:
        apply(plan)
    except FeedError as error:
        out(f"Refused: {error}. RELEASES was not changed.")
        return 1
    out(f"Published. {plan.folder.name} now lists {len(plan.releases)} package(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
