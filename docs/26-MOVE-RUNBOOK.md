# Move runbook

How Alfa Calix staff move a business from one installation to another, change its plan, undo a move and delete the old copy (Phase 9, doc 25). The main journey is **a shop's local server → the shared cloud**.

Every command that changes something has `--dry-run`, except `export_business` (it only writes a file). Run the dry run first.

## 1. Running the commands

**On a local server** (the shop's PC), from the `backend` folder:

```powershell
.\.venv\Scripts\python localserver.py manage list_businesses
```

**On the shared cloud**, as root. Everything after `manage` and its options goes to the command as typed:

```bash
sudo python3 /srv/acpos/current/deploy/host.py manage list_businesses
```

- Packages are read and written in `/srv/acpos/moves` only: a command can't see `/home` or `/tmp`. Always give full paths. Copy a package there with `sudo install -o acpos -g acpos -m 600 FILE /srv/acpos/moves/`. `host.py setup` makes the folder (run it again on a server set up before this step).
- `remove_business` and `take_back` delete ledgers, so they also need `--as-owner`, before the command's name: `host.py manage --as-owner remove_business …`.

In the steps below, **old** is the server the business is leaving and **new** the one it goes to. `ID` is the business's id from `list_businesses`.

**A package holds the business's whole records.** Copy it only over an encrypted connection or an encrypted drive, and delete the copies once the move is finished. It holds no passwords or PINs.

## 2. Before the move (days before)

1. The owner's agreement in writing (D9-7; an email is enough). Keep it with the move's record.
2. The new server runs the same version as the old one, or a newer one.
3. **Update every till.** A till with an older app is refused during the freeze and never hears the new address.
4. Make sure every till has synced, and no record is waiting for attention.
5. Rehearse:

| Where | Command | Check |
|---|---|---|
| Old | `export_business ID rehearsal.zip` | "Exported N records" |
| New | `import_package --dry-run rehearsal.zip --report rehearsal.json` | "it would import and reconcile" |
| New | `import_package rehearsal.zip --report rehearsal.json` | "Imported and reconciled". Nobody can sign in yet |

**The report.** `--report FILE.json` writes the reconciliation report, with a page to print beside it (`FILE.html`). **On the shared cloud give the full path, under `/srv/acpos/moves/`** (for example `--report /srv/acpos/moves/final.json`): a command can't write anywhere else. If a file is ever lost, `move_report ID FILE.json` writes it again. It is written even when the check fails, and says what differs. It holds counts and totals, not the business's records.

**Differences.** Money, stock, records, a broken audit trail or a missing link stop the move; nothing can explain them away. A difference that isn't money (label jobs, approvals, pricing, drawer openings, or something the new plan doesn't include) can go ahead once it is explained and approved (D9-4). Write the explanations in a file, keyed by the name the command printed, and add `--explanations why.json`:

```json
{
  "plan:features.labels": {
    "reason": "The shop no longer prints labels.",
    "staff": "Kwame",
    "owner": "Ama Mensah",
    "owner_approved_on": "2026-12-13"
  }
}
```

The file is asked for again at each step, and may name only differences that step found: `count:` and `total:` at import and delta, `plan:` at `finish_move`.

If it doesn't reconcile, stop: nothing was imported. Fix the cause and rehearse again. To repeat a rehearsal that was imported, remove that copy from the new server first: `remove_business ID --confirm "Business name"` (on the shared cloud with `--as-owner`).

## 3. The move window (an evening)

