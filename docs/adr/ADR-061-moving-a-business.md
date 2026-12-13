# ADR-061: Moving a business between installations

**Status:** **Accepted** on 9 Dec 2026, with the decisions of doc 25 §8 (D9-1 to D9-7), which the product owner accepted that day. Written in step 9.0 with its findings.
**Builds on:**
- ADR-019 (migration packages) and ADR-046 (devices always belong to a cloud business);
- ADR-039 (row-level security);
- ADR-060 (shared cloud first);
- doc 06 §10–12 and doc 25.

## Problem
- A business must be able to move from one installation to another (PRD §8) with proof that nothing was lost. The first journey is a shop's local server → the shared cloud.
- The package format from step 3.7 already exports, checks, imports and reconciles a whole business, all or nothing. It was built for a business that stops while it moves.
- A real move happens while tills keep selling, and two things were unknown:
  - whether a large business imports quickly enough for an evening window;
  - what happens to sales still waiting on a till when the business's address changes.

## What step 9.0 found

### 1. Browser tills can't carry their waiting sales to a new address (confirmed)
- **The test:** the built web app was served once and opened in the same browser at `http://localhost:3000` and at `http://127.0.0.1:3000`. A waiting sale was saved in a till database at the first address.
- **The result:** at the second address the browser had only an empty device database. The till database and its sale didn't exist there.
- **Why:** browsers keep stored data per address (origin). A browser or PWA till that moves to the cloud's address starts empty, and anything still waiting stays behind at the old address.
- **The desktop app doesn't have this problem.** Its pages always live at `app://acpos/` and only the server behind it changes, so its waiting sales stay with it. (By design; a desktop move is tested in 9.4.)

### 2. The export command failed on PostgreSQL (found and fixed)
- `export_business` (the command a move uses) didn't put the business in scope. With row-level security on PostgreSQL, the sales and stock rows were invisible to it, so the files came out without them.
- The export's own check caught it and refused the package: **no incomplete package could be produced**, but on a hosted server every export from the command line would have failed.
- The owner's "Download my data" button wasn't affected (a signed-in request already has the business in scope).
- **Fixed:** the export now puts the business in scope itself. A test runs the command the way staff would; it failed before the fix on PostgreSQL and passes after it on both databases.
- A failed check now also names which totals differ, which the reconciliation report (9.6) needs anyway.

### 3. Export and import times
See "Measurements" below.

## Decision
1. **Journeys:** local server → shared cloud first, and plan changes on the shared cloud (D9-1).
2. **Shape of a move:** a rehearsal (a full export and import while the source keeps running), then an evening window:
   1. freeze the source;
   2. carry the delta since the rehearsal, with the sales held during the freeze;
   3. reconcile again;
   4. switch.

   The source keeps the business read-only for 30 days (D9-6).
3. **Sales during the window are held by the source and applied once at the destination** (D9-5). That is forced by finding 1: a browser till must be able to send everything before it leaves. Held events keep their idempotency keys, so a sale sent twice counts once.
4. **Tills move only after a person's yes.** The old server answers "moved to <address>" for a moved business only, with the address staff entered.
5. **Hashes never move** (D9-2): the owner gets a one-time first password on the destination.
6. **Money and stock differences stop a move;** other differences need a recorded, approved explanation (D9-4).
7. **Import stays all or nothing** (D9-3), unless the measurements show a large business doesn't fit an evening. The rehearsal carries the bulk; the window carries only the delta.
8. **Staff run moves**, with the owner's written agreement (D9-7).

## Measurements
Run on 11 Dec 2026 on this PC (PostgreSQL 18, one process), by `tests/test_migration_scale.py`. The business was built through the same sync path the tills use, then exported, checked and imported into an empty second database, where it reconciled.

| | 2,000 sales | **50,000 sales** |
|---|---|---|
| Size | 7,001 sale lines, 26,261 rows | **174,681 sale lines, 553,861 rows** (3 branches, 6 tills, 300 products) |
| Export | 5.6 s | **125 s** |
| Package | 2.8 MB | **62.6 MB** |
| Check (`validate_package`) | 0.8 s | **17 s** |
| Import (one transaction) | 10.4 s | **195 s** |
| Peak memory of the process | 201 MB | **1.8 GB after export, 2.1 GB after import** (119 MB after building) |

