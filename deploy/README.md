# deploy/ — hosting bundle (Phase 8, doc 24, ADR-055)

| Path | What it is |
|---|---|
| `versions.json` | The images every VPS runs: Caddy, PostgreSQL, Python. Exact tags; the digests are pinned on first pull (step 8.5) |
| `images/backend/Dockerfile` | The backend image. It installs `backend/requirements.lock` (checksums required), runs gunicorn as user 10001 and reads every setting from the environment (`config/settings/production.py`) |
| `templates/` | Files that provisioning fills in per VPS and per customer: compose files, the Caddyfile and site blocks, and `runtime.env` |
| `render.py` | Fills the templates. It checks every value first and refuses rather than writing a half-filled file |
| `provision.py` | Sets up (`apply`) or removes (`remove --confirm SLUG`) one dedicated customer, from a spec the control centre prints and staff pipe over SSH. `--dry-run` prints every step and does nothing. Standard library only (step 8.5) |

**Layout on a VPS:**

```text
/srv/acpos/
  platform/compose.yml            Caddy and PostgreSQL (one each per VPS)
  proxy/Caddyfile, proxy/sites/   one site block per customer
  frontend/<version>/             the static app, served by Caddy
  customers/<slug>/compose.yml    one backend per customer; runtime.env and migrate.env (mode 600)
/etc/cron.d/acpos-<slug>          the customer's daily check-in with the control centre
  secrets/postgres_admin
```

Each customer's backend shares a Docker network (`acpos_<slug>`) only with Caddy and PostgreSQL, never with another customer's containers.

**Not yet here:**
- Backups (8.6) and customer moves (8.7) come in later steps. Provisioning (8.5) is built, but has only been run as a dry run and against a stand-in for docker.
- Nothing in this folder has run on a server yet. The image is built and started by the `backend-image` GitHub workflow, and the whole bundle first runs on the staging VPS.

**Keeping versions current:**
- `python deploy_lock.py` (in `backend/`) rewrites `requirements.lock` from the versions installed in the development environment. Run it after upgrading a package. A test fails until you do.
- Image versions are changed only in `versions.json`.
