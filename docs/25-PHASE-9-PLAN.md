# 25 — Phase 9 Plan: Moving a Business and Changing Plans

**Date:** 9 December 2026
**Status:** Accepted by the product owner on 9 December 2026, with the defaults in §8. Progress in §12.
**Builds on:**
- Roadmap Phase 9 (doc 03).
- PRD §8 (data migration and customer growth) and §12 (success measures).
- Doc 06:
  - §10: the package format;
  - §11: import, reconciliation and cutover;
  - §12: migration paths.
- ADR-019 (migration packages), ADR-046 (devices always belong to a cloud business), ADR-060 (shared cloud first, without Docker for now).
- Step 3.7 (export, import and reconcile) and steps 4B (the local server) and 8.6 (backups).

## 1. Goal

**A business can move from one installation to another with proof that nothing was lost, and change plans without moving.** Moving is a normal product journey, not a support script (PRD §8).

> A pharmacy in Tema has run on a local server in its back office for a year, with three tills. It wants to move to the Alfa Calix cloud.
>
> 1. Alfa Calix staff rehearse the move a week before: they export the business, import it into the cloud and read the reconciliation report. Every sale, payment, stock count and customer balance matches.
> 2. On the evening of the move, the local server stops taking changes. The tills keep selling offline.
> 3. The last changes are carried over and checked again.
> 4. Each till shows "This business has moved". The desktop tills switch over after the manager confirms; the browser tills open the new address.
> 5. The sales made during the move arrive once each.
> 6. The local server stays read-only for 30 days with the report, then is retired.
>
> Separately, a shop on the free Mobile POS plan upgrades to Business POS. It stays where it is; its plan changes, and new features open.

## 2. Where things stand

- **Phase 8:** everything that can be built here is done. The rest waits for the staging server (ADR-060).
- **Still open with you:** the Phase 3 usability sessions and phone checks, the Phase 7 hardware session, and the step 8.8 update test.
- **Phase 9 can be built and tested on this PC.** Two PostgreSQL databases and two server processes stand in for "before" and "after". A real-server rehearsal comes later, on staging.

## 3. What exists already

| Area | Today | Missing for Phase 9 |
|---|---|---|
| Package | Export format 1.5 (zip of JSON lines, checksums, counts and business totals), `export_business`, `validate_package` | A **delta** export (only what changed since the rehearsal). Totals per branch and per day |
| Import | `import_package`: all or nothing, into an installation that doesn't have the business yet; then reconciles counts, totals and the audit trail | Importing a delta onto an imported business. Re-runs that create no duplicates. Measured on a large business |
| Reconciliation | Counts, totals and the audit chain must match, or nothing is imported | A **report** an owner can read and keep. Recorded, approved explanations for differences that aren't money |
| Write freeze | A business can be `write_frozen`. Tills then get 423, keep their sales and retry every minute | Holding the sales that arrive during the freeze and handing them to the new server. Telling tills where the business went |
| Tills | Browser and PWA tills keep unsent sales in their browser's storage. The desktop app keeps them in `app://acpos`, which stays the same whichever server it uses | **A browser keeps data per web address**, so a browser till that simply opened the new address would leave its unsent sales behind on the old one (§5.4) |
| People | Passwords, PINs and recovery codes never leave in a package: people set new ones | A way for the owner to get back in on the new server (D9-2) |
| Plans | The shared cloud reads each business's plan from its database. A local server's plan comes from its licence | A recorded **plan change** on the shared cloud, up or down, that deletes nothing |
| Backups | Sealed nightly backups with restore checks (8.6) | Not a moving tool: a backup restores a whole installation, while a move takes one business |

## 4. Scope

