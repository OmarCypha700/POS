"""Step 5.4 (doc 19 §5.5, exit criterion 3): the audit export and its checker. An export checks
intact; changing one character in it is reported at the right entry; a period export starts
from the entry just before it, so consecutive exports link up."""

import io
import json
import pathlib
import zipfile

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.audit import verify_audit
from apps.audit.models import AuditEvent
from apps.platform_core.context import tenant_context

pytestmark = pytest.mark.django_db

ROOT = pathlib.Path(__file__).resolve().parents[2]


def export(client, start, end):
    return client.get("/api/v1/audit-events/export", {"from": str(start), "to": str(end)})


def body(resp):
    return b"".join(resp.streaming_content)


def saved(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data)
    return str(path)


def rewritten(data, change):
    """The zip with audit.jsonl's lines passed through `change(lines)`."""
    source = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for item in source.namelist():
            content = source.read(item)
            if item == "audit.jsonl":
                content = ("\n".join(change(content.decode().splitlines())) + "\n").encode()
            target.writestr(item, content)
    return out.getvalue()


def test_an_export_checks_intact_and_its_download_is_logged(make_business, tmp_path, capsys):
    biz = make_business()
    today = timezone.localdate()
    resp = export(biz.client, today, today)
    assert resp.status_code == 200
    assert resp["Content-Type"] == "application/zip"
    data = body(resp)
    archive = zipfile.ZipFile(io.BytesIO(data))
    assert set(archive.namelist()) == {
        "manifest.json",
        "audit.jsonl",
        "audit.csv",
        "verify_audit.py",
    }
    manifest = json.loads(archive.read("manifest.json"))
    assert manifest["anchor"] == {"seq": 0, "hash": "0" * 64}
    assert manifest["first_seq"] == 1 and manifest["count"] == manifest["last_seq"]
    assert manifest["chain_check"] == {"intact": True, "first_bad_seq": None}
    csv_text = archive.read("audit.csv").decode("utf-8-sig")
    assert csv_text.splitlines()[0].startswith("entry,when,who,what")
    assert "added the branch" in csv_text or "set up a device" in csv_text

    path = saved(tmp_path, "today.zip", data)
    assert verify_audit.main([path]) == 0
    out = capsys.readouterr().out
    assert f"Intact: entries 1 to {manifest['last_seq']}" in out
    assert "whole history" in out and "audit.csv is the readable copy" in out

    with tenant_context(biz.tenant_id):
        logged = AuditEvent.objects.filter(action="audit.exported").latest("seq")
    assert logged.after["sha256"] == resp["X-Content-SHA256"]
    assert logged.after["last_hash"] == manifest["last_hash"]
    event = biz.client.get("/api/v1/audit-events?action=audit.exported").json()["results"][0]
    assert event["sentence"].endswith(
        f"downloaded the audit log from {today} to {today} (entries 1 to {manifest['last_seq']})."
    )


def test_one_changed_character_is_reported_at_its_entry(make_business, tmp_path, capsys):
    biz = make_business()
    today = timezone.localdate()
    data = body(export(biz.client, today, today))

    def change_third(lines):
        entry = json.loads(lines[2])
        entry["action"] = entry["action"][:-1] + ("X" if entry["action"][-1] != "X" else "Y")
        lines[2] = json.dumps(entry, sort_keys=True)
        return lines

    assert verify_audit.main([saved(tmp_path, "changed.zip", rewritten(data, change_third))]) == 1
    assert (
        "ALTERED at entry 3: its contents do not match its fingerprint" in capsys.readouterr().out
    )

    # The same change made to the text itself, not through JSON.
    def change_text(lines):
        lines[4] = (
            lines[4]
            .replace('"tenant_id":"', '"tenant_id":"0', 1)
            .replace('"tenant_id": "', '"tenant_id": "0', 1)
        )
        return lines

    assert verify_audit.main([saved(tmp_path, "text.zip", rewritten(data, change_text))]) == 1
    assert "ALTERED at entry 5" in capsys.readouterr().out

    removed = rewritten(data, lambda lines: lines[:3] + lines[4:])
    assert verify_audit.main([saved(tmp_path, "removed.zip", removed)]) == 1
    assert "ALTERED at entry 4: the next entry is 5" in capsys.readouterr().out

    cut = rewritten(data, lambda lines: lines[:-1])
    assert verify_audit.main([saved(tmp_path, "cut.zip", cut)]) == 1
    assert "do not end where the manifest says" in capsys.readouterr().out

    source = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for item in source.namelist():
            content = source.read(item)
            target.writestr(
                item,
                content.replace(b"Main branch", b"Main Branch") if item == "audit.csv" else content,
            )
    assert verify_audit.main([saved(tmp_path, "csv.zip", out.getvalue())]) == 1
    assert "audit.csv was changed after the export" in capsys.readouterr().out


