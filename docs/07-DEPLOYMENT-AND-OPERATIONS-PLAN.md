# 07 — Deployment and Operations Plan
## Alfa Calix Universal POS Platform

**Version:** 0.1 (Phase 0 draft)
**Date:** 30 November 2026
**Status:** Proposed — awaiting approval
**Depends on:** PRD §5.2, Architecture Spec §6, §15–17, doc 06

---

## 1. One codebase, many deployments

Every deployment runs the **same release artefacts**:

| Artefact | Contents |
|---|---|
| `acpos-backend:<version>` | Django/DRF image (gunicorn + uvicorn workers), migrations included |
| `acpos-frontend:<version>` | Static export of the Next.js app served by Caddy/nginx (no Node at runtime) |
| `acpos-worker:<version>` | Same backend image, Celery entrypoint (Phase 2+) |
| Electron installers | Same frontend bundle + Electron shell (Phase 7) |
| Capacitor builds | Same frontend bundle + native shell (after S1/S3) |

Differences between deployments are **configuration only**:

| Setting | Purpose |
|---|---|
| `DEPLOYMENT_MODE` | `shared` \| `dedicated` \| `local` \| `hybrid` — selects settings module defaults (e.g. sign-up open only in `shared`; `dedicated` refuses to create a second tenant) |
| `INSTALLATION_ID` | Identity in the control centre and in migration packages |
| `DATABASE_URL`, `REDIS_URL`, `SECRET_KEY`, `FIELD_ENCRYPTION_KEYS` | Per-instance secrets |
| `ALLOWED_HOSTS`, `PUBLIC_BASE_URL`, `CORS_ALLOWED_ORIGINS` | Domain config (includes `capacitor://localhost`, `app://` for Electron) |
| `UPSTREAM_SYNC_URL` | Hybrid only — cloud tenant endpoint for a local server |
| Licence file path | Local/dedicated (Phase 8, ADR-040) |

Customer-specific behaviour uses plan entitlements and organisation settings stored in the database — never code branches.

## 2. Environments

| Environment | Purpose |
|---|---|
| `dev` | Docker Compose on developer machine: postgres, backend (runserver), frontend (next dev), mailpit; Redis from Phase 2 |
| `ci` | GitHub Actions: services postgres + redis; runs all test suites |
| `staging` | One VPS mirroring production layout: shared-cloud stack + two dedicated customer stacks with synthetic data |
| `production-shared` | Shared Mobile POS cloud |
| `production-vps-N` | Business POS hosting VPSes |

Releases: semantic version tags; images built once in CI and promoted (same digest) staging → production.

## 3. Shared cloud (Mobile POS)

```text
Cloudflare (DNS, TLS edge, WAF/rate limits — optional)
  → Caddy/Traefik
     ├─ app.<domain>    → frontend static container(s)
     └─ api.<domain>    → backend containers (≥2 for rolling deploys)
                         → PgBouncer → PostgreSQL (primary + streaming replica later)
                         → Redis → Celery workers (Phase 2+)
                         → S3-compatible object storage (exports, label PDFs, attachments)
```

- All tenants share the schema; isolation by `tenant_id`, scoped managers and RLS (ADR-039).
- Per-tenant rate limits on auth and sync endpoints; per-tenant quotas from entitlements (e.g. sync frequency, storage).
- Start on one VPS (app + DB) with off-server backups; move PostgreSQL to its own VPS or managed PostgreSQL when CPU/IO metrics warrant it. Size decisions come from load tests, not assumptions.
- Tenant export (PRD "data export is possible") through the migration package exporter, tenant-scoped.

## 4. Dedicated Business POS instances on a shared VPS

### 4.1 Layout per VPS

```text
/srv/acpos/
  proxy/                       shared Caddy 2 — routes by Host header, automatic HTTPS (ADR-055)
  postgres/                    shared PostgreSQL 18 server (one per VPS), not exposed publicly (ADR-055)
  monitoring/                  node-exporter, cAdvisor/promtail agent
  backup/                      backup orchestrator (cron + scripts)
  customers/
    <customer-slug>/
      compose.yml              generated from template; pinned image versions
      .env                     generated; mode 600; secrets from secret store
      volumes/media/           customer files
      backups/ (staging only; real backups go off-server)
```

Per customer stack: `frontend` (static) + `backend` + optional `worker` containers, on a customer-specific Docker network plus the proxy network. The backend connects to the shared PostgreSQL over a private Docker network.

### 4.2 Isolation controls

