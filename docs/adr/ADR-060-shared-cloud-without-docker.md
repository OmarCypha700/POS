# ADR-060: Shared cloud first, installed without Docker

**Status:** **Accepted** by the product owner on 9 Dec 2026, with D60-1 to D60-3 as recommended. It amends:
- ADR-055 (hosting bundle);
- the way ADR-056 runs backups;
- doc 24 steps 8.1 and 8.5–8.10.

**The owner's condition: this is for now, not for good.** Docker will be added back in the future: the owner considers it essential for keeping the software robust. Running without it now keeps things simple while the core functions are tested extensively. See "Docker returns later" below.

## Problem
- **The owner's goal:** a new client set up and hosted within a few minutes, on a setup the owner can understand and look after.
- **Today's plan (ADR-055, doc 24):** a separate Docker stack for each customer on a shared VPS. That means a backend container, a database and the customer's own secrets, made by `provision.py`.
- **That plan has three problems for this goal:**
  - Every new client is a provisioning run. Step 8.5 made it one command, but it is still server work for each client.
  - Docker adds a layer to learn, operate and debug: images, registries, compose files and container networks.
  - Docker can't run on the development PC, so the bundle can only be tested for real on a rented VPS.
- **Docker isn't needed to run the app.** The PythonAnywhere demo runs the backend without it. The frontend is static files (ADR-033), and the shop's local server runs natively on Windows (Phase 4).

## What the product documents say today
The PRD makes a **dedicated installation the standard offering for Business POS**:
- §5.1 C: "Dedicated application installation as the standard commercial offering".
- §5.2: "Dedicated managed instance … Business POS".

Shared cloud is listed for the free and paid **Mobile POS**. So putting Business POS clients on shared cloud at launch is a **product decision** (D60-1 below), not only a technical one.

## Decision (proposed)

### 1. Launch with one shared-cloud installation
- Every business signs up to one installation and is kept apart by **tenant isolation**, already built and tested:
  - scoped queries in every module (ADR-039);
  - PostgreSQL row-level security, forced on every tenant table (step 8.2);
  - the isolation test that tries every endpoint from another tenant (Phase 1 onwards).
- **A new client is a sign-up: seconds, no server work.** Hosted production settings already support this mode: `DEPLOYMENT_MODE=shared` opens sign-up, and plans are read from the database, not from licences.

### 2. Installed directly on the server, without Docker
On one Ubuntu 26.04 LTS VPS (D8-2 is unchanged: the provider is your choice):

| Part | How it runs |
|---|---|
| PostgreSQL 18 | PostgreSQL's own Ubuntu packages. Listens on the server only (local socket), never on the internet. The same packages provide `pg_dump`/`pg_restore` 18 for backups |
| Backend | A folder per release, `/srv/acpos/releases/<version>/`. Each has its own Python virtual environment, installed from `requirements.lock` (exact versions and checksums, step 8.1). A `current` link points at the release in use |
| Serving the API | gunicorn under **systemd** (`acpos.service`), as its own unprivileged Linux user `acpos`, with settings from a root-only environment file. systemd's sandboxing narrows what the process can touch: no new privileges, read-only system folders, private `/tmp`, memory and CPU limits |
| Database roles | Unchanged from step 8.2. Migrations run as the migration role (the owner of the tables) in a separate step. The running app uses the runtime role, which row-level security applies to |
| Frontend | The static export in `/srv/acpos/frontend/<version>/`, served by **Caddy** (from Caddy's own Ubuntu packages), which also passes `/api` to gunicorn and handles HTTPS automatically |
| Nightly work | systemd timers instead of cron: backup, restore check, check-in |
| Desktop update feed | Unchanged (step 8.8): Caddy serves `/srv/acpos/updates` |

### 3. Releases and rollback
- **A release:**
  1. unpack it into a new release folder and install its locked packages;
  2. run the migrations;
  3. switch the `current` link;
  4. reload gunicorn gracefully, so requests in progress finish (to be confirmed on staging).
- **Rollback:** point `current` back and reload. This only works if migrations stay compatible with the previous release. Releases must keep to that, and the staging rehearsal checks it.
- One release moves every client at once. There are no per-customer waves, so the canary is staging plus your own test business on the live installation.
- A small script, `deploy/host.py` (standard library, with a dry run, like `provision.py`), would do setup, release, rollback and status, tested here as 8.5 was.

### 4. Backups
- **The 8.6 code still applies:**
  - the sealed nightly dump of the whole database, made and sealed by `backup_hosted` (the key in a root-only file);
  - the off-server copy through rclone, with 7 daily, 4 weekly and 6 monthly kept;
  - the restore check into a `_drill` database, comparing every business's totals.
- `deploy/backup.py` changes from running the Docker job to calling `manage.py` directly.
- **WAL archiving matters more now.** One database holds every client, so a day's loss affects everyone. doc 07 §7 already proposes a recovery point of 15 minutes or less for shared cloud. WAL archiving (pgBackRest, from PostgreSQL's packages) gets easier without Docker and is built in the staging run.
- **Restoring one business** without touching the others uses the existing migration package: restore to a scratch database, export that business, import it (doc 07 §7).