| In | Out (later, or only if you say so) |
|---|---|
| **Local server → shared cloud**, the main journey now (ADR-060) | Shared cloud → dedicated installation: the same package and cutover, rehearsed when dedicated installations return |
| A move between any two installations running the same version, rehearsed here with two installations | Moving between installations on different versions (the destination must be the same version or newer; a newer one upgrades the data on import) |
| Delta export and import, held sales during the freeze, the "moved" answer to tills | Dedicated server → another server (a whole-database move, doc 06 §12): needs real servers |
| The reconciliation report (on screen and as a file), with recorded explanations | A self-service "move my business" button for owners. Moves are run by Alfa Calix staff with the owner |
| Plan changes on the shared cloud, recorded in the business's audit log | Billing for plans (Phase 11 or later) |
| Measuring export and import on a large synthetic business | Hybrid mode, where a local server keeps running beside the cloud (Phase 10) |
| Tills: a clear "moved" message; the desktop app switches after a person's yes; browser tills open the new address | Moving a till silently, without a person seeing it |

Devices joining the cloud are not a migration: a device always belongs to a cloud business (ADR-046) and simply syncs.

## 5. Design

### 5.1 Where a business can move, and in what order

| Journey | When | How |
|---|---|---|
| Free Mobile POS → a paid plan (or back) | Phase 9 | Plan change on the shared cloud. No data moves (§5.6) |
| Local server → shared cloud | Phase 9 | Rehearsal, freeze, delta, switch (§5.2–5.5) |
| One installation → another of the same kind | Phase 9, rehearsed here | The same steps |
| Shared cloud → dedicated installation | When dedicated returns | The same steps, into an installation set up by `provision.py` |
| Dedicated server → another server | With staging | Whole-database move (doc 06 §12) |

### 5.2 The move, step by step

1. **Rehearsal (days before).** Export the business from the source and import it into the destination. Read the report. The source keeps running. If anything doesn't match, the problem is fixed and the rehearsal repeated.
2. **The move window (an evening).**
   1. The owner is told. Tills are asked to send what they have.
   2. The business is frozen on the source: no new changes are applied there.
   3. The delta: everything that changed since the rehearsal's export, plus the sales held during the freeze (§5.3), is exported and imported.
   4. Final reconciliation of the whole business.
   5. The source answers every till with "moved to <address>" (§5.4). The destination becomes the business's home.
3. **Afterwards.** The source keeps the business read-only for 30 days (D9-6), with the report, then deletes it.

Each step is a command with a dry run, run by staff on the shared cloud's server and the source, in the same style as `host.py`. A runbook lists them in order.

### 5.3 Sales made during the move

- Today, a frozen business answers 423 and the till keeps the sale. **That works for the desktop app**, whose data stays when it changes server. **It doesn't for browser tills**, whose data belongs to the old address (§5.4).
- **Proposed (D9-5):** during the freeze, the source **holds** the events tills send: stored as they arrived, not applied, and answered "received". The held events travel in the final delta, and the destination applies them through the ordinary sync path, keyed as always by their idempotency keys. A sale that a till sends twice, or that arrives both held and directly, counts once.
- The till then empties its queue during the window, whatever kind of till it is.
- **As built (9.3):** the answer is `held`. `finish_move` applies the held events, after the last reconciliation. What arrives later still is carried in a small file (`export_business --held-only`, then `apply_held`).

### 5.4 Tills find the new address

- **The browser problem:** a browser keeps a site's stored data by its address. A browser till on `https://pharmacy-server.local` can't read what it saved there once it opens `https://pos.example.com`. So a browser till must have **nothing waiting** before it goes (§5.3 makes sure of that), and it simply signs in at the new address.
- **The "moved" answer:** after the switch, the source answers sync and sign-in with `business_moved` and the new address. It is signed with the source's own HTTPS (the tills already trust it), and it is only ever an address of the same business's new home, which staff enter in the move command.
- **What the tills do:**
  - **Browser and PWA tills** show "This business has moved to pos.example.com" with a button that opens it. No automatic redirect.
  - **Desktop tills** show the same, and the desktop app offers "Switch server". After a person's yes it switches (as **Change server** does today), keeping the sales it holds. A local server's pinned certificate isn't carried over: the cloud uses a public certificate.
  - Everyone signs in again on the new server. Sessions and device tokens never move.