| Control | Implementation |
|---|---|
| Database | One database per customer, owned by a customer-specific **migration role**; application connects with a separate least-privilege **runtime role** (DML only, no DDL; no UPDATE/DELETE on ledgers/audit). `REVOKE CONNECT ON DATABASE … FROM PUBLIC`; `pg_hba.conf` restricts each role to its database. |
| Secrets | Unique `SECRET_KEY`, DB passwords, encryption keys per customer, generated at provisioning; stored in the control-centre secret store (encrypted) and in the stack `.env` (600). Never shared. |
| Network | Customer containers cannot reach other customers' containers (separate networks); only the proxy joins all. PostgreSQL listens only on the private network. |
| Resources | Compose `cpus`, `mem_limit`, `pids_limit` per container; PostgreSQL `CONNECTION LIMIT` per role; per-database `statement_timeout`. |
| Files | Separate volume per customer. |
| Domains | `<customer>.<platform-domain>` default; custom domains via CNAME + ACME. |
| Backups | Separate backup job, encryption and retention per customer (§6). |

**Stated limitation (PRD §5.2, ADR-015):** these instances share the host kernel, CPU, RAM, disk and network, and one PostgreSQL server process. This is logical and application-level isolation, not physical isolation. Customers needing more get a separate PostgreSQL container (own process, own data directory) or a dedicated VPS (§5).

### 4.3 Capacity

- Measure, do not assume (spike S8): k6 load profiles per plan (checkout rate, sync batches, reports) against VPS sizes; record CPU, RAM, IOPS, PostgreSQL connections, p95 latency.
- Publish an internal density table per VPS size with a safety margin (e.g. plan to 60–70% of measured saturation). No density is advertised before this.
- Alerts when a VPS exceeds thresholds; a customer is moved (§4.5) before limits are hit.

### 4.4 Provisioning (Phase 8; manual runbook before then)

Script `deploy/provisioning/provision_customer` (Python CLI, idempotent):
1. Register installation in the control centre (customer, plan, VPS, domain, version).
2. Create PostgreSQL roles and database; apply grants.
3. Generate secrets; write `.env`; store copies encrypted in the control centre.
4. Render `compose.yml` from template with pinned versions and resource limits.
5. `docker compose up -d`; run migrations with the migration role.
6. Create the initial tenant/organisation/owner invitation (dedicated mode allows exactly one tenant).
7. Configure proxy route and TLS; wait for certificate.
8. Register backup schedule and monitoring checks; run first backup and a restore verification.
9. Mark installation `active`; record in audit log of the control centre.

Deprovisioning: final backup → retention hold → stop → drop DB and roles after retention → remove secrets.

**As built in step 8.5 (doc 24 §12):**
- The script is `deploy/provision.py apply|remove [--dry-run]`.
- It reads a spec that the control centre prints (`provisioning_spec`, `removal spec`), piped over SSH. The control centre never connects to the VPS.
- Steps 2–7 and the daily check-in are built. Step 8 (backups and the restore check) comes in 8.6. Step 9 stays a manual step after the HTTPS check.
- Instead of an owner invitation, a first password is kept sealed in the vault and passed on by staff.
- Removal needs two staff members, after the hold (`manage.py removal request|confirm|spec|finish`).

### 4.5 Moving a customer to another VPS

1. Provision target stack (same version) without data; verify health.
2. Schedule window; maintenance mode on source (`freeze_business`: read-only; what tills send is held and moves with the business, step 9.3).
3. `pg_dump -Fc` source DB → transfer (encrypted) → `pg_restore` with the migration role; rsync media volume; copy secrets.
4. Run integrity checks: row counts and reconciliation totals (doc 06 §11.1) against source.
5. Switch DNS/proxy; lift freeze on target; devices sync queued events (idempotent).
6. Source stays stopped but intact for 7 days; then deprovision.

Expected downtime for writes: minutes for small databases; measured during rehearsals and documented per size class.

## 5. Dedicated Enterprise infrastructure and customer-controlled deployments

Same compose bundle with a dedicated PostgreSQL (container or managed), optional replica, own backup target. Customer-controlled: delivered as a versioned deployment bundle (images + compose/Helm later + runbook + licence file). Alfa Calix support access only through an agreed channel. No code fork; customer requirements expressed as configuration or supported extension points.

## 6. Local and hybrid deployments

| Mode | Layout |
|---|---|
| Single device | PWA or Electron client with local Dexie store, registered to a cloud tenant (ADR-036, ADR-046). Backup = cloud sync + optional encrypted local export. |
| Multi-till local server | Mini-PC/server on LAN running the same compose bundle in `local` mode (Django + PostgreSQL + frontend). Tills use the browser/PWA or Electron pointed at the LAN address. Static LAN IP or local DNS name; UPS recommended. Packaging decided in spike S7. |
| Hybrid | Local server in `hybrid` mode with `UPSTREAM_SYNC_URL`; syncs to the cloud tenant using the device protocol (doc 06 §9). |