- **Time fits an evening.** Export, check and import of a business with about 50,000 sales take under 6 minutes, and the delta will be far smaller. **Import stays all or nothing (D9-3); no checkpoints.**
- **Memory is the finding.** Export and import each hold the business in memory: about 2 GB for 550,000 rows. A hosted server with little memory could fail on a large business. 9.1 must look at streaming the export and import in pieces (still one transaction), and 9.7 repeats this measurement.
- **After step 9.1 (records read as a stream, written in batches of 2,000):** the same business, measured again on 11 Dec 2026.

  | | Before | After 9.1 |
  |---|---|---|
  | Export | 125 s | 188 s |
  | Check | 17 s | 68 s |
  | Import (includes its own check) | 195 s | 282 s |
  | Peak memory | 1.8 GB after export, 2.1 GB after import | **163 MB after export, 165 MB after import** |

  Memory is about 13 times lower and no longer grows with the business. The time is about 45% longer, because the totals now read the files in several passes instead of holding them. Export, check and import together take about 9 minutes, which still fits an evening, and the delta will be far smaller.
- **Not measured:** how long PostgreSQL holds locks during the import.
- **Test fix:** the first attempt built the whole business inside one test-wide transaction and slowed to a stall (the row versions of the change counter could not be cleaned up). It now commits as it builds, like a real shop. Building took 101 minutes, so the test stays excluded from the normal run.

## Consequences
- 9.1 reduced the export's and import's memory use (finding above).
- 9.1 added a delta export and totals per branch and day: export format 1.6. A delta carries the records changed after the package it follows, by change number where a record has one and by last-written time otherwise, looking back 10 minutes so a change still being written when that package was cut is not missed. A record seen twice is harmless, because 9.2 matches records by id. Its manifest has `kind: "delta"`, `base` (the package it follows) and the totals of the **whole** business at the snapshot, which the destination must reach after applying it.
- Most records are only ever deactivated. Five kinds can really be deleted (roles, role permissions, role assignments, lines of a draft purchase order, lines of a settlement fetched again), so every delta carries all of them and applying it removes the ones that are gone (step 9.2; 9.1 had missed this).
- A delta is checked for what a part can show (format, checksums, counts, the business). Its links, ledgers, audit trail and totals are checked after it is applied.
- 9.1 must also give the export one consistent snapshot on PostgreSQL (REPEATABLE READ), as `export_package` already notes, so a business that keeps selling during a rehearsal still exports consistently.
- 9.3 changed what a frozen business answers: "held" instead of 423, for events from that business's own registered tills.
- Browser tills need nothing new to keep their data. They must simply have nothing waiting when they leave, which 9.3 ensures.

## Applying a delta and finishing the move (step 9.2)
- `apply_delta` matches records by id: new ones are added, changed ones updated. **Ledger records (stock, customer and supplier ledgers, money, audit) are only ever added;** one that differs from the source stops the apply.
- It is one transaction, and ends with a reconciliation of the whole business: counts of every kind (`whole_counts` in the delta), every total, links, ledgers and the audit trail.
- The destination remembers which packages it applied (`migration.Arrival`). The same delta again changes nothing. It refuses a delta that follows a package never applied here, an older delta after a newer one, and any delta once the business has been used here (its audit trail has moved on).
- User accounts are shared by every business on an installation, so a delta can add people and update this business's own, never anyone else's.
- **Nothing is handed over until `finish_move`,** run once after the last delta: the owner's first password (shown once, never stored or logged), the plan the business ran on at the source (a licence's where the destination has one), this installation's mode, and a frozen business opened again. Until then nobody can sign in, so nothing can be written that would collide with the source. The password is printed to the terminal of whoever runs the command; `host.py manage` passes that output straight through and keeps no log of it. This replaces "made by the import" (doc 25 §5.7): a password given at the rehearsal would have let someone change the business before the move.
- **A first password only lets its owner set their own.** The server refuses everything else until then (`password_change_required`), and the app shows "Choose your password".
- Each command takes `--dry-run`: it does all of it and keeps nothing.

