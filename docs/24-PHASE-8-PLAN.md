# 24 — Phase 8 Plan: Hosting, the Control Centre, Licences and Updates

**Date:** 8 December 2026
**Status:** Accepted by the product owner on 8 December 2026, with the defaults in §8. Progress in §12.
**Builds on:**
- Roadmap Phase 8 (doc 03).
- Doc 07, chiefly:
  - §4: dedicated instances on a shared VPS;
  - §7: backups;
  - §8: monitoring;
  - §9: the control centre;
  - §10: releases.
- PRD §7.13 and Architecture Spec §15.2–15.4.
- Doc 08: threats and the security checklist.
- ADRs:
  - ADR-014, ADR-015 and ADR-016: deployment models;
  - ADR-029: the control centre;
  - ADR-030 and ADR-040: licences;
  - ADR-039: tenant isolation;
  - ADR-044: no background workers yet;
  - ADR-054: the desktop app, with signing and auto-update deferred to Phase 8.
- Spikes S5, S8, S12 and S13.

## 1. Goal

Alfa Calix can **run Business POS customers on its own servers**, safely and repeatably. One command provisions a new customer on a VPS. Several customers can share one VPS without being able to see or reach each other. Every customer's data is backed up off the server and restored in a regular drill. A **control centre** used only by Alfa Calix staff keeps track of:
- customers and installations;
- plans and licences;
- versions, health and backups.

It never holds a shop's sales. Local servers and dedicated installations check a **signed licence** that works offline. The Windows desktop app **updates itself**.

> A shop in Kumasi signs a Business plan. Alfa Calix staff sign in to the control centre with a code from their phone and add the customer. They choose the VPS and run `provision_customer kumasi-mart`. Ten minutes later `kumasi-mart.<platform domain>` answers over HTTPS. The owner gets an invitation, and the first backup has already been restored once to prove it works. Months later, the VPS gets busy. Staff move the customer to a new VPS during an evening window. The tills keep selling offline and sync when the move is done. When a new desktop app version is released, the tills update on their next restart.

What already works stays as it is:
- the local server on a shop's own PC (doc 17);
- the demo hosting (doc 10);
- the browser and desktop tills.

Phase 8 hosts the same code. It does not fork it.

## 2. Where things stand

- **Phase 7** is complete except exit criterion 7, which waits on your hardware session (doc 23).
- **Phase 5** is complete except two-step sign-in, which is paused.
- Still open with you, and anything they find comes first:
  - **Phase 3:** the usability sessions and the phone checks.
  - **Phase 4B:** the clean-PC install and the two-till rehearsal.
- **Most of Phase 8 needs a real Linux server.** This PC has no Docker, and I won't install software or rent anything. I can write everything, and on this PC I can test:
  - provisioning in dry-run;
  - licences and row-level security on the native PostgreSQL 18;
  - the control centre;
  - the update feed.

  Running containers, measuring density (S8) and the backup drill on real storage (S12) need a **staging VPS that you rent** (§10).

## 3. What exists already

| Area | Today | Missing for Phase 8 |
|---|---|---|
| Settings | `base`, `shared`, `dedicated` (one tenant, sign-up closed), `local`, `hybrid`, `demo`, `serving`, `test` | Production hardening checked by `manage.py check --deploy`. Settings read only from the environment |
| Serving | `waitress` + `whitenoise`, one process (demo, local server). Caddy for HTTPS on the trial server | A Linux container image. A proxy that routes many customer domains |
| Health | `/healthz`, `/readyz` | External checks, alerts, heartbeat to the control centre |
| Database | SQLite in dev. PostgreSQL 18 installed here (manual start), used by the PostgreSQL-only tests | Separate migration and runtime roles. Row-level security (S5) |
| Dependencies | `requirements.txt` mostly `>=`. Only the label libraries are pinned | An exact lock for production builds |
| Backups | Local server: `backup` / `restore` commands to a local disk | Off-server copies, encryption per customer, retention, restore drills, alerts |
| Plans | `subscriptions`: plan and entitlements from the database. The local server's plan is set by its installer (D-B3) | Signed licences that installations check offline (ADR-040) |
| Moving data | Export format 1.5, `import_package`, `validate_package` | Used by the customer move (§5.6); the full migration journeys are Phase 9 |
| Desktop app | Electron 45.6.1 with Forge and Squirrel.Windows; unsigned test installer 0.7.4 | Auto-update; a signing decision (D7-5) |
| Deploy folder | None | `deploy/` with images, compose template, proxy, provisioning, backup |
| Control centre | None | Everything |

## 4. Scope

| In | Out (later, or only if you say so) |
|---|---|
| **Step 8.0 checks:** S5 (row-level security), S12 (backup tool), S13 (licence format and grace), desktop updates and signing, base images. They end in ADRs 055–059 and an amended ADR-039 | Choosing a hosting provider for you, or quoting its prices |
| A production image and a **per-customer compose bundle** (backend + static frontend) with resource limits and pinned versions | Kubernetes, Helm, autoscaling |
| One **Caddy** proxy per VPS with automatic HTTPS. One **PostgreSQL 18** server per VPS | Managed database services (allowed later; not built against) |
| Separate **migration and runtime database roles**. **Row-level security** on tenant tables | Physical isolation for Business customers (that is Enterprise, doc 07 §5) |
| `provision_customer` / `deprovision_customer`, idempotent, with dry-run | A self-service sign-up that creates a VPS customer automatically |
| Backups: nightly per-customer dumps and WAL archiving, encrypted, copied off the server, retention, monthly restore drill, alerts | Point-in-time restore offered as a product feature (measured in S12, offered only if it works) |
| **Control centre:** a separate Django project for staff, with required sign-in codes. Holds customers, installations, plans, licences, VPS inventory, versions, jobs, backup status and support notes | Billing and invoicing customers. Holding or querying any shop's transactions |
| **Signed licences** (Ed25519) with a grace period, for dedicated and local installations | Licences for the shared cloud (it reads plans directly, as today) |
| Heartbeat (version and health only) and alerts | A full metrics stack (Prometheus, Grafana, Loki) before there are enough customers to need it (D8-11) |
| Moving a customer to another VPS (doc 07 §4.5), rehearsed on staging | Moving between deployment types (shared → dedicated, local → cloud): Phase 9 |
| **Desktop auto-update** from our own update feed. Code signing, if you decide to buy it (D8-9) | macOS and Linux desktop builds. Microsoft Store |
| S8 density measurement on the staging VPS; an internal table | Advertising any density or uptime figure |
| Shared-cloud hosting uses the same bundle in `shared` mode on staging | Going live with real customers: Phase 11, after your checks |

## 5. Design

### 5.1 Checks first (step 8.0)

