# 19 — Phase 5 Plan: Roles, Approval Rules, Audit Viewer and Two-Step Sign-In

**Date:** 5 December 2026
**Status:** Accepted by the product owner on 5 December 2026, with the defaults in §8. Progress in §11.
**Builds on:** Phase 4 (doc 16), roadmap Phase 5 (doc 03), PRD access-control and audit requirements, doc 08 §5 (MFA), ADR-026, ADR-041.

## 1. Goal

An owner can decide **who may do what, where**, and can **see and prove what happened**, without asking us:

> make a role that fits their shop (for example "Senior cashier: refunds up to GHS 50, no stock counts"); give it to people for some branches or tills; change when refunds, voids, discounts and stocktakes need approval; look through the audit log in plain language and download it in a form anyone can check has not been altered; and protect the accounts that can change all this with a second step at sign-in.

The server already enforces every permission (Phases 1–4). Phase 5 adds the **screens** to manage them, **tests that prove** the rules hold for every endpoint and role, and **two-step sign-in**.

## 2. Where Phases 3 and 4 stand

- **Phase 4A** is built (doc 16 §10). **Phase 4B:** 4B.1–4B.2 done, 4B.3 built; with you are the install on a clean PC and the two-till rehearsal (doc 18), which closes exit criterion 4.
- **Phase 3** stays open until your usability sessions (doc 14) and phone checks (doc 15) are in.
- As before, anything those checks find is fixed before Phase 5 work continues.

Phase 5 does not depend on 4B: it can start now.

## 3. What exists already