- **As built (9.4):** the old server does not refuse sync. It goes on answering `held` and adds `moved_to`; a registered device can still sign in, to hand over what it holds. Only a new device gets `business_moved`.

### 5.5 Proof: the reconciliation report

- **Checks:** counts of every kind of record; totals per business, **per branch and per day**:
  - sales, discounts, tax and net;
  - returns and refunds;
  - payments by method and status;
  - cash movements and shift differences;
  - expenses;
  - customer and supplier balances;
  - stock on hand per item and branch.

  Also: no record pointing at a missing one, and the audit trail intact.
- **The rule:** a move passes only when everything matches. **Money and stock differences are never "explained away"**: they stop the move. A difference that isn't money (D9-4), for example a feature the destination doesn't have, must be explained, and that explanation recorded, with who approved it.
- **The report:** a page for the owner and staff, and a file (JSON, plus a printable page) kept on both sides. It names the package, its checksums, both versions, the counts and the totals. It doesn't contain the business's records themselves.

### 5.6 Changing plans on the shared cloud

- A plan change is a recorded event in the business's own audit log: who asked, which staff member did it, from which plan to which. It runs as a management command on the shared cloud's server (`host.py manage change_plan …`), for now by staff (no billing yet).
- **Up:** the new plan's limits and features apply at once. Tills pick it up on their next sync.
- **Down:** **nothing is deleted.** Records above the new limits stay and can be read, sold and exported. Only adding new ones is blocked until the business is within its limits. 9.5 checks this against every limit the plans have.
- The free plan's limits stay as they are. Plan prices are not part of this.

### 5.7 People on the new server

- Password, PIN and recovery-code hashes never leave a server, and this plan keeps that rule (D9-2).
- **The owner** gets back in with a one-time first password, made when the move is finished after the last delta (`finish_move`; changed in 9.2 from "made by the import"), shown once to the staff member running the move and passed on as in step 8.5. They must change it at first sign-in.
- **The owner then sets new passwords** for their staff from the Staff page, and managers set their PINs again.
- The report reminds them, and the move's runbook includes it.

### 5.8 Large businesses

- Import today is one transaction: all or nothing. That's the safest shape, and it stays unless measurement says otherwise (D9-3).
- **9.0 measures it on a large synthetic business:** two years of a busy shop with several branches, hundreds of thousands of sale lines. It records:
  - the package size;
  - export and import time;
  - memory use;
  - the time PostgreSQL holds locks.
- If the import is too slow for an evening window, the import is split into checkpointed batches (doc 06 §11). The delta keeps the window short in any case: the bulk was moved at the rehearsal.

### 5.9 Security

- Moves are run by Alfa Calix staff on the servers, with the owner's agreement. There's no move button in the app.
- **What never leaves in a package:**
  - password, PIN and recovery-code hashes;
  - provider keys (a moved payment account arrives switched off, as in export 1.4);
  - sessions and device tokens.
- **Held events** are stored only for the frozen business, and only from its own registered tills.
- **The "moved" answer** is given only for a business that was moved, with the address staff entered. Tills never follow it without a person.
- **Tests:** new endpoints join the isolation and escalation tests. The move commands are tested with dry runs, as the deploy scripts were.

## 6. Increments

| Step | What | Where it is tested |
|---|---|---|
| **9.0** | **Checks:** measure export and import on a large synthetic business (§5.8); confirm the browser-storage problem with two addresses in the browser; ADR-061 (moving a business) | Here |
| **9.1** | Delta export (by change number) and totals per branch and day. Export format 1.6 | Here |
| **9.2** | Importing a delta onto an imported business, safe to re-run. The owner's first password. The plan on arrival | Here (SQLite and PostgreSQL) |
| **9.3** | Freeze and hold: events held during the freeze, carried in the final delta, applied once at the destination | Here |
| **9.4** | Tills: the "moved" answer, the notice in the app, the desktop app's "Switch server" after a yes | Here, with two local installations, a browser till and the desktop app in development |
| **9.5** | Journeys and plans: local server → shared cloud commands and runbook; plan changes up and down; the source read-only for 30 days | Here |
| **9.6** | The reconciliation report page and file. Explanations for non-money differences | Here |
| **9.7** | Rehearsal and exit review: a full move between two installations here, with tills selling during the window; isolation and escalation tests; demo script section; data export check | Here. The real-server rehearsal waits for staging |