### 5. Dedicated installations later, decided then
- The Docker bundle and `provision.py` (steps 8.1 and 8.5) **stay in the repository**, tested but unused. Nothing is deleted.
- When the first client asks for a dedicated installation, a new ADR chooses between:
  - that Docker bundle;
  - the same native layout per client (its own Linux user, systemd service and database).

  Moving a business from shared to dedicated is Phase 9's migration work, already planned (PRD §8).
- The shop's local server (Phase 4, Windows, no Docker) and signed licences (ADR-057, for local and dedicated) are unchanged.

## What changes in Phase 8

| Step | Today | With this ADR |
|---|---|---|
| 8.1 Production build | Dockerfile, compose templates | Add the native layout: systemd units, Caddy site, `host.py`. Docker files kept |
| 8.2 Roles and RLS | Done | Unchanged; it now carries the isolation between clients |
| 8.3 Control centre, 8.4 licences | Done | Unchanged. The shared installation is registered once |
| 8.5 Provisioning | Per-customer stacks | Not needed for shared cloud. One-time setup of the server by `host.py` |
| 8.6 Backups | Built for Docker stacks | Same sealing, retention and restore check; `backup.py` calls `manage.py` directly. WAL archiving on staging |
| 8.7 Moves and releases | Per-customer waves | Releases and rollback of the one installation; customer moves go to Phase 9 |
| 8.8 Desktop updates | Done | Unchanged |
| 8.9 Density | Customers per VPS | **Capacity** of the one installation: how many businesses and sales per VPS size, and when to move to a bigger server or split |
| 8.10 Exit review | Isolation between stacks | Isolation between tenants on the live layout, plus a review of the systemd sandboxing |

Exit criteria 1 and 2 of doc 24 §7 would be rewritten to match:
- one command sets up a fresh server;
- a second tenant can't see the first's data on that server.

## Trade-offs, plainly
- **One installation for everyone.** A bug, a heavy report or an overload affects every client at once, not just one. Tenant isolation carries the whole weight of keeping clients apart. It is tested on every endpoint and enforced in the database, but it is one layer, not separate stacks.
- **Upgrades move everyone together.** No client can stay on an older version.
- **The server's Python and system packages are part of the setup.** The lock file pins the app's packages and a fixed Ubuntu LTS pins the rest, but an Ubuntu update can still change things. So updates are tried on staging first, and only security updates install automatically.
- **Less process isolation than containers.** systemd's sandboxing narrows the gap.
- **The gains:**
  - fewer parts, using standard Linux tools;
  - nothing new to learn beyond Ubuntu, PostgreSQL and Caddy;
  - a new client in seconds;
  - one server to look after;
  - the setup can be rehearsed on any Ubuntu machine, including a cheap VPS, without Docker.