def test_a_period_export_follows_the_entry_before_it(make_business, tmp_path, capsys):
    biz = make_business()
    c = biz.client
    middle = timezone.now()
    c.post("/api/v1/branches", {"code": "B2", "name": "Kumasi"}, format="json")
    c.patch("/api/v1/organisation", {"trading_name": "Ama's Shop"}, format="json")
    first = body(export(c, timezone.localdate(), middle.isoformat()))
    later = body(
        export(c, (middle + timezone.timedelta(microseconds=1)).isoformat(), timezone.localdate())
    )
    a = json.loads(zipfile.ZipFile(io.BytesIO(first)).read("manifest.json"))
    b = json.loads(zipfile.ZipFile(io.BytesIO(later)).read("manifest.json"))
    assert b["first_seq"] == a["last_seq"] + 1
    assert b["anchor"] == {"seq": a["last_seq"], "hash": a["last_hash"]}

    path_b = saved(tmp_path, "later.zip", later)
    assert verify_audit.main([path_b]) == 0
    assert f"Follows entry {a['last_seq']}" in capsys.readouterr().out
    assert verify_audit.main([saved(tmp_path, "first.zip", first), path_b]) == 0
    assert (
        f"Linked: entry {b['first_seq']} follows entry {a['last_seq']}" in capsys.readouterr().out
    )

    # An export whose anchor was changed no longer links.
    source = zipfile.ZipFile(io.BytesIO(later))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for item in source.namelist():
            content = source.read(item)
            if item == "manifest.json":
                manifest = json.loads(content)
                manifest["anchor"]["hash"] = "1" * 64
                content = json.dumps(manifest).encode()
            target.writestr(item, content)
    assert verify_audit.main([saved(tmp_path, "bad-anchor.zip", out.getvalue())]) == 1
    assert "ALTERED at entry" in capsys.readouterr().out


def test_who_may_download_and_for_how_long(make_business):
    biz = make_business()
    today = timezone.localdate()
    assert (
        export(biz.client, today.replace(year=today.year - 2), today).json()["code"]
        == "invalid_value"
    )
    assert biz.client.get("/api/v1/audit-events/export").json()["code"] == "invalid_value"
    assert (
        export(biz.client, today, today.replace(year=today.year - 1)).json()["code"]
        == "invalid_value"
    )
    for template in ("auditor", "accountant", "general_manager"):
        assert export(biz.add_staff(template), today, today).status_code == 200, template
    branch_manager = biz.add_staff("branch_manager", "branch", [biz.branch_id])
    assert export(branch_manager, today, today).status_code == 403
    # A role that may download, given for one branch only: the chain needs the whole business.
    copy = biz.client.post(
        f"/api/v1/roles/{biz.role_id('auditor')}/copy", {"name": "Branch auditor"}, format="json"
    ).json()
    limited = biz.add_staff_with_role(copy["id"], "branch", [biz.branch_id])
    refused = export(limited, today, today)
    assert refused.status_code == 403 and refused.json()["code"] == "whole_business_only"


def test_the_checker_is_given_alike_everywhere(make_business, tmp_path):
    shipped = (ROOT / "tools" / "verify_audit.py").read_bytes()
    assert shipped == (ROOT / "backend" / "apps" / "audit" / "verify_audit.py").read_bytes(), (
        "Copy apps/audit/verify_audit.py to tools/"
    )
    biz = make_business()
    today = timezone.localdate()
    data = body(export(biz.client, today, today))
    assert zipfile.ZipFile(io.BytesIO(data)).read("verify_audit.py") == shipped
    call_command("verify_audit", saved(tmp_path, "ok.zip", data))
    with pytest.raises(CommandError):
        call_command(
            "verify_audit", saved(tmp_path, "bad.zip", rewritten(data, lambda lines: lines[1:]))
        )