## Freeze and hold (step 9.3)
- **Frozen means read-only.** The permission check refuses every change to a frozen business with 423 `tenant_write_frozen`; only the sync push (which holds) and sign-out are let through. Signing in still works, because a till may need a session to hand over its sales.
- **No change can slip past the freeze.** Each write shares the business's row until its transaction ends; `freeze_business` takes that row for itself, so it waits for them, and anything later sees the business frozen. A push checks again for each event. (On SQLite there is one writer at a time anyway.)
- **Held events have their own table** (`sync.HeldEvent`), not the inbox: in the inbox they would be taken for already applied. Holding writes nothing else.
- **Only a till that says it understands (`accepts_held`) is answered `held`.** Others get 423 and keep their sales, so an older app never reads a new answer as a fault.
- **Applied at `finish_move`, not by `apply_delta`,** so a delta can still be exported and applied again. The reconciliation therefore compares the business as it was frozen; the held events are added on top and counted in the report. A refused one raises a `held_event_rejected` flag for a manager.
- **Holding doesn't end.** A till offline on the evening of the move may arrive days later. Its events are carried by `export_business --held-only` and `apply_held` (only after the move is finished, or the next delta would be refused). Applying by idempotency key makes repeats harmless. After the old copy is deleted, nothing can be recovered from a browser till that never connected.
- **Calling a move off** (`unfreeze_business`) opens the business and applies what was held, in one transaction.
- **Payments at a freeze.** This server stops asking the provider, and answers a provider's notice 503 (not stored). A moved payment account arrives switched off without keys, so the new server can't ask either until the owner enters them again; a payment still waiting after 24 hours expires. Check waiting payments at the provider before a move (runbook, 9.7). An account with no readable keys no longer stops `check_payments` for the other businesses.
- **No new till during a freeze.** The new server wouldn't know it, so what it sent would be lost. Registered tills sign in as usual.
- A till keeps a held sale as "not sent yet" in its own balances and asks about it every few minutes; the answer is then the real result.

## The new address (step 9.4)
- **`mark_moved`** records the new address on the server the business left (`Tenant.moved_to`, never exported). Only a frozen business can be marked; it can't be unfrozen afterwards, or it would have two homes. Running it again corrects the address.
- **The old server still holds** what tills send, and adds `moved_to` to its answer. `/auth/me` carries it too, and the till remembers it, so the notice shows offline.
- **A registered device can still sign in** there, so a till can hand over what it holds. A new device gets 410 `business_moved` with the address. An older app gets 423 as during the freeze, never a new answer it would take for a fault.
- **Nothing goes to the new address by itself.** A browser shows a link, held back while sales are waiting. The desktop app has "Switch server", with its own yes box; it forgets the sign-in only, keeps its identity and its waiting sales, and downloads the catalogue again in full (the old pull position counted the old server's changes).
- **A browser till is a new device at the new address,** so `finish_move` retires the imported browser entries; otherwise they would use up the plan's devices and tills couldn't sign in. Desktop entries stay.

## Removing, going back and changing plans (step 9.5)
- **One way to take a business off an installation** (`apps/migration/removal.py`). The tables are found from the models, not from the package list, so a table added later can't be left behind. People who belong to no other business go too. One transaction.
- **It is refused while this server is the business's home.** It is allowed for the old copy 30 days after `mark_moved` (D9-6), and only if nothing arrived from tills since the last export; and for an import nobody has ever signed in to (a rehearsal, or a move called off).
- **Ledgers stay append-only.** The database lets a delete through only when the transaction names that business **and** the connection owns the tables (the migration role). The runtime role still has no delete on them at all. Chosen over switching the triggers off, which would have stopped every other business on the shared cloud while it ran.
- **Only the database holds a business** (no uploaded files), so removing its rows removes it from the server.
- **The receipt is printed,** not stored: the business's audit trail goes with it. Staff keep it with the owner's written agreement.
- **Going back** is `take_back`: the old copy is replaced, in one transaction, by a full package from the new server, frozen there. Reopening the old copy instead would lose what was sold since, and give the business two homes.
- **A browser till's entry is "retired", not revoked,** so it works again if that browser returns to its old address.
- **A plan change** (`change_plan`) is in the business's own audit log: who asked, which staff member, from and to. Nothing is deleted on the way down.
- **The runbook** is [26-MOVE-RUNBOOK](../26-MOVE-RUNBOOK.md).

## The report (step 9.6)
- **One per package applied,** kept by the new server (`migration.MoveReport`), and given to the old one with `keep_report`, which checks every total against its own books first. It goes when the business's copy is removed, so staff also keep the files.
- **Money is the default.** Only a short list of record kinds and totals counts as "not money"; anything added later stops a move until someone puts it on the list.
- **Explanations name the reason, the staff member, the owner and the date** (D9-4). They are given to the command each time, not stored as a standing permission.
- **What the new plan lacks is a difference too** (a limit already passed, labels or a payment provider in use): `finish_move` asks for each to be explained.
- **Nothing is added to the business's audit log before `finish_move`,** or the next delta couldn't follow it. `business.arrived` names the report.
- **Sales held during the move are added after the check,** so the report says so and counts them.

## Not decided here
- **Backups** made before a removal still hold the business until they age out or are deleted by hand. The shared cloud's backups hold every business, so one can't be cut out of them.
- Shared cloud → dedicated installation, and dedicated server → another server: later (doc 25 §11).
- Self-service moves, and billing for plans.