## Docker returns later (the owner's condition)
- **Without Docker is the setup for the testing and launch period, not the final one.** Containers come back once the core functions have been tested extensively.
- **What containers are expected to add then:**
  - the same tested image on every server;
  - stronger separation of processes;
  - limits per process;
  - rollback by image.
- **To make the move easy, the native layout keeps Docker's shape:**
  - one service per part;
  - settings only from environment files (the same names as `runtime.env` and `migrate.env`);
  - the same database roles;
  - the same folders under `/srv/acpos`;
  - the same backup job.
- **The return gets its own ADR.** That ADR decides:
  - when (for example, before the first dedicated installation, or once the capacity measurement shows the need);
  - whether shared cloud moves into containers too, or only dedicated installations use them.
- The Docker bundle from steps 8.1, 8.5 and 8.6 stays in the repository and its tests keep running, so it doesn't drift from the app.

## Decisions for the product owner
- **D60-1 Business POS at launch** *(recommended: shared cloud, with dedicated on request).* Business POS clients start on shared cloud. A dedicated installation becomes an option a client can ask (and pay) for, not the standard. **The PRD §5.1 C and §5.2 would be amended.** The alternative keeps dedicated as Business POS's standard: then only Mobile POS uses shared cloud, and each Business client still needs a provisioning run (native or Docker).
- **D60-2 Python on the server** *(recommended: decide on staging).* Either Ubuntu 26.04's own Python, if the full test suite passes on it (its version is to be checked, not assumed), or a pinned Python 3.12 installed beside it, matching development and today's image.
- **D60-3 The Docker bundle** *(recommended: keep it).* It is built and tested, and costs nothing to keep for dedicated installations later.

## Alternatives considered
1. **Keep ADR-055 as is (Docker, a stack per customer).**
   - For: the strongest separation between clients.
   - Against: per-client setup, and Docker to run and learn.
2. **No Docker, but still a dedicated installation per client.**
   - For: keeps the PRD's model.
   - Against: still a provisioning run per client, and separation by Linux users and systemd instead of containers.
3. **A managed platform** (as for the demo on PythonAnywhere and Vercel).
   - For: the least server work.
   - Against: less control over PostgreSQL (row-level security roles, WAL archiving, backups), and dependence on the platform's limits. Prices are not compared here.
4. **Kubernetes:** too much to run for one installation (as in ADR-055).

## Decisions taken (9 Dec 2026)
- **D60-1:** Business POS starts on shared cloud; a dedicated installation is an option on request. PRD §5.1 C and §5.2 are amended.
- **D60-2:** the server's Python is decided on staging, after the full test suite has run there.
- **D60-3:** the Docker bundle is kept, and will be used again (see "Docker returns later").

## Implementation status (9 Dec 2026)
- **Built here and tested with stand-ins (doc 24 §12, "8.1 second part"):**
  - `deploy/host.py` (bundle, setup, release, rollback, status, manage);
  - the sandboxed systemd service and the Caddy site;
  - `backup.py` for the Docker-free layout;
  - the control centre's `host_spec`.
- **The setup runs short jobs with `systemd-run`** (with `--pipe`), in the place of Docker's `compose run`. Each job gets only the settings files it needs.
- **Open:**
  - D60-2 (Python on the server; `requirements.lock` is built for 3.12);
  - Caddy's packaged version;
  - the firewall, set by hand;
  - every real run, on staging.

## Consequences
- **If accepted:**
  - ADR-055 is marked "amended by ADR-060";
  - doc 24's step table, §7 exit criteria and doc 07 §4 are updated;
  - D60-1 is recorded in the PRD;
  - 8.1's native layout and `host.py` are built here next, tested with dry runs and stand-ins, as 8.5 and 8.6 were.
- The staging VPS is still needed: for the first real run, the restore check, WAL archiving and the capacity measurement.