| Area | Already there | Missing |
|---|---|---|
| Staff and roles on people | **Staff screen** (built after 4B.3): add people, give and remove roles for the whole business, branches or tills, new passwords, access on and off | Nothing for Phase 5 except "replace a role" in one step |
| Roles | 9 role templates; the API can create a custom role with chosen permissions and edit it, refusing permissions the editor does not have (`privilege_escalation`); per-role discount limits | **Any screen** for roles; a plain-language view of the 57 permissions; copying a template; deleting an unused custom role |
| Approval rules | 4 rules (refunds, voids, discounts above the role's limit, stocktake differences) with an API to change them; a small Settings card for refunds and voids | One screen for all rules, including offline approval and how long requests wait |
| Audit | Every change is recorded (68 kinds of action), append-only, with a **hash chain** per business (ADR-041) and a function that checks it; an API to list events | **Any screen**; plain-language text for each action; export; a way for someone else to check an export |
| Sign-in | Password (10+ characters), rate limit per address, sessions per device | **Two-step sign-in (MFA)**; sign-ins in the audit log; a pause after many wrong passwords |
| Tests | Every endpoint must declare its permission (`test_policy_coverage`); tenant isolation over every route; RBAC tests for some roles | A **full matrix**: every endpoint × every role template; a systematic escalation suite |

## 4. Scope

**In**

| Area | Delivered |
|---|---|
| Permission matrix and escalation tests | A checked-in matrix of every endpoint and event × every role template (allowed or refused), generated from the code and compared in CI, so any change to who may do what shows up in review. An escalation suite: nobody can give themselves or others more than they have, by any route (API, events, approvals) |
| Roles screen | **Settings → Roles** (owner, general manager): the 9 templates (read-only, with what each can do), custom roles, how many people have each. **Copy** a template or role, rename it, tick permissions grouped by area in plain language, set its discount limit, see who has it. Delete a custom role only when nobody has it |
| Approval rules screen | **Settings → Approval rules**: for each rule, on or off, amount and percent thresholds, the void grace minutes, whether a manager may approve offline, and who can approve (the roles that have the approve permission, shown, changed in Roles). Each change audited with before and after; tills pick it up at their next sync |
| Audit viewer | **Audit log** in the menu (owner, general manager, auditor, accountant; branch managers see their branches): newest first, filters by date, person, branch, kind of action and record; each event in a plain sentence with its before and after values; links from a sale, refund, stock change or person to their audit trail |
| Audit export | Download a period as a zip: a CSV to read, a JSON Lines file with every event's hash, and a manifest. A small checker (Python, standard library only, also built into `localserver.py`) recomputes the chain and says **intact** or the first event that does not match |
| Two-step sign-in | An authenticator app (TOTP: Google Authenticator, Microsoft Authenticator and others), set up in **Settings → My sign-in** with a QR code, plus 10 one-time recovery codes. Asked at sign-in only, never at the till during selling. Works on a local server with no internet |
| Requiring it | A business setting (owner): **require two-step sign-in for people who can manage staff, roles, approval rules or money settings**. They set it up at their next sign-in. Cashiers are never forced |
| Sign-in security | Sign-ins, failed passwords, two-step changes and recovery-code use recorded in the audit log; an account pauses for 15 minutes after 10 wrong passwords in a row (audited, the owner can lift it) |
| Lost phone | Recovery codes; an owner or general manager can turn off a person's two-step sign-in from Staff (they set it up again); for the last owner, our support (cloud) or `localserver.py` on the server PC |

**Out (later)**

New kinds of approval (price changes come with pricing, Phase 6); approval by message or email; SMS or email codes; single sign-on; row-level security in PostgreSQL (S5, before hosting real customers, Phase 8); keeping audit data for a limited time only (it is kept for the life of the business).

## 5. Design

### 5.1 Permission matrix (exit criterion 1)

- A generator walks every URL route and every sync event type, reads its declared permission (the code already requires one, `test_policy_coverage`), and evaluates it for each role template, for a person scoped to the whole business and to one branch.
- The result is `contracts/permission-matrix.json` (route or event, method, permission, and allowed / refused / branch-only for each template), checked in like the OpenAPI file.
- The test regenerates it and fails on any difference; a change to who may do what must update the file, so it is visible in review.
- A second test calls a sample of endpoints as each template and checks the real response agrees with the matrix (403 or 404 where refused).

### 5.2 Escalation suite (exit criterion 2)

Tests that each of these is refused, through every route that could do it:

| Attempt | Refusal |
|---|---|
| Create or edit a role with a permission the editor lacks | `privilege_escalation` (exists) |
| Give a role to someone, or a wider place, beyond your own | `privilege_escalation`, `scope_escalation` (exist) |
| Change your own roles, access or (here) password | `self_change` (exists) |
| Change, or make, an owner unless you are an owner | `owner_only` (exists) |
| Raise a role's discount limit above your own | `privilege_escalation` (found in 5.0 to exist since step 4.3; now tested through the API by someone who may change the rules) |
| Edit a role you hold, so you gain permissions | covered by "lacks" above, tested explicitly |
| Approve your own request, or use another's approval | `self_approval` and approval checks (exist since 4.2); added to the suite |
| Turn off two-step sign-in for someone else unless owner or general manager; turn off "require" unless owner | new |
| A till event sent by someone who lacks the permission (sale, refund, stock change…) | accepted, never lost, and flagged `permission_changed` for a manager (exists since 4.10; every event type re-tested here). Staff, role and rule changes have no till events: they are online only |

### 5.3 Roles

- System templates stay read-only and keep updating with new permissions (as now, `sync_template_roles`). A custom role does **not** change when templates change; the Roles screen marks permissions added since it was copied ("new since you made this role").
- The permission list gets a group and a plain sentence for each of the 57 permissions (the catalogue's descriptions, reviewed), and a short warning on powerful ones (manage staff, roles, approval rules, data export).
- Delete only when nobody has the role (`role_in_use` otherwise). Renaming is audited.

### 5.4 Approval rules

- One screen over the existing API (`/approvals/policies`), plus the two waiting times (how long a request waits for a decision, how long an approval stays usable), which are now stored per business instead of fixed.
- Who can approve stays a permission (`approvals.request.approve`, or `inventory.stocktake.approve`), so the screen shows the roles that have it and links to Roles. This avoids a second, conflicting place to say who approves.
- Tills already receive the rules at sync (doc 16 step 4.4); offline approval follows the rule's "offline allowed".

### 5.5 Audit viewer and export (exit criterion 3)

- Each of the 68 action codes gets a sentence template (`"{actor} refunded {amount} on sale {receipt}"`); a test fails if any code recorded anywhere lacks one.
- Before and after values are shown as "changed from … to …"; passwords, PINs and keys are never recorded (already so).
- **Export** for a period (up to a year at a time): `audit.csv` (readable), `audit.jsonl` (every field the hash covers, plus `seq`, `prev_hash`, `hash`), `manifest.json` (business, period, first and last `seq`, the hash just before the period, the chain check result at export, the export's own SHA-256, format version).
- **Checker:** `python verify_audit.py <zip>` (standard library only, given with the export and in `tools/`) and `localserver.py manage verify_audit <zip>`. It recomputes every hash from the previous one, starting at the manifest's anchor, and prints **Intact: events N to M** or **Altered at event K**. A whole-history export starts at the genesis hash, so it proves the full chain.
- Downloads are recorded in the audit log (`audit.exported`), like the data export.

### 5.6 Two-step sign-in (ADR-051; first numbered ADR-050, which was already taken)

> **Paused (6 Dec 2026, product owner):** built and tested in step 5.5, then switched off to be revisited with a more practical approach. Exit criterion 6 waits with it. See the 5.5 progress entry.

- **TOTP** (RFC 6238: 6 digits, 30 seconds, one step of clock drift allowed), implemented with the standard library and tested against the RFC's published vectors; no new dependency (D-P8).
- The secret is stored **encrypted** (`cryptography`, already used): key from `MFA_KEY` or, on a local server, a key file kept with the secret key (backed up per doc 17). A lost key means everyone sets two-step up again; nothing else is lost.
- Sign-in: password, then, if the account has two-step, the server answers `two_step_required` with a short-lived (5 minutes) one-time challenge; the app asks for the 6-digit code or a recovery code. The same code cannot be used twice. Wrong codes count towards the pause (§4).
- Recovery codes: 10, shown once, stored hashed, each usable once; making new ones replaces the old.
- **Tills stay signed in.** Two-step is asked at sign-in only. A till's existing session keeps working, offline too; requiring two-step later applies at the next sign-in.
- Requiring it: the setting lists the permissions that make someone "must use two-step" (default: manage staff, edit roles, change approval rules, export data, edit business settings). Someone who must use it and has not set it up can sign in only to set it up.
- Offline manager approvals (PIN at the till) are unchanged: the PIN already protects them.

## 6. Increments

Each ends with a report and your go-ahead, as in Phase 4.

| # | Increment | Done when |
|---|---|---|
| 5.0 | Permission matrix and escalation suite (tests first, before any editor) | Criterion 1 and 2 tests pass; the matrix is checked in and reviewed with you (a readable table in the report) |
| 5.1 | Roles screen: list, copy, edit permissions in plain language, discount limit, who has it, delete when unused | An owner makes "Senior cashier" in the browser, gives it to someone, and that person sees and can do exactly what it allows |
| 5.2 | Approval rules screen, waiting times stored per business | A rule changed on screen applies at a till after sync, online and offline, and is audited with before and after |
| 5.3 | Audit viewer: filters, plain sentences, before and after, links from records | Every action code has a sentence (test); a branch manager sees only their branches; the demo's last month reads sensibly |
| 5.4 | Audit export and checker | Criterion 3: an export checks **intact**; changing one character in it is reported at the right event; a period export links to the event before it |
| 5.5 | Two-step sign-in: set up, sign in, recovery codes, turn off for someone, the "require" setting | An owner with two-step cannot sign in with the password alone; a recovery code works once; a required manager must set it up; a till already signed in keeps selling offline |
| 5.6 | Sign-in security: sign-ins and failures in the audit log, pause after 10 wrong passwords, owner can lift it | Tests; the audit viewer shows them |
| 5.7 | Hardening: isolation and coverage for new endpoints, demo script sections, data export (format 1.2 if new records), rehearsal on reset data | All exit criteria reviewed |

## 7. Exit criteria

From the roadmap:
1. The permission matrix test passes for every endpoint and event.
2. The escalation tests pass.
3. An audit export is verified against its hash chain by the checker; any change to it is detected.

Added:
4. A custom role made on screen is enforced end to end: the person sees only what it allows and the server refuses the rest.
5. A changed approval rule applies at the tills (online and offline after sync) and is audited with before and after.
6. With two-step sign-in, a password alone never signs in; recovery codes work once; requiring it never stops a till that is already signed in from selling. *(Paused with two-step sign-in on 6 Dec 2026.)*
7. Every audit action has a plain sentence; branch-limited viewers see only their branches.
8. Tenant isolation and permission coverage include every new endpoint; the demo script is updated and rehearsed on reset data.

## 8. Decisions — accepted 5 December 2026 (the proposed defaults)

| # | Question | Proposed default | Why |
|---|---|---|---|
| D-P1 | Custom roles start from | **A copy of a template or another role**; templates themselves are read-only | Easier than ticking 57 boxes from nothing; templates stay a safe reference |
| D-P2 | Who manages roles and approval rules | **Owner and general manager** (as today); branch managers do not | Roles apply business-wide |
| D-P3 | Who approves | Stays **a permission on roles**, shown on the rules screen; no separate "approver" list per rule | One place decides who approves |
| D-P4 | Who sees the audit log | Owner, general manager, accountant, auditor (all branches); branch manager (their branches). Cashiers and supervisors: no | As the templates already grant |
| D-P5 | Audit export | **CSV + JSON Lines + manifest in a zip**, up to a year per download, with a standalone checker (Python, no installs) | Readable in Excel, provable by anyone with Python |
| D-P6 | Two-step method | **Authenticator app (TOTP) with recovery codes**. No SMS or email codes | Works on a local server with no internet; SMS costs money, needs a provider, and SIM swaps defeat it |
| D-P7 | Requiring two-step | **Off by default**; the owner turns it on for people with powerful permissions. **On every plan**, not a paid extra | Security should not be paywalled; small shops can start without it |
| D-P8 | TOTP library | **Our own ~30 lines on the Python standard library**, tested against RFC 6238's vectors; no new package | Small, well specified; one less dependency to keep safe |
| D-P9 | Wrong passwords | **Pause the account 15 minutes after 10 wrong in a row**; audited; owner or general manager can lift it | Stops guessing; 10 is high enough that a forgetful cashier rarely hits it |
| D-P10 | Recording sign-ins | Sign-ins, failures (for real accounts), pauses and two-step changes in the business's audit log, with the device. **No IP addresses stored** | Enough to spot misuse; avoids keeping personal data we do not need |
| D-P11 | Lost authenticator for the last owner | Cloud: our support after checking identity (procedure in doc 17/ops). Local server: `localserver.py manage reset_two_step` on the server PC | Someone with the server PC already controls the data |

## 9. Risks

| Risk | Mitigation |
|---|---|
| An owner locks themselves out with two-step | Recovery codes shown at set-up with a "I have saved them" step; another owner or the general manager can reset; last-owner procedure (D-P11) |
| A custom role silently misses a new permission | Roles screen marks permissions added since the role was made; the release notes list new permissions |
| The permission matrix is large and noisy in review | Shown as a table per area; only differences are reviewed after the first time |
| Clock wrong on the server PC breaks two-step | One step of drift allowed; `status` warns when the PC clock is more than 2 minutes off (local server) |
| The audit export is large | One year per download; streaming zip; larger exports wait for background jobs (ADR-044) |
| Pausing accounts used to lock out staff on purpose | Only after 10 wrong in a row; 15 minutes; audited; a manager can lift it |

## 10. Carried forward (not in Phase 5 unless you say so)

- **Row-level security (S5), separate database roles, production hosting**: before real customer data is hosted (Phase 8).
- **Push throughput (S4)**, when large shops come on board.
- **GRA E-VAT assessment (S11)** before any VAT features.
- **Phase 3** usability sessions and phone checks; **Phase 4B** clean-PC install and two-till rehearsal (doc 18).

## 11. Progress

### 5.0 Permission matrix and escalation suite — done (5 Dec 2026)

| Part | What was done |
|---|---|
| Matrix | `contracts/permission-matrix.json` and its readable table, **doc 20**, generated from the code by `backend/tests/permission_matrix.py`: the 57 permissions and which of the 9 role templates hold them, the discount limits, all **127 endpoint methods** with the permission each needs, and the **9 till events** with theirs. Regenerate with `python -m tests.permission_matrix` (see its docstring) |
| Till events | Each event's permission is now declared next to the handlers (`EVENT_PERMISSIONS` in `apps/sync/services.py`), so the matrix reads it instead of a copy |
| Matrix tests | `test_permission_matrix.py`: the checked-in files equal the code (any change to who may do what fails until regenerated, so it shows in review); every route, method and event is in it; a new business's roles are exactly the templates; **every guarded endpoint is called as each of the 9 roles, given for the whole business and for one branch** (112 endpoint methods × 9 roles × 2 scopes; the 15 public or "any signed-in person" ones are about the caller and are left out): refused (403) exactly where the matrix says no; **each till event**, sent by someone whose role has every permission but the one the matrix names, is flagged `permission_changed`, and by no other missing permission |
| Escalation suite | `test_escalation.py` (11 tests), each by someone allowed to use the endpoint so the refusal is the guard itself, and nothing changes: a role made or edited with a permission the editor lacks; editing a role you hold; the owner role edited; giving a role with more than you have (to an existing or a new person); a branch-limited admin giving business-wide or another branch's access; changing your own roles, access or password; making or changing an owner unless you are one; a role's discount limit raised above your own, or to "no limit", or your own role's; a discount permission added by hand starting at 0%; approving your own request |
| Fixes found on the way | (1) After an error in a view that commits on its own (offline keys, PIN approvals), DRF marked any outer transaction for rollback; harmless in production, but it broke tests that use those views. The error handler now leaves such transactions alone, as it already did for business errors. (2) The test helper that lists routes counted HEAD after a viewset's first GET, so it depended on test order |

**Matrix in short (doc 20 §1):** cashiers sell, take customer payments, give credit and discounts up to 5%, and ask for approvals; supervisors add expenses, approve, and give up to 10%; stock clerks count and adjust stock only; inventory managers run products, purchasing and stock; branch managers run their branches (up to 20%, no staff or role changes); general managers do everything except ownership; accountants and auditors only view (accountants also record supplier payments); the owner holds every permission. Staff, role and rule changes are online only and need `access_control.*` or `approvals.policy.manage` (general manager and owner).

**Noted for 5.1:** the general manager template holds `approvals.policy.manage` (change approval rules and discount limits). The matrix makes this visible; tell me if it should be the owner's only.

**Checks:** backend tests on SQLite and PostgreSQL, ruff, import-linter.

### 5.1 Roles screen — done (5 Dec 2026)

| Part | What was done |
|---|---|
| Roles page | **Roles**, opened from Settings and from the Staff page (everyone with `access_control.role.view`: owner, general manager, branch manager, auditor). Your roles first, then the 9 built-in ones. Each shows what it is for, how many people have it (access turned off not counted), its discount limit, and **What it allows**: its permissions in plain words, grouped by area (selling, till and cash, customers, approvals, products, stock, suppliers, expenses, reports, problems from the tills, business, phones and computers, staff and roles, audit, plan, your data), and who has it and where |
| Copy | **Copy** on any role but the owner's: a name (a free "Copy of …" is suggested), then the copy opens for changing. It starts with the same permissions and discount limit; a limit above the copier's own is lowered to theirs |
| Change | Name, what it is for, and a tick box for each permission, by area. You can always untick; you can tick only what you may do yourself (others are greyed, "You cannot do this yourself"). Powerful permissions (staff, roles, approval rules, business details, blocking devices, downloading all data) show a warning when ticked. With discounts ticked, the largest discount in percent (for those who may change approval rules; empty = no limit; a discount ticked anew starts at 0%, never "no limit"). "Saved (1 added). It applies at once." |
| New permissions | A permission added to the system after a custom role was made is marked **New** on it ("1 new since you made this role") until the role is next saved. Built-in roles get new permissions by themselves, as before |
| Delete | Only a role of your own that nobody has, people whose access is off included (their records name it); otherwise "People have this role. Give them another role first." Asks once more before deleting |
| Server | `POST /roles/{id}/copy` (`access_control.role.create`), `DELETE /roles/{id}` (`access_control.role.edit`); the role list adds `is_template`, `people`, `gives_discount`, `discount_limit` and `new_permissions`. Built-in roles are refused with `template_role` (D-P1); deleting a role in use with `role_in_use`; copying the owner role with `system_role`. Copy and delete are audited (`role.created` with `copied_from`, `role.deleted` with the role as it was); renaming already was (`role.updated`) |
| Permission wording | Reviewed: step numbers removed, tills called tills, "Change the approval rules and each role's discount limit", "Block a phone or computer from the business", "Make custom roles, by copying a role", "Change and delete custom roles" |

**A change in behaviour (D-P1):** the built-in roles' permissions and names can no longer be changed, by anyone. Their **discount limits still can** (Approvals → Discount limits, as since step 4.3), so a shop that only wants its cashiers at 7% does not have to copy the role and move everyone. A business that changed a built-in role before this keeps its changes.

**Checked in the browser (demo, as the owner):** copied Cashier to "Senior cashier", ticked "Edit customer details and credit limits", set the limit to 8%, saved; in Staff added "Kojo Senior" with that role at Till 1 (test password in the scratchpad, `senior-test.txt`); signed in as Kojo: the cashier's menu (no Products, Reports or Staff), only Till 1 offered, 16 permissions (the cashier's 15 plus editing customers), discount limit 8%, expenses and stock changes refused (403).

**Tests:** 7 backend tests in `test_roles.py` (what the list says; built-in roles read-only but their limit can be set; a copy has the same permissions and limit, is audited, the owner role cannot be copied; a copy never gives more than the copier has; delete only when nobody has it; new permissions marked until edited, renaming audited; Senior cashier end to end). Two older tests changed because they edited built-in roles. 7 frontend tests for the screen's rules. Permission matrix regenerated (2 new endpoint methods, reviewed wording); OpenAPI regenerated; 2 new error codes (`template_role`, `role_in_use`), and `system_role` now also covers copying.

### 5.2 Approval rules screen — done (5 Dec 2026)

| Part | What was done |
|---|---|
| Approval rules page | **Approval rules**, opened from Settings and from Approvals (everyone with `approvals.request.view`; changes need `approvals.policy.manage`). One card per rule (refunds, voids, discounts, stocktakes), each with a sentence saying what it means ("Refunds above GHS 20.00 need approval.", "Every void needs approval, except a cashier voiding their own sale within 5 minutes."), then: on or off; the amount (and for stocktakes the share of counted items); the void grace time; whether a manager set up on the till may approve there without internet (refunds, voids, discounts; stocktakes are approved online only); and the two waiting times. The discount limits per role moved here from Approvals, shown while discounts need approval |
| Waiting times, stored per business | **How long a request waits for a decision** and **how long an approval can be used**, per rule, in minutes, hours or days (1 minute to 30 days), with the usual time shown beside each ("Usual: 10 minutes"; stocktakes 7 days). Saved on the business's rule (`pending_minutes`, `approved_minutes`; empty = the usual time, so a later change to the usual time still reaches businesses that never set one). New requests use them; requests already made keep their times |
| Who approves (D-P3) | Each card lists the roles that may approve it, read from the permissions ("Approve or decline other staff's requests"; for stocktakes "Approve large stocktake differences"), with a link to Roles for those who may see roles. Who approves is changed there, not here |
| Tills learn every rule | The till's context now carries all three till rules (voids, refunds, discounts), each with `is_active`, `threshold_amount`, `grace_minutes` and `allow_offline`, and keeps them for use without internet. A rule turned off for discounts means no discount limit on the till. A manager's offline approval key on a till now lists only the actions that may still be approved offline, so turning offline approval off takes it from the tills at their next sync; a till that had not synced yet still has its sale kept, flagged `approval_offline_not_allowed` for a manager (as before) |
| Audit | Every change is audited (`approval_policy.updated`) with the rule before and after, waiting times included |
| Refused | A waiting time outside 1 minute to 30 days, a grace time on a rule without one, and offline approval for stocktakes (`invalid_value`); anyone without `approvals.policy.manage` (403) |
| Data export | **Format 1.2**: approval rules carry the two waiting times. A 1.0 or 1.1 package (without them) still imports, and its rules get the usual times |

**Checked in the browser (demo):** as the owner, on Approval rules, set refunds to "above GHS 20", unticked offline approval and set the waiting time to 30 minutes; saved ("Saved. Tills use it from their next sync."). Signed in as Kojo Senior on Till 1, pressed Sync now: the till's stored context (the copy it uses without internet) had refunds at 20.00 with offline approval off, voids and discounts unchanged, discount limit 8%. The audit log had the change with before (0, offline on, usual times) and after (20, offline off, 30 minutes). The demo's refund rule was then put back as it was, directly in the database (so that put-back is not in its audit log).

**Tests:** 5 backend tests in `test_approval_rules.py` (each rule shows its waiting times and who approves; waiting times apply to new requests and approvals and are audited; bad values refused; the till learns every rule; turning offline approval off takes it from the till's keys, and a return signed offline afterwards is flagged), 1 in `test_data_export.py` (a format 1.1 package without waiting times imports), one older expectation in `test_reversals.py` extended; 4 frontend tests for the screen's rules (units, limits, sentences, sending only what changed). Permission matrix and OpenAPI regenerated. 525 backend tests pass on SQLite, 537 on PostgreSQL (with the PostgreSQL-only ones); ruff and import-linter clean.

### 5.3 Audit viewer — done (5 Dec 2026)

| Part | What was done |
|---|---|
| Audit log page | **Audit log** in the menu for everyone with `audit.event.view` (owner, general manager, branch manager, accountant, auditor; D-P4). Newest first, grouped by day, each entry a plain sentence with the time, branch and device ("Yaw Owusu took a return on sale T-000004 and refunded GHS 18.00 (refund receipt R-000009): Customer changed mind."). An entry that changed something opens to show what changed, in words ("Name: Main branch → Accra", "Permission added: Edit customer details and credit limits", "May be approved without internet: yes → no"), the reason given, and its entry number. "Show older" loads the next 50 |
| Filters | From and to dates (this device's days), kind of action (sales and refunds; shifts, cash and expenses; customers; products and prices; stock; suppliers and purchasing; approvals; staff and roles; business, branches and tills; sign-in, devices and data), person (the people in the entries you may see) and branch (shown when there is more than one). The filters are in the page's address, so a filtered view can be bookmarked and Back works |
| Links from records | **History** on each sale (All sales) and each product (the product and all its sizes: price, cost, stock changes); on Staff, **What they did** and **Changes to their access** for each person. A link opens the log showing only that record ("Showing: Sale T-000004", with "Show everything") |
| Sentences | Every one of the **76 action codes** the system records has a sentence (`apps/audit/sentences.py`). Names come from the records (people, branches, tills, devices, products, suppliers, receipts, order and stocktake numbers), looked up through each app's `selectors.audit_names()`, which the reporting app hands to the audit app at start-up (the audit app sits below them and cannot import them). A record renamed since shows its current name; a missing one says so instead of failing. Money is shown with the business's currency |
| Server | `GET /audit-events` adds `sentence`, `area`, `actor_name`, `branch_name`, `device_name`, `target_name` and `changes`, and the filters `area`, `actor`, `branch`, `from`, `to`, and several `target_type`/`target_id` at once (comma-separated). New `GET /audit-events/filters` (kinds, and the people and branches in what the caller may see). A bad date or id is refused (`invalid_value`) |
| Branch managers | See only their branches' entries; business-wide ones (products, roles, settings) are not theirs, as the existing rule already said. Asking for another branch, or opening one of its entries, finds nothing |

**Checked in the browser (demo; its records are all from today, so "the last month" is everything in it):** as the owner, all of it reads as sentences from the business's creation to the approval rule changed in 5.2; the History link on Rice (loose) showed its creation, opening stock in both branches and the cost change on receiving goods; on sale T-000004, its sale, the approval used and the return; choosing Kojo Senior showed only what he did; Staff and roles showed the Senior cashier changes with "Permission added". As the Kumasi branch manager (Efua Boateng), only Kumasi entries and no branch choice.

**Tests:** `test_audit_viewer.py` (80 with one per action code): every action code recorded anywhere has a sentence (the test reads every `audit.record(...)` call in the code; a code worked out while running must be listed in it, so a new one cannot slip through), and none is left without a recorder; each sentence reads with or without details (a capital, a full stop, no leftover placeholders); entries carry names and changes; each filter; a branch manager sees only their branch and cashiers are refused. 4 frontend tests (trail links, query, days, change lines). Permission matrix (130 endpoint methods) and OpenAPI regenerated. 605 backend tests pass on SQLite, 617 on PostgreSQL; ruff and import-linter clean.

### 5.4 Audit export and checker — done (5 Dec 2026)

| Part | What was done |
|---|---|
| Download | **Audit log → Download the audit log**: first and last day (this month so far, to start with), up to a year at a time. One zip: `audit.csv` (to read; opens in Excel: entry, when, who, the sentence, kind, branch, device, record, changes, reason, action code, fingerprint), `audit.jsonl` (every entry with every field its fingerprint covers, and `seq`, `prev_hash`, `hash`), `manifest.json` (business, period, number of entries, first and last entry, the **anchor**: the entry just before the period and its fingerprint, all zeros when the period starts at the business's first entry, the server's own check of the whole chain at export, the SHA-256 of each file, format `acpos-audit-export` 1.0) and `verify_audit.py`. After the download the screen shows the zip's own SHA-256 |
| Continuous | The period's entries are every entry from the first on or after the first day to the last on or before the last day, with none left out in between, so each links to the one before |
| Checker | `verify_audit.py` (Python 3.8+, standard library only; in every export, in `tools/`, and `python localserver.py manage verify_audit <zip>`). It recomputes every fingerprint from the anchor and prints **Intact: entries N to M** with the last fingerprint, or **ALTERED at entry K** (contents changed, or entries removed, added or reordered, or cut from the end), and whether `audit.csv` is the copy made with the export. Given several exports, it also says whether each follows on from the one before (**Linked**), or where there is a gap |
| Logged | Each download is in the audit log (`audit.exported`: period, entries, the last fingerprint and the zip's SHA-256), for example "Ama Mensah downloaded the audit log from 2026-12-01 to 2026-12-05 (entries 1 to 131)." |
| Who | New permission `audit.event.export` ("Download the audit log for a period, with its fingerprints"): owner, general manager, accountant, auditor (the existing businesses' built-in roles get it at their next start, as usual). Not branch managers. The permission must be for the whole business: given for some branches, it is refused (`whole_business_only`), because an export proves the whole chain. Over a year, or without both days: `invalid_value` |

**What the checker proves, said plainly (also in its own help):** no entry was changed after its fingerprint was made, and none was removed or put in between. Someone able to rewrite the whole file could recompute every fingerprint, so the last fingerprint should be compared with the business's own records: the audit log notes each download with it, and the next export starts from it. This is a tamper-evident record for the business and its accountant or auditor; it is not a certified or regulatory archive.

**Checked (demo):** downloaded a period from the Audit log screen in the browser (the server sent the zip with its fingerprint; fetched in the page, not saved to disk). An export of the demo's day (entries 1 to 131) checked **Intact** with plain Python from `tools/`; with one character of entry 83 changed (a cash payout's reason), **ALTERED at entry 83**. The CSV reads as sentences with names.

**Tests:** `test_audit_export.py` (5): an export checks intact, has the four files, starts at all zeros, and its download is logged with the zip's SHA-256; one changed character is reported at its entry (through JSON and in the raw text), and a removed entry, entries cut from the end and a changed CSV are each reported; a period export's anchor is the last entry of the export before it, and the checker says they are linked, or not when the anchor is changed; who may download and for how long (owner, general manager, accountant, auditor yes; branch manager no; a download role for one branch `whole_business_only`); the checker in `tools/`, in the zip and on the server are the same file, and the management command passes and fails. The permission matrix test now also checks the `whole_business_only` refusal. 1 frontend test (period rules). Matrix regenerated (131 endpoint methods, 58 permissions) and OpenAPI; new error code `whole_business_only`. Two older tests extended: the auditor stays read-only (downloading the log is reading it), and the cross-business test now also downloads an audit export and searches it for the other business's ids. 611 backend tests pass on SQLite, 623 on PostgreSQL; ruff and import-linter clean.

### 5.5 Two-step sign-in — done, then paused (6 Dec 2026)

**Paused (product owner, 6 Dec 2026):** "we'll tackle all that later; I might have a better, more practical way". It is switched off, not removed: `ENABLED = False` in `backend/apps/accounts/two_step.py` and `FEATURE_TWO_STEP = false` in `frontend/src/features/auth/two-step-logic.js`. While off: none of its endpoints exist, its two permissions are not in the catalogue (removed from the demo database too; the general manager's copy no longer lists the lost-phone one), sign-in never asks for a code, nobody is required to set it up, the Settings cards are hidden and Staff shows no two-step status. The tables, the code and its tests stay; the feature tests are skipped while it is off, and a test checks that it really is off everywhere. The audit sentences stay, so the entries made while it was on still read properly. Turning it back on is the two switches, then regenerating the permission matrix and OpenAPI.

| Part | What was done |
|---|---|
| Codes | Authenticator app codes (TOTP, RFC 6238: 6 digits, 30 seconds, one step of clock drift either side) from our own standard-library code (`apps/accounts/totp.py`), checked against the RFC's six published SHA-1 vectors. A code is never accepted twice. The secret is stored encrypted (key from `MFA_KEY`, else from the server's secret key); recovery codes are stored as hashes. ADR-051 (doc 19 first called it ADR-050, already taken) |
| Set up | **Settings → Two-step sign-in**: the password, then the key to type into the app (in groups of four, plus a link that opens the app on a phone that has it; no QR code yet), then the first code from the app turns it on and shows **10 recovery codes once**, with Save as a file, Print and an "I have saved these codes" box before Done. Once on: how many recovery codes are left, **New recovery codes** and **Turn off** (each with the password and a code) |
| Sign in | After the right password an account with two-step gets a one-time challenge (5 minutes), not a session, and nothing is registered for the device; the next screen asks for the code from the app or a recovery code (`POST /auth/login/two-step`). Five wrong codes end the challenge (back to the password). A recovery-code sign-in is recorded |
| Requiring it | **Settings → Require two-step sign-in** (owner: new permission `access_control.two_step.require`, which only the owner role has): one button, with the default list (manage staff, edit roles, change approval rules, download all data, edit business settings), and who must use it and whether they have set it up. Someone required who has not set it up can sign in only to set it up: every other request is refused with `two_step_setup_required` and the app shows a set-up page first; finishing turns the same session into an ordinary one. Cashiers are never asked. A required person cannot turn it off |
| Tills stay signed in | Asked only at sign-in. Sessions that exist when it is required keep working, offline and when they renew; it applies at the person's next sign-in |
| Lost phone | Recovery codes; **Staff → Change → Lost their phone? → Turn off two-step sign-in** (new permission `access_control.member.two_step_reset`: owner and general manager; not your own, an owner's only by an owner, not for an account also used for another business); Staff shows "Two-step sign-in on" per person. For the last owner: `python localserver.py manage reset_two_step <email or phone>` on the server PC (D-P11), recorded in the audit log as done on the server PC |
| Recorded | Turned on, turned off, turned off for someone (or on the server PC), new recovery codes, a sign-in with a recovery code, and changes to who must use it, each with a sentence in the audit log |
| Moving a business | The requirement moves with a data export (format 1.3, doc 06); two-step itself does not (its keys are encrypted with the old server's key): people set it up again |

**Not done here:** the account-wide pause after many wrong passwords or codes (D-P9, step 5.6); a QR code (needs a QR library: a decision for you); the local server's `status` warning when the PC clock is more than 2 minutes off (§9).

**Checked (demo):** as the owner, required two-step: the owner and the general manager were listed as "not set up yet", and the owner's own open session kept working. Signing in as the general manager (in a second tab) went straight to the set-up page; set it up with a code worked out from the key as an app would, got 10 recovery codes, Done led to the till with products syncing. Signed out and in: the password alone stopped at the code screen; a wrong code was refused; a recovery code signed in, Settings then showed 9 of 10 left and no Turn off (required); the same recovery code was refused a second time. As the owner, Staff showed "Two-step sign-in on" for the manager and turned it off; then stopped requiring it. The audit log showed all six entries in plain sentences, for example "Ama Mensah turned off two-step sign-in for Kofi Asante (they set it up again)." The demo is back as it was (not required; nobody has two-step).

**Tests:** `test_two_step.py` (18): the RFC vectors; drift and no reuse; set-up needs the password and a code from the app, the secret is stored encrypted; a password alone never signs in and registers no device, a used code and a used challenge are refused; five wrong codes and an expired challenge end it; a recovery code works once; new recovery codes replace the old; turning it off needs a code, and a changed key stops app codes; a required manager can only set it up (and refreshing keeps it so) until they finish, cashiers are not asked, a required person cannot turn it off; a till already signed in keeps selling (sales made before and after it is required are accepted, and its session renews as a full one); only the owner may require it, unknown permissions are refused, and the changes are recorded; turning it off for someone (branch manager and cashier no, a manager not for an owner or themselves, yes for a cashier); the server PC command. Frontend: `two-step-logic.test.js` (5) and 2 sign-in tests in `auth.test.js`. Matrix regenerated (140 endpoint methods, 60 permissions) and OpenAPI; new error codes `two_step_setup_required`, `wrong_code`, `challenge_expired`, `two_step_already_on`, `two_step_not_set_up`, `two_step_is_required`. Data export format 1.3 (the requirement; the two-step tables are listed as deliberately left out). 635 backend tests pass on SQLite, 647 on PostgreSQL; 368 frontend tests; ruff and import-linter clean.

### 5.6 Sign-in security — done (6 Dec 2026)

| Part | What was done |
|---|---|
| Sign-ins recorded | Each sign-in is in the business's audit log with its device: "Yaw Owusu signed in." (D-P10). No IP addresses are stored |
| Wrong passwords recorded | Each wrong password for a real account is recorded in every business the account belongs to, with the device when that business already knows it, and how many in a row: "Someone typed a wrong password for Yaw Owusu's account (9 in a row)." Unknown accounts are not recorded (there is no business to record them in) |
| Pause (D-P9) | 10 wrong passwords in a row pause the account for 15 minutes, for every business it belongs to. While paused even the right password is refused (`account_paused`, with `paused_until`) and nothing more is counted, so guessing gets nowhere. The sign-in screen says until when: "Too many wrong passwords, so this account is paused until 07:14. The owner or a manager can let you in sooner from Staff." The right password starts the count again. Sessions already signed in (tills) keep working. Recorded: "Yaw Owusu's account was paused for 15 minutes after 10 wrong passwords in a row." |
| Lifting it | **Staff** shows "Paused until 07:14 (too many wrong passwords)"; **Change → Let them sign in now** (new permission `access_control.member.unpause`, "Let someone sign in again after too many wrong passwords": owner and general manager). Not your own, an owner's only by an owner, and not for an account also used for another business (the pause protects that business too; it ends by itself). Recorded: "Ama Mensah let Yaw Owusu sign in again before the pause after wrong passwords ended." |
| Not moved | The count and the pause are not in the data export (they start again on a new system); no format change |

**Changed underneath:** signing in is no longer one request transaction (like token refresh), so that a wrong password is counted even though the answer is an error; the successful part still commits as one transaction.

**Not done here:** wrong two-step codes were to count towards the pause; two-step is paused, so that waits with it.

**Checked (demo):** 10 wrong passwords for the demo cashier (9 sent from the page, the tenth typed on the sign-in screen) paused the account for 15 minutes; the right password was then refused with the time it ends. As the owner, Staff showed "Paused until 07:14 (too many wrong passwords)"; **Let them sign in now** lifted it, and the cashier signed in. The audit log (Sign-in, devices and data) showed every step in plain sentences, with the device where known. Settings no longer shows the two-step cards.

**Tests:** `test_sign_in_security.py` (5): a sign-in is recorded with its device and no address; wrong passwords are recorded only for real accounts, with the device when known and the count in a row; 10 in a row pause the account, the right password is refused while paused and nothing more is counted, a till already signed in keeps working, and after 15 minutes it signs in with a fresh count (9 wrong then right starts again); an owner or general manager can lift it (branch manager and cashier no; not an owner's by a manager); a shared account is recorded and paused in both businesses and neither can lift it. Two-step: a test that it is off everywhere while paused; its feature tests are skipped. Frontend: `sign-in-logic.test.js` (2). Matrix regenerated (132 endpoint methods, 59 permissions) and OpenAPI; new error code `account_paused`. One older test updated: a person's own entries now begin with their sign-in. 634 backend tests pass on SQLite and 646 on PostgreSQL (11 two-step tests skipped while it is paused); 370 frontend tests; ruff and import-linter clean.

### 5.7 Hardening and exit review — done (6 Dec 2026)

| Part | What was done |
|---|---|
| Isolation and coverage | Checked rather than added: the cross-business tests walk every route from the URL list, so the Phase 5 routes (role copy and delete, approval rules, audit filters and download, letting someone sign in again) were already in them. A detail route without a test record fails; the list routes, the audit download (unpacked and searched) and the routes keyed by name are each called as the other business. Every endpoint declares its permission (`test_policy_coverage`), and the matrix covers them all |
| Data export | No format change: 1.3 (from 5.5) already carries everything Phase 5 records. New test: a copied role with an added permission, given to someone at a till, a changed refund rule with both waiting times, and who must use two-step sign-in all come back identical after an import, with the audit chain intact. A format 1.2 package (without the two-step setting) still imports, with nobody required |
| A fix found in the rehearsal | An open till re-read its rules (approval rules, discount limit, permissions) only when the app was loaded, so "Tills use it from their next sync" was not true for a till left open. Now **Sync now** re-reads them at once, and an open app re-reads them every 5 minutes while online; a failed re-read keeps the rules it has. The server already judged every till event against the current rules, so nothing was let through before; the till simply asked for approval by the old rule until reloaded |
| Demo script | Doc 12 sections **8j** (roles you make yourself), **8k** (approval rules), **8l** (audit log and its download) and **8m** (wrong passwords), rehearsed on freshly reset data; the title is now Phases 2–5 and the known limits mention that two-step sign-in is switched off for now |

**Rehearsed (demo, freshly reset):** as the owner, copied Cashier to "Senior cashier", ticked "Edit customer details and credit limits", limit 8% ("Saved (1 added). It applies at once."); added Kojo Senior with it at Till 1. In a second tab as Kojo: the cashier's menu, and he added a customer and edited their details. On Approval rules, refunds above GHS 20, offline approval off, 30 minutes: the change reached Kojo's till on **Sync now** with no reload (checked again with 25, then 0), and the rule was put back. The audit log read "Ama Mensah made the role Senior cashier as a copy of Cashier.", the rule change with before and after, and as the Kumasi branch manager only Kumasi entries and no download. A month's audit export of the demo checked **intact** with `tools/verify_audit.py`. Ten wrong passwords for the cashier paused the account ("paused for 15 more minutes"); Staff showed "Paused until 07:42 (too many wrong passwords)", **Let them sign in now** lifted it, the cashier signed in, and the audit log showed each wrong password with its count, the pause, the lift and the sign-in. The demo was then reset again (manager PIN restored), so it starts clean.

**Tests:** 2 new in `test_data_export.py` (Phase 5 records round trip; a 1.2 package imports). No contract changes (permission matrix and OpenAPI unchanged). 636 backend tests pass on SQLite and 648 on PostgreSQL (11 two-step tests skipped while it is paused); 370 frontend tests; ruff and import-linter clean.

#### Exit criteria review (§7)

| # | Criterion | Met? | Evidence |
|---|---|---|---|
| 1 | Permission matrix passes for every endpoint and event | Yes | `test_permission_matrix.py` (5): regenerates `contracts/permission-matrix.json` (132 endpoint methods, 9 events, 59 permissions) and fails on any difference; calls a sample as each template and checks the real answer agrees; doc 20 is the readable copy |
| 2 | Escalation tests pass | Yes | `test_escalation.py` (11), plus the lift-the-pause guards in `test_sign_in_security.py` (branch manager and cashier refused, an owner's only by an owner, a shared account by neither). The two-step rows of §5.2 wait with two-step |
| 3 | Audit export verified against its hash chain; any change detected | Yes | `test_audit_export.py` (5); in 5.4, one changed character was reported at its entry; in 5.7, the demo's month checked intact |
| 4 | A custom role made on screen is enforced end to end | Yes | `test_roles.py` senior cashier end to end; checked on screen in 5.1 and again in this rehearsal |
| 5 | A changed approval rule applies at the tills (online, and offline after sync) and is audited with before and after | Yes, with the fix above | `test_approval_rules.py` (5): the till learns every rule; turning offline approval off takes it from the till's keys and a later offline approval is flagged; changes audited with before and after. Rehearsal: reached an open till on Sync now |
| 6 | Two-step sign-in | Paused | Built and tested in 5.5 (18 tests, skipped while off); switched off by the product owner on 6 Dec 2026, to be revisited |
| 7 | Every audit action has a sentence; branch-limited viewers see only their branches | Yes | `test_audit_viewer.py` (every recorded action code has a sentence, checked from the code itself; branch manager limited); rehearsal as the Kumasi branch manager |
| 8 | Isolation and permission coverage include every new endpoint; demo script updated and rehearsed on reset data | Yes | `test_tenant_isolation.py` and `test_policy_coverage.py` walk every route; doc 12 §8j–8m rehearsed on 6 Dec 2026 |

**Phase 5 is complete except criterion 6**, which waits with two-step sign-in. Still with you from earlier phases: the clean-PC install and the two-till rehearsal (doc 18, Phase 4B exit criterion 4), and the Phase 3 usability sessions and phone checks.