| # | Where | Command | Check |
|---|---|---|---|
| 1 | — | Tell the owner. Tills send what they have | Pending count 0 on each till |
| 2 | Old | `check_payments` | No payment left waiting. The new server can't ask the provider until the owner enters its keys again |
| 3 | Old | `freeze_business ID` | "is frozen". Tills keep selling; what they send is held |
| 4 | Old | `export_business ID delta.zip --since rehearsal.zip` | A delta |
| 5 | New | `apply_delta delta.zip --report delta.json` | "Applied and reconciled". A difference in money or stock stops the move (D9-4) |
| 6 | New | `finish_move ID --report final.json` | Prints the owner's first password **once**. Hand it to the owner safely. **The owner signs in now,** before step 7: from then on the new copy can't be removed by mistake |
| 6a | Old | `keep_report ID final.json` (copy the file over first) | "matches this server's records". The old server checks every total against its own books |
| 7 | Old | `mark_moved ID https://new-address` | "Tills … are now sent to". From here the old server can't open the business again |
| 8 | Old | `export_business ID held.json --held-only` | What tills sent during the window |
| 9 | New | `apply_held held.json` | Anything refused is listed for the owner to look at |

**To call the move off before step 7:** `unfreeze_business ID` on the old server, and `remove_business` on the new one (allowed until somebody signs in there). After step 7, use §5.

Repeat steps 8 and 9 the next day, for tills that were offline during the window.

## 4. After the switch

- The owner signs in at the new address with the first password, and sets their own. The report is under **Settings → Move report** there, and on the old server from a device registered there before the move (a new device is only told the new address). Keep `final.json` and `final.html` with the move's record.
- The owner sets staff passwords. Managers set their PINs again.
- The owner enters the payment provider's keys again, if used.
- Each **desktop till** shows that the business has moved: a manager chooses **Switch server** and signs in.
- Each **browser till** opens the new address from the link, signs in and chooses its register again. Keep using the old tab until its unsent count is 0.
- Check the last sales are on the new server, once each.

## 5. Going back (within 30 days)

The old server needs an `https` address, or tills can't be sent back to it. Anything done on the new server since the switch is carried back. Don't just reopen the old copy: it lacks those sales, and the business would be in two places.

| # | Where | Command | Check |
|---|---|---|---|
| 1 | Old | `export_business ID held.json --held-only`, then `apply_held` on the new server | Nothing left behind (step 3 refuses otherwise) |
| 2 | New | `freeze_business ID`, then `export_business ID back.zip` | A full package, not a delta |
| 3 | Old | `take_back back.zip --confirm "Business name" --report back.json` | The old copy is replaced, and reconciles. Shared cloud: `--as-owner` |
| 4 | Old | `finish_move ID` | A new first password for the owner. **The owner signs in now,** before step 5 |
| 5 | New | `mark_moved ID https://old-address` | Tills are sent back |

The tills switch back as in §4. The new server's copy is then the old one: delete it after 30 days (§6).

## 6. After 30 days: delete the old copy

1. On the old server: `export_business ID held.json --held-only`, and `apply_held` it on the new one.
2. `remove_business ID --dry-run`, then `remove_business ID --confirm "Business name"`. Shared cloud: `--as-owner`.
3. Keep the printed receipt with the move's record.

It is refused before the 30 days are over, if tills sent something that wasn't exported, or if the business's home is this server. **It can't be undone.**

**A retired local server** still holds the business in its backups. After step 2, delete the backup files (and any copies off the PC), then `localserver.py uninstall`. Ask the owner before deleting backups.

## 7. Changing a plan (shared cloud)

```bash
sudo python3 /srv/acpos/current/deploy/host.py manage change_plan ID business --asked-by "Ama Mensah, owner" --staff "Kwame" --dry-run
```

The dry run lists each limit with what is used, what features turn on or off, and whether tills change their use of shifts. Then run it without `--dry-run`. The change appears in the business's audit log. Open tills pick it up within five minutes, or at once with **Sync now**.

Going down deletes nothing. New branches, tills, staff, devices and products over the new limits are refused, and so is switching an old one back on. Customers added at a till are never refused: they are kept and flagged. Label printing and payments through a provider stop on plans without them; payments already made can still be checked and refunded.

A local server's plan comes from its licence: change the licence in the control centre.