| Check | Question | Done here or on staging |
|---|---|---|
| S5 row-level security | Do RLS policies with a per-transaction `app.tenant_id` setting hide other tenants' rows from Django? Does this hold even when a scoped manager is bypassed, and how does it interact with migrations and the test suite? | Here, on PostgreSQL 18 |
| S12 backups | pgBackRest or WAL-G for WAL archiving and base backups? How does `pg_dump` per database scale? What RPO and RTO can we actually measure? Which encryption and retention? | Tool choice here; measurements on staging. **pgBackRest was archived by its maintainer in late April 2026 and announced as continuing with new sponsors by mid-May.** I'll recheck its state before choosing, and WAL-G is the fallback |
| S13 licences | What goes in the licence file, and how are signing keys stored and rotated? What happens on expiry and how long is the grace period? How is the clock handled offline? | Here |
| Desktop updates | Squirrel.Windows reads a `RELEASES` file and `.nupkg` packages from any static address. Electron's free update service needs a public GitHub repository, so we serve the files ourselves. What do signing options cost in time and identity checks? | Here (feed); signing facts from official pages only |
| Base images | Python 3.12 slim vs Debian/Ubuntu base; the current Ubuntu LTS for the VPS; Caddy and PostgreSQL 18 official images and their support dates | Here (reading only) |

PostgreSQL 18 is supported by the PostgreSQL project until late 2030, so new hosting starts on 18 rather than the 16/17 named in doc 07 §4.1. Doc 07 will be updated.

### 5.2 The bundle

```text
deploy/
  images/backend/Dockerfile      Python 3.12 slim, non-root user, gunicorn, byte-compiled at build
  images/frontend/               the static export served by Caddy (no Node at run time)
  compose/customer.yml.tmpl      backend + frontend per customer; cpus, mem_limit, pids_limit
  compose/platform.yml           Caddy and PostgreSQL 18 per VPS; PostgreSQL only on the private network
  proxy/Caddyfile.tmpl           one site block per customer, generated
  provisioning/                  provision_customer, deprovision_customer, move_customer (Python CLI)
  backup/                        nightly dumps, WAL archive config, restore drill
  runbooks/                      doc 07 §11 runbooks, written as each step lands
requirements.lock                exact versions with hashes, built from requirements.txt
```

- **Linux containers run gunicorn.** Waitress stays for the Windows local server. Both serve the same WSGI app.
- **Settings come only from the environment.** `manage.py check --deploy` must pass with no warnings in the `dedicated` and `shared` production settings, and a test enforces this.
- **Background work stays synchronous** (ADR-044). Nightly jobs, such as backups and licence refresh, run from the host's scheduler as management commands. There is no Celery and no Redis.
- **Docker Engine on a Linux VPS is open-source software and needs no Docker Desktop licence.** Docker Desktop on this PC is optional (D8-1).

### 5.3 Database roles and row-level security

- Each customer database has a **migration role**, which owns the tables and runs `migrate`, and a **runtime role**, which the app uses. The runtime role:
  - may only read and write data, with no DDL;
  - cannot UPDATE or DELETE audit entries, stock movements, payment events or cash movements (doc 05 ledgers).
- `pg_hba.conf` and `REVOKE CONNECT … FROM PUBLIC` limit each role to its own database (doc 07 §4.2).
- **RLS on every tenant-owned table.** A policy compares `tenant_id` with `current_setting('app.tenant_id')`. Middleware sets that value for each request inside the transaction, and the sync and other entry points set it too.
  - Scoped managers stay. RLS is the second lock.
  - In dedicated mode there is only one tenant, but RLS is still switched on, so every deployment runs the same code path.
- New tests:
  - a query run with the wrong `app.tenant_id` returns nothing, even through `Model.objects` without the scoped manager;
  - the runtime role cannot run DDL or change ledgers;
  - every tenant table has a policy (the test fails when a new table lacks one).

### 5.4 Provisioning

`provision_customer <slug>` follows doc 07 §4.4 and is safe to run again. Each step checks whether it is already done.
1. Read the installation from the control centre: customer, plan, VPS, domain and version.
2. Create the roles and the database, then apply the grants.
3. Generate secrets and write `.env` (mode 600). An encrypted copy goes to the control centre.
4. Render `compose.yml` from the template, with the pinned image versions.
5. Start the stack and run migrations with the migration role.
6. Create the business and send the owner invitation. Dedicated mode allows exactly one tenant.
7. Add the proxy route and wait for the certificate.
8. Register backups and the heartbeat. Run the first backup **and restore it to a scratch database**.
9. Mark the installation active and write an entry in the control centre's audit log.

- **`--dry-run`** prints every step and the files it would write without touching anything. This is how it is tested on this PC.
- **Deprovisioning:**
  1. take a final backup;
  2. hold the data for the retention period (D8-6);
  3. stop the stack;
  4. drop the database and roles;
  5. remove the secrets.

  Nothing is dropped before the hold ends, and a second staff member must confirm.

### 5.5 Backups

| | Dedicated (per VPS) | Shared cloud | Local server (unchanged, plus optional upload) |
|---|---|---|---|
| Nightly | `pg_dump -Fc` per customer database | Base backup | `backup` command to the local disk |
| Continuous | WAL archiving of the VPS's PostgreSQL server (S12 tool) | WAL archiving | None |
| Encryption | Per-customer key, before the file leaves the server | Tool encryption | Per-install key |
| Off-server | S3-compatible object storage you choose, with a different provider or region from the VPS (D8-5) | Same | Optional, per plan |
| Restore drill | First backup at provisioning. Each month a sample of customers is restored, and every customer at least once a quarter. Each restore is reconciled with the doc 06 §11.1 totals | Monthly | Guided test at install |
| Alert | Backup missing for more than 26 hours, or a drill fails | Same | Shown in the app's Settings |

- The RPO and RTO targets in doc 07 §7 are **proposals until S12 measures them**. Nothing is promised to a customer before then.

### 5.6 Moving a customer

This follows doc 07 §4.5 and is a script with a rehearsal on staging:
1. Provision the target stack without data.
2. Freeze writes on the source. Tills keep selling offline.
3. Run `pg_dump` and `pg_restore`, then copy the media and the secrets.
4. Reconcile row counts and totals.
5. Switch the DNS and the proxy, then lift the freeze. The tills sync what they queued.

The source stays stopped but intact for 7 days. The export package (format 1.5) is the portable fallback.

### 5.7 Control centre

- **A separate Django project** in `control-centre/` with its own PostgreSQL database and its own settings. It shares no models with the POS, and an import-linter contract checks this.
- **Staff only.** Every account needs a password and a time-based code from an authenticator app (D8-7). There is no public sign-up. It is reached only at its own address and can be limited to known IP addresses.
  - Customer two-step sign-in stays paused. This is a separate, smaller feature for staff.
- **Holds:**
  - customers and installations, including deployment type, VPS, domain, version and plan;
  - licences;
  - the VPS inventory;
  - provisioning, move and deprovisioning jobs, with their logs;
  - backup and drill status;
  - heartbeats;
  - support notes;
  - an append-only staff audit log.
- **Never holds** sales, products, customers' customers or anything transactional. A test checks that heartbeat payloads contain only the allowed fields.
- **Secrets** are encrypted with a key kept outside its database, in a file readable only by the service.
- **Installations call out to it**, never the other way round. Each installation sends a heartbeat with its version, health, backup age and licence status, and fetches its licence. **POS work never waits for the control centre.** If it is down, shops notice nothing.

