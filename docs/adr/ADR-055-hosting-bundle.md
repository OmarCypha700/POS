# ADR-055: Hosting bundle for dedicated and shared-cloud installations

**Status:** **Accepted** by the product owner on 8 Dec 2026. Proposed in step 8.0. It follows the accepted doc 24 defaults D8-1 to D8-4.

**Amended by ADR-060 (9 Dec 2026):** the launch runs one shared-cloud installation directly on Ubuntu, without Docker, to keep things simple while the core functions are tested. Caddy, PostgreSQL 18, gunicorn and the lock file from this ADR are unchanged. The Docker bundle described here stays in the repository and is **planned to return**: the owner considers containers essential for robustness, and their return gets its own ADR.

## Problem
Doc 07 §4 describes per-customer stacks on a shared VPS, but nothing deployable exists yet. Choices left open:
- the proxy (Traefik or Caddy);
- the PostgreSQL version;
- the application server on Linux;
- the base images;
- how dependencies are pinned.

## Decision
- **The VPS:** Ubuntu **26.04 LTS**, released 23 April 2026 with standard support to 2031. It runs Docker Engine and Compose from Docker's own packages. That is open-source software and needs no Docker Desktop licence.
- **One Caddy 2 proxy per VPS.** It has automatic HTTPS and one generated site block per customer. Caddy is already used for the trial server's HTTPS.
- **One PostgreSQL 18 server per VPS**, from the official image, listening only on a private network. There is one database per customer.
  - **PostgreSQL 19 was released on 19 November 2026.** We stay on 18 for the first customers, because it is what development and the local server run and it is supported to late 2030.
  - The move to 19 is reviewed after 19.2. It is an upgrade with its own rehearsal: 19's release notes list dump-compatibility changes.
- **Backend image:** `python:3.12-slim`, matching development (Python 3.12.7) and supported to October 2028. The image:
  - runs as a non-root user;
  - serves with **gunicorn**, while waitress stays for the Windows local server;
  - is byte-compiled at build time (no `collectstatic`: the API serves no static files; Caddy serves the app);
  - takes settings only from environment variables.
- **The frontend:** the static export, served by Caddy. There is no Node.js at run time.
- **Per-customer compose file** generated from a template, with:
  - pinned image digests;
  - `cpus`, `mem_limit` and `pids_limit`;
  - its own network plus the proxy network.
- **`requirements.lock`** with exact versions and hashes for images. `requirements.txt` stays the human-edited list.
- **`manage.py check --deploy` must be clean** in the production settings, and a test enforces this.
- No Celery or Redis (ADR-044). Nightly work runs as management commands from the host's scheduler.

## Alternatives considered
1. **Traefik:** capable, but its label-driven configuration is harder to generate and review than a Caddyfile, and we already know Caddy.
2. **PostgreSQL 19 from the start:** newer features, but only three weeks old, and it would differ from development and the local server.
3. **Kubernetes:** too much to run and secure for a handful of VPSes.
4. **Waitress on Linux too:** it works, but gunicorn is the common Linux choice, with worker recycling and better-known tuning.

## Consequences
- Containers can't run on this PC (no Docker). The bundle is tested by template-rendering tests here and by real runs on the staging VPS.
- Doc 07 §4.1 is updated: Caddy, and PostgreSQL 18 instead of 16/17.