## 7. Exit criteria

1. A business exported and imported into an empty installation reconciles on counts, totals per branch and day, links and the audit trail. Importing it again creates no duplicates.
2. A move rehearsed here, with tills selling during the window, lost and duplicated no sale, and the final reconciliation passed.
3. After the move, every till, browser and desktop, showed the "moved" notice and reached the new server only after a person chose to. A browser till had nothing left behind at the old address.
4. The source kept the business read-only, with the report, and refuses new changes.
5. A plan change up and down was recorded in the business's audit log. Going down deleted nothing and blocked only new additions over the limit.
6. The owner can read the report: what was moved, the totals on both sides, and that they match.
7. The large-business measurement is recorded, and the import fits an evening window, or checkpoints were added (D9-3).
8. No password, PIN or recovery-code hash, provider key, session or device token is in any package. The new endpoints pass the isolation and escalation tests.

## 8. Decisions — accepted 9 December 2026 (the proposed defaults)

| # | Question | Proposed default | Why |
|---|---|---|---|
| D9-1 | Which journeys first | **Local server → shared cloud, and plan changes on the shared cloud.** Shared → dedicated waits until dedicated installations return | They match ADR-060: the cloud is where businesses go now |
| D9-2 | Passwords after a move | **Hashes never leave.** The owner gets a one-time first password; the owner resets staff passwords; managers set PINs again | Password hashes are the most sensitive thing a server holds. The cost is a few minutes for the owner |
| D9-3 | Import of a large business | **All or nothing, as today**, unless 9.0 shows it is too slow, then checkpoints | Simpler and safer. The rehearsal moves the bulk; the evening move carries only the delta |
| D9-4 | Differences in a reconciliation | **Money and stock differences stop the move. Other differences need a recorded explanation**, approved by an Alfa Calix staff member and the owner | No move should pass with money unaccounted for |
| D9-5 | Sales during the move | **Held on the source and applied once at the destination** (§5.3) | Browser tills can't carry their queue to a new address |
| D9-6 | How long the source keeps a moved business | **30 days, read-only, with the report**, then deleted | Long enough to check and undo a mistake. As doc 06 §11.2 |
| D9-7 | Who runs a move | **Alfa Calix staff, with the owner's agreement in writing** (an email is enough). No self-service yet | Moves are rare and must go right. Self-service can come later |

## 9. Risks

| Risk | Mitigation |
|---|---|
| Sales left behind in a browser at the old address | Held events (D9-5). The "moved" notice is shown only once the queue is empty or the server holds it. Tested with two addresses |
| A large business takes too long to import | Measured first (9.0). Rehearsal moves the bulk. Checkpoints if needed (D9-3) |
| Source and destination on different versions | The package records both. A destination older than the source refuses. A newer one upgrades the data on import. The real move uses the same version on both |
| A mistake during the window | Dry runs, a runbook in order, the rehearsal, and a source that stays read-only for 30 days |
| Owners locked out after the move | The one-time first password and the runbook step (D9-2) |
| A false "moved" answer sending tills elsewhere | Only for a moved business, only to the address staff entered, and never followed without a person |
| Claiming more than was tested | Moves are rehearsed here first; nothing is promised about real-server moves before the staging rehearsal |

## 10. What I need from you

1. **Accept this plan**, or change any default in §8.
2. **For 9.7, optional:** a short session where you watch a rehearsed move on this PC and read the report as an owner would.
3. **Later, with staging:** a real-server rehearsal of local server → shared cloud.