### 5.8 Licences

- A licence is a small JSON document signed with **Ed25519**, using the `cryptography` library already in use for offline approvals. It holds:
  - the installation id;
  - the business and deployment type;
  - the plan and its entitlements;
  - the valid-from and valid-until dates;
  - the date to check again;
  - a key id.
- The public keys ship with the app, so the app can check a licence offline. The private key lives only on the control centre's server. Key rotation works by key id.
- The installation fetches the licence each day and keeps the last good one.
- For local servers, the licence replaces the plan set by the installer (D-B3). Dedicated installations also use one. The shared cloud keeps reading plans directly.
- **Expiry never stops a sale** (D8-8). After `valid_until`:
  - a **grace period** starts, with a banner for owners and managers;
  - after grace, **admin changes** pause: no new users, branches or tills, and no plan upgrades.
  - Selling, refunds, shifts, reports and exports keep working, so a business can always take its data away.
- **Clock checks:** the app records the latest time it has seen from the server and from the licence. A device clock set backwards cannot extend a licence.

### 5.9 Desktop auto-update

- Squirrel.Windows checks our own update feed: the `RELEASES` file and the `.nupkg` packages served as static files from the platform. The feed is separate per channel: **test** and **stable**.
- The app checks at start-up and every few hours. It downloads in the background and **applies the update only on the next restart, never during a sale**. The till shows "Update ready: restart when convenient".
- The feed address is fixed in the app. Updates are only taken from HTTPS. If signing is bought (D8-9), the app also checks the publisher before applying an update.
- **Signing is your decision (D8-9).** Without it, Windows SmartScreen warns on every new installer. Auto-update itself works without signing.

### 5.10 Monitoring (small at first)

- Logs are JSON, to files with rotation, for each customer stack. They contain no names, emails, tokens or card data (doc 07 §8).
- **Uptime:** the control centre checks each customer's `/readyz` and records heartbeats. Alerts go to one email address you choose (D8-10). They fire when:
  - a heartbeat or `/readyz` fails;
  - a backup is older than 26 hours;
  - a restore drill fails;
  - a disk is over 80% full;
  - a certificate expires in less than 14 days;
  - a licence is near expiry.
- Prometheus, Grafana and Loki, and an error tracker such as Sentry, come when the number of customers justifies them (D8-11).

## 6. Increments

| Step | What | Where it is tested |
|---|---|---|
| **8.0** | Checks: S5, S12 (choice), S13, updates and signing, base images. ADR-055 to ADR-059, amended ADR-039, doc 07 updated | Here |
| **8.1** | Production build: `requirements.lock`, `check --deploy` clean, gunicorn, Dockerfiles, compose templates, Caddyfile template. Settings read from the environment | Here: tests and template rendering. Staging: first real run |
| **8.2** | Database roles and RLS on every tenant table, with tests. The migration and runtime split is used by the PostgreSQL test run | Here (PostgreSQL 18) |
| **8.3** | Control centre: project, staff sign-in with required codes, customers, installations, VPS inventory, audit log, secret storage | Here |
| **8.4** | Licences: signing in the control centre, checking and grace in the app, the local server switched from the installer plan, heartbeat | Here |
| **8.5** | Provisioning and deprovisioning CLI, with dry-run | Dry-run here (**done**). Two customers on staging |
| **8.6** | Backups: nightly dumps, WAL archiving, encryption, off-server copy, retention, restore drill, alerts. S12 measurements | Built here and tested with stand-ins (**done**, except WAL archiving). Staging and your object storage |
| **8.7** | Moving a customer, release waves (canary customer first), rollback, runbooks | Staging rehearsal |
| **8.8** | Desktop auto-update (test and stable feeds), plus signing if you choose it | Feed here (**done**). Update on a test PC you install it on |
| **8.9** | S8 density measurement: load profiles per plan on the staging VPS, internal density table | Staging |
| **8.10** | Hardening and exit review: a security review of the bundle and control centre, isolation between two customer stacks on one VPS, data export check, demo script section | Here and staging |

Steps 8.1–8.4 and the feed part of 8.8 need nothing from you beyond accepting this plan. Steps 8.5–8.7 and 8.9 wait for the staging VPS.

## 7. Exit criteria

1. On a fresh staging VPS, one command provisions a customer that answers over HTTPS with a working owner invitation. Running it again changes nothing.
2. Two customers on the same VPS can't reach each other's database, files or containers. This is tested from inside each stack.
3. With a scoped manager deliberately bypassed in a test, RLS still returns no rows from another tenant. The runtime role can't run DDL or change ledgers.
4. Every customer has an off-server encrypted backup less than 26 hours old. A restore drill has reconciled to the same totals, and a missed backup raised an alert.
5. A customer was moved to a second VPS on staging. No sale queued on a till was lost or duplicated, and the totals reconciled.
6. The control centre requires a sign-in code for every staff account and holds no transactional data. Shops keep selling while it is switched off.
7. A licence is checked offline. When it expires, the grace period begins and admin changes pause afterwards, while sales, refunds and exports keep working. A clock set backwards doesn't extend it.
8. A desktop till installed at version N updated itself to N+1 on restart, without interrupting a sale.
9. The internal density table exists, with measured figures and a safety margin. Nothing about density is advertised.
10. `check --deploy` is clean. Dependencies are locked. The doc 08 checklist items for hosting pass. The doc 07 §11 runbooks for the steps built here are written.

## 8. Decisions — accepted 8 December 2026 (the proposed defaults)

| # | Question | Proposed default | Why |
|---|---|---|---|
| D8-1 | Where do containers run while we build? | **A small Linux staging VPS that you rent** (D8-2). Docker Desktop on this PC is **optional**. If you want it, I'll ask before downloading and state the size. You read and accept its terms yourself: Docker's terms make it free only for businesses under 250 employees **and** under US$10 million a year in revenue | The VPS is needed for S8 and S12 anyway, and it matches production |
| D8-2 | Hosting provider and region | **Your choice.** I'll write down what the bundle needs: Ubuntu LTS, x86-64, root SSH by key, snapshots, a public IPv4 address. I won't compare providers' prices | Pricing changes often, and it is a business choice |
| D8-3 | Proxy | **Caddy**, one per VPS | Already used for the trial server's HTTPS. Automatic certificates. A simple config to generate |
| D8-4 | Database | **PostgreSQL 18**, one server per VPS, one database per customer | Supported into 2030, and it is what this PC runs |
| D8-5 | Off-server backup storage | **S3-compatible object storage from a different provider or region than the VPS**, chosen by you. Retention 7 daily, 4 weekly, 6 monthly until S12 | Losing the VPS provider must not lose the backups |
| D8-6 | Data hold after a customer leaves | **90 days**, then deleted, with a second staff member confirming | Long enough for a mistake to be undone; not kept forever |
| D8-7 | Control centre sign-in | **Password + authenticator-app code, required for all staff.** Optionally limited to known IP addresses | It holds every customer's secrets, so it is the most valuable target |
| D8-8 | Licence expiry | **30 days' grace, then admin changes pause. Sales, refunds, shifts, reports and exports never stop** | A shop must never be unable to sell or reach its own data because of a licence |
| D8-9 | Code signing | **Decide before the first customer installs the desktop app.** Step 8.0 will list the options from official pages: a code-signing certificate or a cloud signing service, with the identity checks they need. The cost is yours to decide | It costs money and needs an identity check |
| D8-10 | Where alerts go | **One email address you choose**, sent from the control centre | Simple. Paging tools can come later |
| D8-11 | Metrics stack | **Not yet.** Heartbeats, uptime checks and file logs first. Prometheus, Grafana and Loki come when there are more customers than one person can watch | Less to run and secure at the start |
| D8-12 | Desktop update channels | **Test and stable.** Your tills use test first | A bad update reaches only test tills |

