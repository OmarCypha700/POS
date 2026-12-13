# deploy/ — hosting bundle (Phase 8, doc 24, ADR-055)

| Path | What it is |
|---|---|
| `versions.json` | The images every VPS runs: Caddy, PostgreSQL, Python. Exact tags; the digests are pinned on first pull (step 8.5) |
| `images/backend/Dockerfile` | The backend image. It installs `backend/requirements.lock` (checksums required), runs gunicorn as user 10001 and reads every setting from the environment (`config/settings/production.py`) |
| `templates/` | Files that provisioning fills in per VPS and per customer: compose files, the Caddyfile and site blocks, and `runtime.env` |
| `render.py` | Fills the templates. It checks every value first and refuses rather than writing a half-filled file |
| `backup.py` | Nightly backups of each dedicated customer: run the sealed backup job, copy it off the server (rclone), keep 7 daily, 4 weekly and 6 monthly; restore checks into a scratch database; `purge` after removal. `--dry-run`. Standard library only (step 8.6) |
| `backup-storage.env.example` | The off-server storage settings, copied to `/srv/acpos/secrets/backup-storage.env` (mode 600) |
| `host.py` | The shared cloud without Docker (ADR-060): `bundle` (on the build PC), then on the server `setup` (from the control centre's `host_spec`), `release`, `rollback`, `status` and `manage` (`--as-owner` only for removing a moved business; see [the move runbook](../docs/26-MOVE-RUNBOOK.md)). `--dry-run`. Standard library only |
| `templates/acpos.service.tmpl`, `templates/shared.caddy.tmpl` | The API's sandboxed systemd service and the shared cloud's Caddy site |
| `desktop_feed.py` | The desktop app's update feed: `add BUILD` puts a new build on the test channel, `promote VERSION` copies it unchanged to stable, `check` and `list`. `--dry-run`. Standard library only (step 8.8) |
| `provision.py` | Sets up (`apply`) or removes (`remove --confirm SLUG`) one dedicated customer, from a spec the control centre prints and staff pipe over SSH. `--dry-run` prints every step and does nothing. Standard library only (step 8.5) |

**The shared cloud without Docker (ADR-060):**

1. Build the web app (`npm run build` in `frontend/`).
2. On this PC:

   ```
   python deploy/host.py bundle --version 1.0.0 --out dist
   ```

3. Copy the bundle to the server and unpack it once into `/root/acpos`.
4. Pipe the control centre's `manage.py host_spec SLUG --staff YOU` into `sudo python3 /root/acpos/deploy/host.py setup --acme-email … -`. Run it with `--dry-run` first.
5. Then run `sudo python3 /root/acpos/deploy/host.py release acpos-1.0.0.tar.gz`.

Later releases and rollbacks use `/srv/acpos/current/deploy/host.py`. That server's layout:

```text
/srv/acpos/
  host.json                       the installation's name and domain (no secrets)
  config/                         runtime.env, migrate.env, backup.env (mode 600, root only)
  releases/<version>/             backend/, frontend/, deploy/, venv/; HISTORY lists them
  current -> releases/<version>   the release in use (Caddy serves current/frontend)
  backups/<slug>/                 as below
  secrets/backup-storage.env      the off-server storage settings
  updates/                        the desktop update feed
/etc/systemd/system/acpos.service the API (gunicorn on 127.0.0.1:8000, sandboxed)
/etc/caddy/Caddyfile, sites/      HTTPS and the site
/etc/cron.d/acpos-<slug>          check-in, nightly backup, monthly restore check
```

**Layout on a VPS with Docker (dedicated customers; Docker returns later):**

```text
/srv/acpos/
  platform/compose.yml            Caddy and PostgreSQL (one each per VPS)
  proxy/Caddyfile, proxy/sites/   one site block per customer (and updates.caddy for the feed)
  frontend/<version>/             the static app, served by Caddy
  customers/<slug>/compose.yml    one backend per customer; runtime.env, migrate.env and backup.env (mode 600)
  backups/<slug>/files/           sealed backups (new/, kept/): only root and the backup job read them
  backups/<slug>/status/          status.json: the last backup and restore check, read by the backend
  updates/desktop/win32/x64/      the desktop app's update feed: test/ and stable/ (step 8.8)
  secrets/postgres_admin, secrets/backup-storage.env
/etc/cron.d/acpos-<slug>          the customer's daily check-in and nightly backup
/etc/cron.d/acpos-backup-drills   the month's restore checks, for every customer on the VPS
```

Each customer's backend shares a Docker network (`acpos_<slug>`) only with Caddy and PostgreSQL, never with another customer's containers.

**Not yet here:**
- Customer moves (8.7) come in a later step. Backups (8.6) are built except WAL archiving, and have only been run against stand-ins. Provisioning (8.5) is built, but has only been run as a dry run and against a stand-in for docker.
- Nothing in this folder has run on a server yet. The image is built and started by the `backend-image` GitHub workflow, and the whole bundle first runs on the staging VPS.

**Keeping versions current:**
- `python deploy_lock.py` (in `backend/`) rewrites `requirements.lock` from the versions installed in the development environment. Run it after upgrading a package. A test fails until you do.
- Image versions are changed only in `versions.json`.