## 11. Carried forward (not in Phase 9 unless you say so)

- **Shared → dedicated moves:** when dedicated installations return (ADR-060).
- **Dedicated server → another server:** with staging.
- **Hybrid mode** (a local server beside the cloud): Phase 10.
- **Self-service moves and plan billing:** later.
- **Still yours from earlier phases:** the Phase 3 usability sessions and phone checks, the Phase 7 hardware session, the step 8.8 update test, the staging server.

## 12. Progress

- **9 Dec 2026:** plan accepted with the defaults in §8. Next: step 9.0 (measure export and import on a large synthetic business; confirm the browser-storage problem; ADR-061).
- **11 Dec 2026, step 9.0 done:**
  - Browser tills can't carry waiting sales to a new address (confirmed with two addresses in one browser).
  - `export_business` returned incomplete files on PostgreSQL because it didn't set the business in scope. The export's own check refused them. Fixed, with a test.
  - **Measured:** a business with 50,000 sales (174,681 sale lines, 553,861 rows) exports in 125 s (62.6 MB), checks in 17 s and imports in 195 s, and reconciles. That fits an evening, so **import stays all or nothing (D9-3)**.
  - **Memory is the finding:** the process peaks at about 2 GB. 9.1 reduces it. Lock times weren't measured.
  - ADR-061 has the figures.
  - Next: step 9.1 (delta export, totals per branch and day, format 1.6, lower memory).