Local installs get: automated nightly PostgreSQL backup to an attached disk + optional encrypted cloud upload; a printed responsibility statement for local-only customers (PRD/Spec §17); signed offline licence with grace period (Phase 8).

## 7. Backups and restore

| Item | Shared cloud | Dedicated instance | Local server |
|---|---|---|---|
| Method | Continuous WAL archiving + weekly full backup (pgBackRest; WAL-G fallback — ADR-056) | Nightly `pg_dump -Fc` per customer DB, encrypted per customer + pgBackRest WAL archiving for the VPS's PG server (ADR-056) | Nightly `pg_dump` to local disk; optional upload |
| Encryption | At rest in object storage (client-side encryption) | Per-customer key | Per-install key |
| Off-server copy | Yes (different provider/region) | Yes | Optional, per plan |
| Retention (proposal, to confirm in S12) | 7 daily, 4 weekly, 6 monthly | Same, plan-dependent | 14 daily on device |
| Per-tenant restore | From shared DB: restore to scratch instance → export tenant package → import (no overwrite of other tenants) | Restore single DB | Restore single DB |
| Restore tests | Monthly automated restore + reconciliation of a sample | Monthly sample of customers; every customer at least quarterly | Guided test at install |

**As built in step 8.6 (doc 24 §12):**
- `deploy/backup.py run|drill|drill-due|purge` runs the dedicated customers' nightly sealed dumps, the off-server copy, the retention and the restore checks.
- The dump is made and sealed in the customer's own container (`backup_hosted`, `backup_drill`).
- WAL archiving comes with the staging run.

RPO/RTO targets per plan to be set from the S12 staging measurements (step 8.6; spikes/S12-backups.md) (initial proposal: shared cloud RPO ≤ 15 min, RTO ≤ 4 h; dedicated RPO ≤ 24 h with WAL improving to ≤ 15 min, RTO ≤ 4 h). Backup failures alert immediately.

## 8. Monitoring and observability

- **Logs:** JSON structured (`structlog`), fields: timestamp, level, installation_id, tenant_id, request_id/correlation_id, device_id, user/membership id (no names/emails/tokens/card data). Shipped to Loki (or equivalent).
- **Metrics:** Prometheus — request rate/latency/error by endpoint, sync push lag, outbox age reported by devices, conflict counts, Celery queue depth, DB connections, disk, backup age.
- **Health:** `/healthz` (process), `/readyz` (DB/Redis); external uptime checks per customer domain.
- **Alerts:** backup failure or age > 26 h; disk > 80%; DB connection saturation; 5xx rate; sync rejection spike; certificate expiry < 14 days; per-VPS CPU/RAM sustained > threshold.
- **Errors:** Sentry (self-hosted or SaaS — note data-residency check) with PII scrubbing.

## 9. Control centre (Phase 8, ADR-029)

Separate Django project (`control-centre/`) with its own PostgreSQL database and its own authentication (staff only, MFA required). Holds: customers, installations, plans and licences, VPS inventory and assignments, version inventory, provisioning/deprovisioning jobs, backup/restore status, migration jobs, health, support notes.

It **does not** hold or query customer transactional data. Installations report heartbeat, version and aggregate health metrics outbound; licence status is pulled by installations and cached (signed). POS transactions never depend on the control centre being online.

Phase 8 details:
- ADR-058 covers the control centre: staff sign-in with required codes, the allowed heartbeat fields, and the two-person rule for deletion.
- ADR-057 covers licences: Ed25519, 45 days' validity, 30 days' grace, after which admin changes pause and sales never stop.
- ADR-060 (accepted 9 Dec 2026): the shared cloud runs first, directly on Ubuntu without Docker, set up and released by `deploy/host.py`. Docker returns later. The Docker sections of this document describe that later layout.
- ADR-059 covers desktop updates from our own feed. As built in step 8.8: `deploy/desktop_feed.py add|promote|check|list` publishes to `/srv/acpos/updates`, which Caddy serves on the updates domain.

## 10. Release, migration and rollback

- Database migrations follow expand → migrate → contract; no destructive migration in the same release that stops using a column. `backend-design:migration-safety` checklist applied in review.
- Rolling update for shared cloud (≥2 backend replicas); per-customer rolling waves for dedicated VPSes (canary customers first).
- Rollback = redeploy previous image; allowed because migrations are backward-compatible for one version.
- Client compatibility: server supports current and previous sync schema major version; `min_client_schema` raised only after a deprecation window.

## 11. Operational runbooks (to be written in their phases)

Provision customer; move customer; restore customer DB; restore single tenant from shared cloud; rotate secrets; revoke lost device; handle sync backlog; handle conflict surge; certificate failure; disk full; PostgreSQL upgrade; incident response and customer notification (doc 08 §6).