## 9. Risks

| Risk | Mitigation |
|---|---|
| No container runtime on this PC slows testing | Dry-run and template tests here. Real runs on staging. Docker Desktop is an option (D8-1) |
| RLS breaks migrations, admin tasks or the test suite | Tried in S5 first. The migration role bypasses RLS and the runtime role doesn't. Tests run with RLS on |
| A backup tool's future is uncertain (pgBackRest, April–May 2026) | Rechecked in S12. WAL-G is the fallback. Nightly `pg_dump` doesn't depend on either |
| Backups exist but don't restore | Restore at provisioning, monthly drills and reconciliation, all with alerts |
| The control centre becomes a single point of failure | Installations never wait for it. Licences are cached with grace. Heartbeats only go out |
| The control centre is breached | Staff-only, required codes, encrypted secrets with the key outside the database, an IP limit option, audit log, no transactional data |
| A noisy customer slows others on the VPS | Container and database limits, alerts, and a rehearsed move. Density comes from S8 measurements |
| A bad desktop update | Test channel first. Updates are applied only on restart. A previous version can be republished |
| Electron releases a new major every 8 weeks | Auto-update makes keeping up practical. The 8.8 update test is repeated for each major |
| Claiming more than we've measured | No uptime, RPO/RTO or density figure is promised before it is measured. No compliance claims |

## 10. What I need from you

1. **Accept this plan** or change any default in §8.
2. **Before step 8.5:** rent a small Linux VPS for staging (D8-2). Set up SSH key access and tell me the host name. I never type passwords.
3. **Before step 8.5:** a domain or subdomain for staging that you can point at the VPS.
4. **Before step 8.6:** an S3-compatible storage bucket and an access key for staging backups. You put the key in the staging server's environment file, not in chat.
5. **Before step 8.8:** a test PC (or this one, if you choose) where you install the desktop app at version N, so it can update to N+1. I won't run the installer here.
6. **Before customers:** the signing decision (D8-9) and the alert email address (D8-10).
7. D8-1: whether you want Docker Desktop on this PC. Optional.

## 11. Carried forward (not in Phase 8 unless you say so)

- **Moving between deployment types:** shared → dedicated, device or local server → cloud. Phase 9, using this phase's provisioning.
- **Hybrid mode in production:** Phase 10.
- **Enterprise:** separate PostgreSQL or a dedicated VPS per customer, and customer-controlled deployments. Doc 07 §5, on demand.
- **Live payments:** stay off (`PAYMENTS_LIVE_ALLOWED` false) until you decide, after hosting and before Phase 11.
- **Customer two-step sign-in:** stays paused (ADR-051).
- **Hubtel:** revisit after hosting (ADR-052).
- **Going live with real customers, GRA E-VAT and launch checks:** Phase 11.

## 12. Progress

Plan accepted on 8 December 2026.

### 8.0 Checks — done (8 Dec 2026)

| Check | Result | Record |
|---|---|---|
| S5 row-level security | **Workable.** The whole backend suite ran on PostgreSQL 18 with forced policies on all 66 tenant tables. No row from another business became visible. After two fixes (shared role templates readable; token lookups in platform scope), 914 tests passed and 44 failed. The failures list the deliberate cross-business code paths that need an explicit platform scope, plus one real finding: an ID reused across businesses would fail a sync batch with a 500 under RLS unless its check runs in platform scope. The policy adds no measurable cost to an indexed lookup. Setting the tenant before every query cost about 13%, so step 8.2 caches it per connection | [spikes/S5](spikes/S5-row-level-security.md), ADR-039 amendment |
| S12 backups | pgBackRest 2.60.1 (maintained again since May 2026) for WAL archiving, WAL-G as the fallback, nightly encrypted `pg_dump` per customer. A dump of the trial database restored on PostgreSQL 18 with **all 80 tables, 2,291 rows and 13 append-only triggers identical**. RPO and RTO are measured on staging in 8.6 | [spikes/S12](spikes/S12-backups.md), ADR-056 |
| S13 licences | An Ed25519-signed licence (677 bytes) checks offline in about 0.16 ms. A changed plan and an unknown key are refused. Grace and admin-pause work, and moving the clock back doesn't extend a licence | [spikes/S13](spikes/S13-licences.md), ADR-057 |
| Desktop updates and signing | Squirrel.Windows from our own static feed (the free Electron service needs a public repository). **Microsoft Artifact Signing doesn't accept Ghanaian organisations or individuals today**, so signing means an OV or EV certificate. That purchase is yours (D8-9) | ADR-059 |
| Base images and versions | Ubuntu 26.04 LTS (support to 2031), Caddy 2, `python:3.12-slim` with gunicorn. **PostgreSQL 19 was released on 19 November 2026.** We stay on 18 for the first customers (supported to late 2030, matches development), and review 19 after 19.2 | ADR-055 |
| Control centre | Design recorded: separate project, required staff codes, no transactional data, outbound-only heartbeats, two-person rule for deletion | ADR-058 |

- **Docs:** doc 07 §4.1, §7 and §9 updated (Caddy, PostgreSQL 18, backup method, Phase 8 references). The ADRs are registered in doc 04.
- **Not tried here:** the separate runtime database role. The project's database account can't create roles, and I don't use the administrator password. It is tested on staging, or earlier if you give the project account the right to create roles yourself.
- **Scratch databases** made for the checks were dropped. No project code changed.

**ADRs 055–059 and the ADR-039 amendment were accepted by the product owner on 8 December 2026.**

### 8.1 Production build — done (8 Dec 2026)