- **11 Dec 2026, step 9.1 done:**
  - **Delta export:** `export_business … --since PACKAGE` carries only what changed after that package, looking back 10 minutes. It holds the totals of the whole business at the snapshot, for the destination to reach (9.2). It can't carry deletions; reconciliation catches any.
  - **Totals per branch and day** (sales, discounts, tenders, returns, refunds, expenses, cash, shift differences). A mismatch names the differing entries. Format 1.6; 1.0 to 1.5 still import.
  - **One snapshot** on PostgreSQL (REPEATABLE READ).
  - **Memory:** records are read as a stream and imported in batches (still one transaction). The 50,000-sale business now peaks at 165 MB instead of 2.1 GB. Export, check and import take about 9 minutes in all.
  - The full backend suite passes on SQLite; the export and delta tests pass on PostgreSQL. Ruff, migrations and import layering are clean. New tests are in `tests/test_delta_export.py`.
  - Next: step 9.2 (apply a delta onto an imported business, safe to re-run; the owner's first password; the plan on arrival).
- **12 Dec 2026, step 9.2 done:**
  - **`apply_delta`** brings an imported business up to the source and reconciles the whole of it. Safe to run again. Ledger records are only added. It refuses a delta that is out of order, follows a package never applied here, or meets a business already used here.
  - **Found in 9.1 and fixed:** five kinds of record can really be deleted (roles, role permissions, role assignments, draft purchase order lines, settlement lines). A delta now carries all of them.
  - **`finish_move`** (after the last delta) gives the owner a first password, sets the plan and this installation's mode, and opens the business. Changed from §5.7: the password comes from this step, not from the import.
  - **The first password only lets the owner choose their own** (server refusal, and a "Choose your password" screen).
  - Still open: an imported business can't be removed, so a rehearsal can't be imported twice (9.5 or 9.7).
  - Next: step 9.3 (freeze and hold).
- **13 Dec 2026, step 9.3 done:**
  - **`freeze_business`** makes the business read-only: every change in the app is refused (`tenant_write_frozen`), except a till handing over its sales and signing out. It waits for changes already under way, so the final export has everything.
  - **What tills send while frozen is held,** not applied, and answered `held`. It travels in the final delta. An older app is told to keep its sales, as before.
  - **The held events are applied once,** by `finish_move` at the new server, or by `unfreeze_business` here if the move is called off. One that can't be applied is listed for a manager.
  - **Late ones** (a till offline that evening): `export_business --held-only` on the old server, `apply_held` on the new one. Safe to repeat.
  - `finish_move` now refuses unless the last package came from a frozen business.
  - No new till can be registered while frozen: the new server wouldn't know it. Asking about a payment changes nothing.
  - **Found and fixed:** a moved payment account (no keys yet) would have stopped `check_payments` for every business.
  - **The till** no longer counts a held sale as waiting. It asks again every few minutes, and records the result when there is one.
  - Payment providers get 503 while frozen, so they send their notice again. `check_payments` skips the business.
  - **For the runbook (9.7):** update tills before the move, and run `export_business --held-only` again before the old copy is deleted.
  - Next: step 9.4 (tills find the new address).
- **13 Dec 2026, step 9.4 done:**
  - **`mark_moved TENANT https://…`** on the old server, after the freeze. It then tells tills the new address, and goes on holding what they send. A moved business can't be unfrozen there.
  - **Browser tills** show "This business has moved to …" with a link, held back while anything is waiting. A new device signing in at the old address is given the new one.
  - **The desktop app** shows the same with **Switch server**. After a yes it keeps its identity and waiting sales, sends them to the new server and downloads the catalogue again.
  - **Found and fixed:** a browser till counts as a new device at the new address, so its old entry would have used up a plan's device places. `finish_move` now retires browser entries.
  - **Tried here** with two local servers: a browser till, and the desktop app in development (its yes box was answered by the test, and it was restarted by hand). Sales made during the freeze and while the old server was off arrived once each.
  - **For the runbook (9.7):** an older app is never told about the move; update tills first. Browser tills choose their register again at the new address.
  - Still open: undoing a switch during the 30 days (9.5).
  - Next: step 9.5 (journeys and plans).
- **13 Dec 2026, step 9.5 done:**
  - **The runbook** is [26-MOVE-RUNBOOK](26-MOVE-RUNBOOK.md): rehearse, move, go back, delete after 30 days, change a plan.
  - **`remove_business`** deletes the old copy 30 days after the move, or an import nobody has signed in to. This settles repeating a rehearsal.
  - **`take_back`** undoes a move: the old copy is replaced by the new server's full package, so sales made since are kept.
  - **`change_plan`** changes a plan up or down, with a dry run, recorded in the business's audit log. Every limit is tested. **Differs from §5.6:** a customer over the limit is still accepted and flagged, as since Phase 3.
  - **Found and fixed:** `host.py manage` kept `--dry-run` for itself, so a dry run would have run for real. A suspended person could be switched back on past the staff limit. On the shared cloud, move commands could not read or write a package, or delete ledgers: there is now a `moves` folder and `--as-owner`.
  - **Tried here:** a move, going back and deleting, with the real commands on two throwaway databases, SQLite and then PostgreSQL with the local server's settings. Tills were not in those runs, and a browser till returning to its old address after going back is untried (9.7).
  - **Not tried:** `host.py` on a real server (waits for staging).
  - Next: step 9.6 (the reconciliation report).
- **13 Dec 2026, step 9.6 done:**
  - **The report:** `--report` on `import_package`, `apply_delta`, `finish_move` and `take_back` writes a JSON file and a printable page. The owner sees it under **Settings → Move report** (same permission as downloading the data), and can print or download it. `move_report` writes it again.
  - **The old server's copy:** `keep_report` checks its totals against the old server's own records before keeping it.
  - **Explanations** (D9-4): `--explanations`, with the reason, the staff member, the owner and the date. Money and stock differences can't be explained.
  - **Differs from §5.5:** there is no tax line, because sales record no tax. Payments by status are compared for the whole business, not per branch and day.
  - **Tried here:** a move with reports between two throwaway installations; the page in the browser on the new server and the frozen old one, and at phone width. The printed output was not looked at.
  - **On the old server** the report opens from a device registered there before the move (a new device is sent to the new address), and staff can write it with `move_report`.
  - Next: step 9.7 (rehearsal and exit review).
- **13 Dec 2026, step 9.7 done: rehearsal and exit review.**

### Rehearsal

Two installations on this PC, each on its own PostgreSQL database: the old one with the local server's settings, the new one as a shared cloud (demo settings). Four tills took part: a browser till, the desktop app in development and a scripted till selling every 3 seconds sold through the move; a second scripted till made 3 sales offline during the window and sent them to the old address afterwards. The scripted till's "person chose to switch" was a flag file.

Sales were made before the rehearsal export, between it and the freeze, during the freeze, after the new address was given but before switching, and after switching. One sale was sent twice. The last `--held-only` / `apply_held` ran after the tills had sold on the new server.

**Result:** 294 sales made, 294 on the new server, the same receipt numbers, each once. All held events accepted. Then the business was taken back to the old server, the browser till returned to its old address and sold twice more: 296 made, 296 there, each once.

The first run did not count: 14 held sales were refused. The scripted till numbered its events from 1,000, which filled the server's list of missing numbers (finding 1). It was rerun from empty databases with every till numbering from 1.

### Exit criteria (§7)

| # | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | Reconciles on an empty installation; importing again creates no duplicates | Met | Rehearsal import and delta reconciled; `test_delta_apply.py` (re-runs change nothing) |
| 2 | A rehearsed move with tills selling lost and duplicated no sale; final reconciliation passed | Met | Rehearsal above; `final.json` passed with no differences, audit trail intact |
| 3 | Every till showed the notice and moved only after a person chose; a browser till left nothing behind | Met | Browser till: notice and link at the old address, nothing unsent (3 confirmed, 3 held by the server) before opening the new one. Desktop: its yes box ("Switch server / Not now") was answered by the test, and it was restarted by hand |
| 4 | The source kept the business read-only, with the report, and refuses changes | Met | On the old server: adding a product or a branch answered 423 `tenant_write_frozen`; the report opened; a new device got 410 `business_moved` |
| 5 | Plan changes up and down recorded; going down deleted nothing | Met (step 9.5) | `test_plan_changes.py`. As noted in 9.5, a customer over the limit is kept and flagged, not refused |
| 6 | The owner can read the report | Met (step 9.6) | The page on both servers and the printable file, viewed in a browser. Not printed on paper |
| 7 | The large-business measurement is recorded and fits an evening | Met (steps 9.0, 9.1) | 50,000 sales: about 9 minutes in all, 165 MB of memory |
| 8 | No secret in any package; new endpoints pass isolation and escalation tests | Met | The rehearsal's packages and held files searched for the real password hashes, passwords and device tokens: none. The owner's data export from the new server held all 294 sales and none of the passwords or tokens. The seeded business had no PINs, two-step secrets, recovery codes or provider keys, so those rest on tests that search a package for their values: `test_data_export.py`. `test_tenant_isolation.py`, `test_permission_matrix.py`, `test_escalation.py` |

### Findings

1. **A move could refuse late sales from a very busy till. Fixed the same day.** Since Phase 2 the server lists at most 1,000 numbers it hasn't yet seen from a till. In a move, sales held on the old server can arrive after newer ones the same till has sent to the new server; past 1,000, the ones not listed were refused as `device_seq_reused` and left under **Needs attention**. Now, once a till's list has overflowed, such a number is refused only if an event with that number was really received. Tills that never overflowed behave as before. Tests: `test_sync_push.py`, `test_freeze.py`. The rehearsal was not run again after the change.
2. The order a real move produces (the till sells on the new server before the last held file is applied) had no test. Added to `test_freeze.py`.

### Not tried

- A real server: `host.py` on a host, production settings, HTTPS. The old server ran over plain HTTP on this PC, so leaving a pinned local certificate was not exercised.
- The packaged desktop app (the development build was used).
- The report on paper.
- The explanation step outside the automated tests.

**Phase 9 is built and rehearsed on this PC.** The real-server rehearsal waits for staging (§10).
