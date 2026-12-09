#!/usr/bin/env python
# ruff: noqa: E501  (messages read better on one line)
"""Check an Alfa Calix POS audit export (step 5.4, doc 19 §5.5). Python 3.8 or later, nothing
to install.

    python verify_audit.py audit-export.zip
    python verify_audit.py january.zip february.zip      (also checks they follow on)

Every entry in the audit log carries a fingerprint (a SHA-256 hash) of its own contents and of
the fingerprint of the entry before it, so each entry is chained to everything before it. This
checker recomputes every fingerprint in the export from the first one, starting at the entry
just before the period (the "anchor" in manifest.json), and compares them:

- "Intact: entries N to M" when every one matches;
- "Altered at entry K" for the first entry whose contents no longer match its fingerprint, or
  that does not follow the one before it (removed, added or reordered entries show here too);
- whether audit.csv (the readable copy) is the one made with the export.

What it proves, and what it does not: the entries were not changed after their fingerprints
were made, and none were removed or inserted in between. Someone able to rewrite the whole
file could also rewrite every fingerprint, so compare the last fingerprint (printed below)
with the business's own records: the audit log notes every download with it, and a later
export starts from it. An export from the business's first entry starts at the very
beginning (64 zeros), so it covers the whole history.

The same code runs on the server: `python localserver.py manage verify_audit <zip>`.
"""

import hashlib
import json
import sys
import zipfile

FORMAT = "acpos-audit-export"
GENESIS = "0" * 64
# The fields each fingerprint covers, exactly as the server computes it.
HASHED = (
    "id",
    "tenant_id",
    "seq",
    "occurred_at",
    "action",
    "target_type",
    "target_id",
    "actor_membership_id",
    "device_id",
    "branch_id",
    "approval_request_id",
    "before",
    "after",
    "reason",
    "correlation_id",
)


def fingerprint(prev_hash, entry):
    body = json.dumps({k: entry.get(k) for k in HASHED}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256((prev_hash + body).encode()).hexdigest()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def check(path):
    """Returns (ok, lines, manifest): the verdict, what to print, and the manifest (or None)."""
    lines = []
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as error:
        return False, [f"{path}: not a readable zip file ({error})."], None
    with archive:
        names = set(archive.namelist())
        if not {"manifest.json", "audit.jsonl"} <= names:
            return (
                False,
                [f"{path}: not an audit export (manifest.json or audit.jsonl missing)."],
                None,
            )
        try:
            manifest = json.loads(archive.read("manifest.json"))
        except ValueError:
            return False, [f"{path}: manifest.json cannot be read."], None
        if (
            manifest.get("format") != FORMAT
            or str(manifest.get("format_version", "")).split(".")[0] != "1"
        ):
            return False, [f"{path}: not an audit export this checker knows."], manifest
        ok = True
        business = manifest.get("business", {}).get("name", "?")
        period = manifest.get("period", {})
        lines.append(
            f"{path}: audit log of {business}, {period.get('from', '?')} to {period.get('to', '?')}."
        )

        anchor = manifest.get("anchor") or {}
        prev = anchor.get("hash", "")
        expected = int(anchor.get("seq", 0)) + 1
        first = expected
        count = 0
        altered = None
        for number, raw in enumerate(archive.read("audit.jsonl").decode("utf-8").splitlines(), 1):
            if not raw.strip():
                continue
            try:
                entry = json.loads(raw)
            except ValueError:
                altered = f"line {number} cannot be read"
                break
            seq = entry.get("seq")
            if seq != expected:
                altered = f"entry {expected}: the next entry is {seq} (entries removed, added or reordered)"
                break
            if entry.get("prev_hash") != prev or fingerprint(prev, entry) != entry.get("hash"):
                altered = f"entry {seq}: its contents do not match its fingerprint"
                break
            prev = entry["hash"]
            expected += 1
            count += 1

        if altered:
            ok = False
            lines.append(f"ALTERED at {altered}.")
        elif count == 0:
            lines.append("No entries in this period.")
        else:
            last = first + count - 1
            if (
                count != manifest.get("count")
                or prev != manifest.get("last_hash")
                or last != manifest.get("last_seq")
            ):
                ok = False
                lines.append(
                    "ALTERED: the entries do not end where the manifest says (entries removed from the end?)."
                )
            else:
                lines.append(f"Intact: entries {first} to {last} ({count} entries).")
                lines.append(f"Last fingerprint: {prev}")
        if ok:
            if anchor.get("hash") == GENESIS and int(anchor.get("seq", -1)) == 0:
                lines.append(
                    "Starts at the business's first entry: this is the whole history up to its end."
                )
            else:
                lines.append(
                    f"Follows entry {anchor.get('seq')} (fingerprint {anchor.get('hash')}); "
                    "check that against the export before this one."
                )

        files = manifest.get("files", {})
        if "audit.csv" in names:
            if files.get("audit.csv") != sha256(archive.read("audit.csv")):
                ok = False
                lines.append(
                    "audit.csv was changed after the export: it is not the readable copy of these entries."
                )
            else:
                lines.append("audit.csv is the readable copy made with the export.")
        check_at_export = manifest.get("chain_check", {})
        if check_at_export and not check_at_export.get("intact", True):
            lines.append(
                f"Note: at export, the server found its log altered at entry {check_at_export.get('first_bad_seq')}."
            )
    return ok, lines, manifest


def main(argv=None):
    paths = list(sys.argv[1:] if argv is None else argv)
    if not paths or paths[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    results = [check(p) for p in paths]
    all_ok = True
    for ok, lines, _ in results:
        print("\n".join(lines))
        print()
        all_ok = all_ok and ok
    # Several exports: do they follow on from each other?
    checked = sorted(
        (m for ok, _, m in results if ok and m and m.get("count")), key=lambda m: m["first_seq"]
    )
    for i in range(1, len(checked)):  # (not zip(..., strict=): runs on Python 3.8)
        a, b = checked[i - 1], checked[i]
        if b["first_seq"] == a["last_seq"] + 1:
            if b["anchor"]["hash"] == a["last_hash"]:
                print(
                    f"Linked: entry {b['first_seq']} follows entry {a['last_seq']} of the earlier export."
                )
            else:
                all_ok = False
                print(
                    f"NOT LINKED: entry {b['first_seq']} does not follow entry {a['last_seq']} of the earlier export."
                )
        elif b["first_seq"] > a["last_seq"] + 1:
            print(
                f"Gap: entries {a['last_seq'] + 1} to {b['first_seq'] - 1} are in neither export."
            )
    print("RESULT: intact." if all_ok else "RESULT: NOT intact.")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