| Piece | What was built |
|---|---|
| Production settings | `config/settings/production.py`, read only from the environment. It **refuses to start** if any of these hold: `SECRET_KEY`, `ALLOWED_HOSTS` or `INSTALLATION_ID` is missing; `SECRET_KEY` is weak; the database isn't PostgreSQL; the mode isn't `dedicated`/`shared`. It sets HTTPS redirect (except `/healthz` and `/readyz`), one year of HSTS, never-framed pages, and a cache shared by all workers. It never uses the pretend payment provider, and live payments stay off. Dedicated sites have no sign-up screen (the business comes from provisioning). **`check --deploy` passes with no warnings**, enforced by a test |
| Versions | `requirements.lock`: **30 packages with checksums**, the versions the tests run on, resolved for Linux by `uv` 0.13.13 (your yes, 15.1 MB). Gunicorn 27.0.1 goes only into the Linux image. A test fails when an installed package drifts from the lock (`python deploy_lock.py` rewrites it). **CI now installs from the lock**, so it tests what the image runs |
| Image | `deploy/images/backend/Dockerfile`: `python:3.12.16-slim-trixie`, `pip install --require-hashes`, user 10001, gunicorn (sync workers, recycled every ~1,000 requests), a `/readyz` health check, byte-compiled for a read-only file system. Secrets, local databases and tests are kept out of the image |
| Templates | `deploy/templates/` and `deploy/render.py`: the per-customer compose file (CPU, memory and process limits; read-only; no capabilities; no published ports; its own network shared only with Caddy and PostgreSQL; the migration role's settings only in a one-off `migrate` job), the per-VPS Caddy and PostgreSQL 18.7 compose file (no database port, admin password from a secret file, data checksums), the Caddyfile and site blocks, and `runtime.env`. Values are checked before anything is rendered: slug, domain, image, version, limits and secret strength |
| Image test in CI | `.github/workflows/image.yml` (workflow `backend-image`): builds the image, migrates PostgreSQL 18, runs `check --deploy` inside it, then starts it read-only as user 10001 and waits until it is healthy. It checks the customer's host (200), another host (400), plain HTTP (301) and an API call without a token (401). **It runs when you push**, since this PC has no Docker |

**Tests:**
- 32 new tests: settings, lock, image files, templates, bad values and a **real `caddy validate`** of a rendered VPS with two customers, using Caddy 2.11.9, the same version the servers run.
- Backend: **978 passed**, 11 skipped. Ruff, import layering and migrations are clean, and the OpenAPI contract is unchanged.

**Not done here:**
- Building or running containers. That happens in the CI job on your next push, and on the staging VPS in step 8.5.
- Image digests are pinned on first pull, in 8.5.

### 8.2 Database roles and row-level security — done (8 Dec 2026)

| Piece | What was built |
|---|---|
| Policies | Every table with a `tenant_id` column gets row-level security and the policy `acpos_tenant_v1`: a row is visible and writable only when its business is the one in scope, or in platform scope. **With nothing in scope, nothing is visible.** Role templates (business left empty) are readable by all through `acpos_shared_read_v1`, and writable only in platform scope. The policies are applied after every `migrate`, so a new table is covered as soon as it exists (`apps/platform_core/rls.py`) |
| Scope on each connection | A PostgreSQL backend (`apps/platform_core/postgres`) sends the business in scope to the database only when it changes, and again after a rollback or reconnect. It never sends it in the middle of transaction control |
| Cross-business paths | They now run in an explicit platform scope: token sign-in and refresh, payment webhooks, the payments check, the "account belongs to another business" check, and ID checks in sync. Import, the audit chain check and business totals run in that business's own scope |
| ID reuse fix | An ID that another business already used is now refused cleanly in sync, instead of failing the batch with a server error (`taken_anywhere`). Found by spike S5, with a test that failed before the fix |
| Roles | `apps/platform_core/roles.py` sets the runtime role's grants after `migrate` when `DB_RUNTIME_ROLE` is set. The role can read and write data but cannot create tables. It cannot change or delete rows in the append-only tables (found from their triggers), and it cannot write the migrations record. The migration role owns the tables and is not bound by the policies |

**Tests:**
- 13 new tests. On PostgreSQL they check that:
  - every tenant table has its policies, and they are forced;
  - a query that skips the app's own filters still sees only its own business;
  - nothing is visible with no scope;
  - a row can't be written into another business;
  - the scope is sent once per change, and again after a rollback.
- **The whole backend suite runs with the policies forced: 1,002 passed on PostgreSQL 18, and 985 passed on SQLite.** Ruff, import layering and migrations are clean, and the OpenAPI contract is unchanged.
- Test fixes that came from this step:
  - Raw-SQL tamper tests now run inside the business's scope, so the append-only triggers are reached.
  - The backup tests lift FORCE while `pg_dump` runs. A real installation dumps as the table owner without FORCE, and `pg_dump` rightly refuses to dump rows that policies would hide.

**Not tried here:**
- The separate runtime role, because the project's database account can't create roles. Its grants are written and unit-tested, and they are applied for real on staging in step 8.5, through `DB_RUNTIME_ROLE` in the migration job's settings.

### 8.3 Control centre — done (8 Dec 2026)

| Piece | What was built |
|---|---|
| Project | `control-centre/`: a separate Django project with its own database and settings. **It imports nothing from the POS**, checked by import-linter and a test. Its parts are layered: secrets → customers and servers → staff → staff log → core. It has its own CI workflow (`.github/workflows/control-centre.yml`), which runs on SQLite and PostgreSQL 18 |
| Staff sign-in | **A password (at least 14 characters) plus a code from an authenticator app, always** (D8-7). There is no sign-up page. Staff are added on the server with `add_staff`: it asks for the password, shows the authenticator key once, and switches the account on only after a code from the phone is entered. The answer never says which part was wrong. Each code works once. Five failures lock the account for 15 minutes. Sessions last at most 8 hours and end when the browser closes. Django's own password-only login sends people to this page, and a session that skipped the code is ended. The code check is written here to RFC 6238 and tested against the RFC's own values, so **no new package was needed** |
| Roles | `support` (look, add notes), `operations` (add and change records, store and show secrets) and `admin` (also switch staff accounts off). **Nothing can be deleted from the admin pages** |
| Customers and servers | Customers; the VPS inventory (size, address, state); installations (slug, domain, deployment type, VPS, plan, version, state). Slugs and domains follow the same rules as the deploy templates. A hosted installation needs a VPS that is taking customers. The slug and domain can't be edited later, because changing them is a move. **Leaving starts the 90-day hold** (D8-6). An installation can't be marked removed by hand: that is done by deprovisioning, with a second staff member (built in step 8.5). Support notes are kept with their author and can never be edited |
| Staff log | Every add or change records **the names of the fields changed, never their values**. Sign-ins and failed sign-ins are recorded too. Entries are append-only (model guard and database triggers) and chained by hash, and `verify_chain` notices a missing or altered entry |
| Secrets | Sealed with AES-256-GCM using **a key file kept outside the database**. Each value is bound to its installation and name, so a sealed value copied to another record won't open. The admin never shows a value. **Showing one needs the right role, a new authenticator code and a reason, and is logged.** `vault_key create / add / rotate / check` manage the key file. The staff members' own authenticator secrets are sealed the same way |
| Network limit | `STAFF_ALLOWED_NETWORKS` optionally limits access to known networks (D8-7). The health check stays open |
| Production settings | Refuse to start without a strong secret key, hosts, PostgreSQL and the key file. HTTPS only, one year of HSTS, strict cookies, never framed. `check --deploy` passes, enforced by a test |

**Tests:**
- **70 tests pass on SQLite and on PostgreSQL 18.**
- Ruff, the two import contracts and migrations are clean.
- I opened the sign-in page in the browser pane to check it renders. I didn't sign in through the browser: the tests sign in through the real page.

**Not done here:**
- licences and heartbeats (8.4);
- jobs, deprovisioning and the two-person rule (8.5 onward);
- backup status (8.6);
- email alerts;
- a hashed lock file and server image for the control centre (with 8.5).

### 8.4 Licences and check-in — done (8 Dec 2026)

| Piece | What was built |
|---|---|
| Formats | `contracts/control-centre/licence.v1.schema.json` (the signed file and its body) and `check-in.v1.schema.json` (the daily health report and its reply). **A shared test vector** (`contracts/test-vectors/licence.v1.json`) is signed by a published test-only key: the control centre must produce it byte for byte, and the POS must accept it. A test makes sure that key is never shipped |
| Control centre | Signing key file outside the database (`licence_key create / add / public`). Each plan's limits are on a **Plan terms** page, starting from the POS's placeholder values. Licences are kept and never changed. `POST /api/check-in` takes an installation's token and its health. **It accepts only the contract's fields** (anything like sales or names is refused and nothing is stored), and it returns the current licence, renewed once a day while the installation is active. Tokens are stored as hashes, and a new token stops the old one. `issue_licence` writes a licence file, and staff can also issue one from the installations list. The check-in address stays open when staff pages are limited to known networks |
| POS: checking | `apps/subscriptions/licence.py` checks a licence offline: format, known key, signature, this installation and this deployment. Only a newer licence replaces the one in force. **States:** valid, then 30 days of `grace`, then `admin_paused`. `missing` (no licence) acts like `admin_paused`. **Clock rule:** the latest of this computer's clock, the newest licence's issue time and the control centre's clock is stored, so setting the clock back doesn't help |
| POS: what pauses | **Only adding staff, branches and tills.** Selling, refunds, shifts, reports, exports, products and **adding a replacement phone** keep working. Plan limits come from the licence |
| POS: check-in | `check_in` (and `localserver.py check-in`) sends only the contract's fields: version, health, backup age, licence state, and counts of devices and businesses. It installs the licence that comes back. If the control centre is unreachable or the reply is bad, the licence in force stays. Local servers get a daily **CheckIn** task at 10:00. Sites with no internet use `install_licence FILE` |
| POS: set-up | `localserver.py setup --licence FILE` takes the plan from the licence and refuses a mismatched `--plan`. `status` shows a Licence line |
| App | Owners and managers see a notice in grace (with the dates) and when paused or missing. The notice always says selling carries on. It is cached, so it also shows offline. Cashiers don't see it |

**Licences are off until the app ships the control centre's public key** (`apps/subscriptions/licence_keys.py` is empty). That key is made on the control centre's own server in step 8.5. Until that release, local servers keep their installer-set plan and nothing changes for anyone.

**Tests:**
- Control centre: **102 passed on SQLite and PostgreSQL 18**.
- POS: 33 new licence tests. **The backend suite passes: 1,018 on SQLite and 1,035 on PostgreSQL 18.**
- Frontend: 450 tests passed and the build is clean.
- Ruff, import layering, migrations: clean. The OpenAPI contract gains `licence` on `/auth/me`.

**Differences from ADR-057, recorded there:**
- no `tenant_id` in the licence;
- adding devices never pauses;
- licences are off until the key ships;
- the check-in reply carries the licence.

### 8.5 Provisioning and removal — dry-run part done (8 Dec 2026)

The control centre never connects into a customer's stack (ADR-058). Staff run a command on the control centre's server that prints a **spec**: a JSON document with everything the VPS needs. They pipe it over SSH straight to `deploy/provision.py` on the VPS, so the secrets go from the vault to that VPS and never touch a laptop:

```text
manage.py provisioning_spec kumasi-mart --staff ama | ssh vps-a sudo python3 /srv/acpos/deploy/provision.py apply --dry-run -
```

| Piece | What was built |
|---|---|
| Spec format | `contracts/control-centre/provisioning.v1.schema.json`. A `provision` spec carries the installation, the image, the control centre's address, the owner's contact details as staff entered them, the secrets and the first licence. A `remove` spec carries only names, no secrets |
| Control centre: provisioning | `provisioning_spec SLUG --staff NAME` asks for a **new authenticator code** and refuses to print to a screen. On the first run it makes and seals seven secrets: Django key, two-step sign-in key, payments key, two database passwords, check-in token and the owner's first password. **Re-runs hand over the same values**, so re-running never changes a live installation. A check-in token replaced since then is detected and replaced in the vault too. It issues the first licence (planned installations may now get one). It refuses: shared or local installations, no VPS, a VPS not taking customers, no owner email or phone, support staff. The staff log records which secrets were made, never their values |
| Control centre: removal | **Two people.** `removal request SLUG` needs the installation to be leaving. `removal confirm ID` must be **a different staff member**, after the 90-day hold. The database refuses a self-confirmation too. Then `removal spec ID` (for `provision.py remove`) and `removal finish ID`, which marks it removed and **deletes its secrets and check-in token**. Its licences, check-ins and log stay. Every step needs a new code and is logged. `removal cancel` and `removal list`. The admin shows removals read-only |
| VPS: `deploy/provision.py` | Standard library only. `apply` checks the spec, then: writes `compose.yml`, `runtime.env` and `migrate.env` (mode 600); creates the customer's network and joins Caddy and PostgreSQL to it; creates the database and **two roles** (migration and runtime), with `REVOKE ALL ON DATABASE … FROM PUBLIC`; pulls the image; migrates as the migration role (which grants the runtime role); creates the business; starts the backend; adds the Caddy site; waits for HTTPS `/readyz`; checks in; adds a daily check-in (cron). Every step is safe to repeat. `remove` needs `--confirm SLUG` typed again, then takes all of that away. **`--dry-run` prints every step, file and command and does nothing.** No secret is ever printed: inputs are hidden, file values are hidden, and error messages are scrubbed |
| POS: `setup_dedicated -` | Reads the business and owner as JSON on standard input, so the password is never on a command line. Dedicated only. If the business already exists, it does nothing. Where licences apply, the plan comes from the licence (shared with `setup_local`) |
| Templates | `runtime.env` gains `CONTROL_CENTRE_URL` and `CONTROL_CENTRE_TOKEN`. New `migrate.env` template with `DB_RUNTIME_ROLE` |
| Settings | Control centre: `PUBLIC_URL` (https, required in production) and `BACKEND_IMAGE` |

**The owner's first sign-in.** The POS has no invitation emails yet. So provisioning makes a **first password** (four groups of five letters and digits, with no look-alike characters) and keeps it sealed in the vault. A staff member shows it through the usual reveal page (new code, reason, logged) and gives it to the owner by phone. The owner should change it at first sign-in. The app doesn't force that yet; a "change your password" prompt is a later piece.

**Tests:**
- Control centre: **124 passed on SQLite and PostgreSQL 18**. These include running `provision.py`'s dry run on a spec the control centre made.
- POS: 23 new tests. `provision.py` runs with a stand-in for docker and psql, checking the files, the command order, the SQL, re-runs, "already done", failures and refused specs. `setup_dedicated` runs for real, and the owner signs in. **The backend suite passes: 1,041 on SQLite and 1,058 on PostgreSQL 18.**
- Ruff (now including `deploy/`), the import contracts and migrations are clean. The CI jobs now also run when `deploy/` changes.

**Differences from §5.4:**
- The control centre hands over a spec rather than the script reading the control centre (ADR-058: it never connects in).
- A first password instead of an invitation (above).
- The first backup and restore check (§5.4 step 8), and the final backup before removal, come with backups in 8.6.
- Marking the installation active stays a manual step, after the HTTPS check passes.
- Image digests are not pinned yet. `versions.json` uses exact tags. Pinning happens when we first pull on staging.

**Not done yet (needs the staging VPS):**
- Nothing here has run against Docker or PostgreSQL's admin role. The first real run is on staging, with two customers.
- The production licence signing key is made on the control centre's server. Its public key then ships in `licence_keys.py` (the step that turns licences on).
- The hashed lock file and server image for the control centre.

Next: the rest of 8.5 on staging (when you have the VPS and domain), or step 8.6 (backups), whose dry-run part can also be built here.

### 8.6 Backups — the buildable part done (9 Dec 2026)

Each customer's nightly backup is made and **sealed inside its own container**, with its own key. The VPS only moves sealed files: it never holds a key, so neither the VPS nor the storage provider can read a backup.

| Piece | What was built |
|---|---|
| Sealed format | `apps/migration/sealed.py`: AES-256-GCM in 1 MiB chunks. The key comes from the customer's `BACKUP_KEY` through HKDF, with a new random salt per file. Changing, reordering, dropping or adding a chunk, or cutting the file short, is detected. Opening then fails and leaves nothing half-written |
| Backup job | `backup_hosted --dir`: the existing dump module (one snapshot for the dump and the business totals, then a read-back check). It seals the dump and its record, and deletes the plain copies. Beside them is a small `.info.json` with the time and sizes only. It runs as the migration role, the table owner, so row-level security hides nothing from it |
| Restore check | `backup_drill FILE`: opens a sealed backup into an empty scratch database (`<database>_drill`) and compares every business's totals with those recorded at backup time. **It refuses any database whose name doesn't end in `_drill`.** The backup job reaches the scratch database with `ACPOS_RESTORE_CHECK=1`: the same role, no extra password |
| VPS: `deploy/backup.py` | Standard library only. `run SLUG` runs the job and copies the files to S3-compatible storage with rclone. It keeps **7 daily, 4 weekly and 6 monthly** copies off the server and the newest 2 on the VPS. `drill SLUG` fetches the newest **off-server** copy, makes the scratch database, checks it and drops it again. `drill-due` runs the month's checks: everyone never checked or checked 90+ days ago, and at least the oldest third. So everyone is checked each quarter. `purge SLUG --confirm SLUG` deletes a removed customer's backups. `status` shows the results. `--dry-run` changes nothing. Results go to `backups/<slug>/status/status.json` |
| Storage | `deploy/backup-storage.env.example`: the bucket and rclone settings, kept at `/srv/acpos/secrets/backup-storage.env` (mode 600). With no storage set up, nothing is backed up and the failure is recorded |
| Provisioning | Writes `backup.env` (`BACKUP_KEY`, mode 600, read only by the backup job), makes the backup folders and takes **the first backup and its restore check** before the first check-in. Adds a nightly backup line to the customer's cron file and a monthly `drill-due` for the VPS. Removal deletes the customer's backups. The key is generated into the vault with the other secrets |
| Image | The backend image gains `pg_dump`/`pg_restore` 18 from PostgreSQL's own Debian repository |
| Check-in | The backend reads the VPS's status file (read-only) and reports the backup's age. Two optional fields, `drill_age_days` and `drill_ok`, are added to `check-in.v1`, so older installations still check in. A failed restore check makes the health `degraded` |
| Control centre | Stores both new fields. `manage.py attention` lists running installations with no check-in for 26 hours, a backup older than 26 hours, or a restore check that failed or is more than a quarter old. It exits 1 when there is anything, so a scheduler can raise it |

**Tests:**
- 34 new backend tests:
  - the sealed format: round trips at chunk edges, and seven kinds of damage, a wrong key and a short key all refused;
  - **a real backup and restore check on PostgreSQL 18**, including one with totals made to differ;
  - the check-in report;
  - `backup.py` with stand-ins for docker, psql and rclone: retention over 20 nights, the quarterly rota, a failed copy, a failed check, no storage, dry run, purge;
  - the templates, and the scratch-database setting.
- Control centre: 8 new tests, **132 in all**.
- **The backend suite passes: 1,073 on SQLite and 1,093 on PostgreSQL 18.** Control centre: 132 on PostgreSQL too. Ruff, the import contracts, migrations and OpenAPI: clean.

**Differences from §5.5 and ADR-056, so far:**
- **WAL archiving (pgBackRest) isn't built yet.** It needs pgBackRest inside the VPS's PostgreSQL container and real storage to test against. So it is part of the staging run. Until then the recovery point is the nightly dump, up to 24 hours.
- **Alerts:** there are no emails yet (D8-10). `attention` lists what needs a person, and the app's own check-in health turns `degraded`.
- The S12 measurements (times at three sizes, point-in-time recovery, the real RTO, the effect on checkout) need staging.

**Still to do on staging:** set up the storage bucket, the first real backup and restore check, pgBackRest, and the S12 measurements, which set RPO and RTO in doc 07 §7.

Next: the update feed in 8.8 can be built here; the rest of Phase 8 waits for the staging VPS.

### 8.8 Desktop updates — the feed and the app's side done (9 Dec 2026)

The installed till now updates itself from our own feed. **Nothing has been installed or updated on a real PC yet**: that is your test (below).

| Piece | What was built |
|---|---|
| The till (`electron/src/updates.js`) | Electron's own updater (Squirrel.Windows) reads `<feed>/win32/x64/<channel>/`. It checks 15 seconds after start-up and every 4 hours, downloads in the background, and **never restarts on its own**. On the first run after installing, it waits 10 minutes, because Squirrel still holds its lock. A failed check is tried again at the next one. A download that is ready stays ready |
| Restarting | The till shows "Update ready (version …): restart when convenient. Finish the open sale first." with a **Restart to update** button. The desktop app asks once more before restarting. If nobody restarts, the new version starts the next time the app is opened. Sales not yet sent stay on the computer either way |
| The feed address | Fixed when the installer is built: `ACPOS_UPDATE_FEED=https://…/desktop` is written into the app. **HTTPS only**, with no user name, password or query. A wrong address stops the build. A build without it never updates itself (as today's test installer) |
| Channels | **Each till's own setting, not the build's.** So a release tested on `test` is promoted to `stable` unchanged. Every till follows `stable` unless `%APPDATA%\Alfa Calix POS\updates.json` says `{"channel": "test"}` (your own tills; our staff create the file) |
| Publishing (`deploy/desktop_feed.py`) | `add BUILD` puts a new build on **test**. It checks each package's size and SHA-1, refuses a version that isn't newer, and keeps a delta package only if it was built against test's newest release. `promote VERSION` copies that tested release, unchanged, to **stable**: the full package and its installer. Packages are copied first and the RELEASES list is replaced last in one step, so a till never sees a list naming a missing package. Also `check` (every listed package present and intact), `list` and `--dry-run`. Standard library only |
| Serving | `render.platform_files(…, updates_domain=…)` makes a Caddy site serving `/srv/acpos/updates` as plain files: `/desktop/*` only, hidden working files never served, RELEASES and installers never cached. Caddy validates it |
| Builds | Squirrel builds the small delta package against the test channel's newest release (`remoteReleases`). The first release of all is built with `ACPOS_UPDATE_FIRST_RELEASE=1` |

**Tests:**
- Desktop app: 18 new tests for the update check, **78 in all**. They cover the feed rules, the till's channel, check timing, the first run, download to ready, restart only when asked, and failures. The security test covers the two new calls from the page.
- Feed tool: 10 tests, including delta rules, old versions, damaged packages, promotion, dry run, `check` and a strange RELEASES file. 2 more for the Caddy site.
- Web app: 460 pass and the build works.

**Not done here, and why:**
- **The real update test needs a PC you install the app on** (doc 24 §9, item 5) and an HTTPS address for the feed (the staging VPS, or any static HTTPS host):
  1. build version N with the feed set and install it;
  2. publish N+1 with `desktop_feed.py add`;
  3. check the till shows "Update ready" and restarts into N+1.

  I won't run the installer on this PC.
- **Signing is still your decision (D8-9).** Without it, Windows SmartScreen warns when the installer is first run. Updates work unsigned.
- The desktop app's tests now run in CI (`.github/workflows/desktop.yml`, on Windows, whenever `electron/` changes). The pinning tests' certificates are now kept in git (certificates only; CI refuses a private key in the fixtures).

Next: everything left in Phase 8 waits for the staging VPS, or for your test PC (8.8).

**Accepted on 9 Dec 2026: ADR-060, shared cloud first and installed without Docker, for now.** The steps above change as its table says:
- 8.1 gains a native layout and `deploy/host.py`;
- 8.5 isn't needed for shared cloud;
- 8.6's backups call `manage.py` directly;
- 8.7 becomes releases and rollback of the one installation;
- 8.9 measures capacity.

Business POS starts on shared cloud (D60-1). **Docker is planned to return** once the core functions are well tested; the owner considers it essential for robustness, and it gets its own ADR. The Docker bundle stays in the repository and its tests keep running.

Next: the native layout and `host.py` (step 8.1, second part), built here with dry runs.

### 8.1 (second part) The shared cloud without Docker — built here (9 Dec 2026, ADR-060)

`deploy/host.py` sets up and runs the shared cloud directly on Ubuntu. **It has only run here, against stand-ins: the first real run is on the staging server.**

| Piece | What was built |
|---|---|
| `host.py bundle` (on this PC) | Packs a release: the backend, the contracts, the deploy scripts and the built web app, with `manifest.json` listing every file's SHA-256 and `backend/VERSION`. Tests, local databases and settings files are left out. A real bundle of this repository: 654 files, 1.3 MB |
| `host.py setup` (on the server) | Installs PostgreSQL 18 (from PostgreSQL's own packages), Caddy, rclone and Python's venv. It also: <ul><li>makes the service user `acpos` and the folders;</li><li>makes the database and its two roles (the same SQL as step 8.5; PostgreSQL only on the server itself);</li><li>writes the three settings files (mode 600) from the control centre's vault;</li><li>writes the API's systemd service and Caddy's configuration, and validates Caddy;</li><li>schedules the daily check-in, the nightly backup and the monthly restore check.</li></ul>Safe to run again. `--no-packages` skips the installing |
| `host.py release BUNDLE` | Checks the bundle file by file and refuses links, absolute paths, `..` and anything not in the manifest. Then: <ol><li>unpacks it into `releases/<version>/` and installs its locked packages (checksums required);</li><li>migrates as the migration role;</li><li>switches the `current` link and restarts the API;</li><li>waits for `/readyz`.</li></ol>If a step fails, the running release stays in use, and a re-run skips what was finished. The last three releases are kept |
| `host.py rollback [--to V]` | Switches back and restarts. It doesn't undo database changes, so **each release's migrations must work with the release before it** |
| `host.py status`, `host.py manage CMD` | What runs, the releases, and the last backup and restore check. `manage` runs one management command as a job (the check-in uses it) |
| The API's service | gunicorn on `127.0.0.1:8000` only, as `acpos`. Its sandbox: <ul><li>the system is read-only, with its own `/tmp`;</li><li>it can't open the settings folder or the backups;</li><li>no capabilities, and memory, CPU and process limits.</li></ul>systemd reads `runtime.env` for it. `migrate.env` and `backup.env` are never given to it |
| Jobs | Migrations, backups, restore checks and the check-in run once each through `systemd-run`, as `acpos`, with only the settings files they need. This replaces Docker's `compose run` |
| Backups | `backup.py` sees the installation from `host.json` and runs the same sealed backup and restore check as jobs. Everything else from 8.6 is unchanged |
| Control centre | `manage.py host_spec SLUG --staff YOU` hands `host.py setup` the shared cloud's secrets from the vault (contract `host.v1`). There's no licence and no first owner (businesses sign up). `attention` now expects backups and restore checks from the shared cloud too |
| The release's version | Read from `backend/VERSION` and reported at check-in (it was always "dev") |

**Tests:**
- 26 for `host.py`:
  - jobs and setup: the files, modes, order and that no secret is printed;
  - wrong specs;
  - bundles, including changed, dangerous and missing-web-app bundles;
  - releases: unpacking for real, the order, keeping three, a failed migration, re-runs;
  - rollback and status.
- The backup script's tests now run for both the Docker and the Docker-free layout, with 1 more test for the latter.
- 8 for the rendered service, the Caddy site and gunicorn's address, and Caddy validates the new site.
- Control centre: 6 more, **138 in all, on SQLite and PostgreSQL**.
- **Backend: 1,126 pass on SQLite.** Ruff, import contracts and migrations are clean. The PostgreSQL run wasn't repeated: the only backend change is reading the version file.

**Open, for staging:**
- **D60-2, the server's Python.** `requirements.lock` holds Python 3.12 packages. If Ubuntu 26.04's own Python is another version, either the lock is regenerated for it (after the full test suite passes on it), or Python 3.12 is installed beside it and passed as `--python`.
- **Caddy's version.** Ubuntu's own Caddy package is used. If it is too old, Caddy's own repository is used instead.
- **Real runs:** the first setup, a release, a rollback and the restart time (a few seconds of "offline" on the tills, which keep working offline), WAL archiving, and the capacity measurement (8.9).
- **The firewall** (only SSH, HTTP and HTTPS open) is set by hand: switching it on from a script could lock you out.

Next: the staging server (D8-2). The Docker bundle stays in the repository with its tests, for when Docker returns.
