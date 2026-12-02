# 10 — Demo Hosting (SQLite, no Docker)

**Purpose:** let people test and demonstrate the system on one Windows PC or one small Linux server. A single Python process serves both the API and the built web app, and data is kept in one SQLite file.

**This is not the production setup.** Production uses PostgreSQL behind HTTPS (doc 07). Use only fictional data in a demo.

## 1. How it fits together

```text
Browser ──HTTP(S)──► [optional reverse proxy for HTTPS, e.g. Caddy]
                              │
                     python demo.py serve   (Waitress, multi-threaded)
                       ├─ /api/v1/…, /healthz, /readyz → Django API
                       ├─ /, /login/, /_next/…         → built frontend (frontend/out), via WhiteNoise
                       └─ backend/demo.sqlite3          ← all data
```

| Command (run in `backend/`) | What it does |
|---|---|
| `python demo.py serve` | Applies migrations and starts the server. `--seed` also creates demo data if it is missing. `--host 0.0.0.0` listens on the network; `--port` (or `$PORT`) sets the port (default 8000) |
| `python demo.py seed` | Creates the demo business and staff (skipped if it already exists) |
| `python demo.py reset --yes` | **Deletes all demo data** and creates a fresh demo business. Stop the server first |
| `python demo.py manage <command>` | Any `manage.py` command using the demo settings |

The demo business ("Demo Provisions", on the Business plan, Accra and Kumasi branches) has four accounts sharing one password:

| Account | Role | Sees |
|---|---|---|
| `owner@demo.test` | Business Owner | Everything |
| `manager@demo.test` | General Manager | Everything except ownership changes |
| `branch@demo.test` | Branch Manager | Kumasi branch only |
| `cashier@demo.test` | Cashier | Accra till only; no staff, audit or plan screens |

The password is `--password`, or `$DEMO_PASSWORD`, or randomly generated. It is printed once when the data is created and stored only as a hash.

## 2. Windows PC (local testing or a LAN demo)

Needs Python 3.12 and Node.js 22.

```powershell
cd "D:\POS Backend\frontend"
npm install
npm run build

cd "D:\POS Backend\backend"
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python demo.py serve --seed
```

Open http://localhost:8000. To let other devices on the same network try it, run `.\.venv\Scripts\python demo.py serve --host 0.0.0.0`, set `$env:ALLOWED_HOSTS = "localhost,127.0.0.1,<this PC's IP>"` first, and allow Python through Windows Firewall when prompted. Phones then open `http://<this PC's IP>:8000`.

## 3. Small Linux server (public demo)

Example layout: Ubuntu LTS, a user `acpos`, code in `/opt/acpos`, Caddy for automatic HTTPS. The demo has been run on Windows; these Linux steps use the same commands but have not yet been tried on a server.

```bash
# build the frontend (here, or on your PC and copy frontend/out/ across)
cd /opt/acpos/frontend && npm ci && npm run build

cd /opt/acpos/backend
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
DEMO_PASSWORD='choose-a-demo-password' .venv/bin/python demo.py seed
```

`/etc/systemd/system/acpos-demo.service`:

```ini
[Unit]
Description=Alfa Calix POS demo
After=network.target

[Service]
User=acpos
WorkingDirectory=/opt/acpos/backend
Environment=ALLOWED_HOSTS=demo.example.com
Environment=DEMO_BEHIND_HTTPS_PROXY=1
ExecStart=/opt/acpos/backend/.venv/bin/python demo.py serve --host 127.0.0.1 --port 8000
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

`/etc/caddy/Caddyfile` (Caddy obtains and renews the TLS certificate):

```text
demo.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

```bash
sudo systemctl enable --now acpos-demo
sudo systemctl reload caddy
journalctl -u acpos-demo -f      # JSON request logs
```

**Platform-as-a-service hosts** (Render, Railway, Fly.io and similar) also work if they give the app a **persistent disk** for the SQLite file. Without one, every restart erases the data. Use `python demo.py serve --host 0.0.0.0` as the start command; the host's `$PORT` is picked up automatically. Point `DATABASE_URL=sqlite:////data/demo.sqlite3` at the persistent volume.

## 4. Settings

| Variable | Default | Purpose |
|---|---|---|
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated host names the demo is reached by. **Required** for any other address |
| `DEMO_BEHIND_HTTPS_PROXY` | off | Set to `1` behind an HTTPS proxy: trusts `X-Forwarded-Proto`, redirects to HTTPS, sends HSTS |
| `DEMO_SIGNUP_OPEN` | on | Set to `0` to stop visitors creating their own businesses (demo accounts still work) |
| `DEMO_PASSWORD` | generated | Password given to the demo accounts by `seed` / `reset` |
| `DATABASE_URL` | `sqlite:///backend/demo.sqlite3` | Database location. Also how PostgreSQL will be switched on later |
| `SECRET_KEY` | generated once into `backend/.demo_secret_key` | Signing key. Keep the file private; changing it does not affect sign-ins (tokens are random) |
| `FRONTEND_DIST` | `frontend/out` | Where the built frontend is |
| `PORT` / `DEMO_PORT`, `DEMO_HOST` | `8000`, `127.0.0.1` | Listening address |
| `LOG_LEVEL` | `INFO` | Log verbosity |

## 5. Before putting a demo on the internet

- [ ] HTTPS in front (Caddy or similar) and `DEMO_BEHIND_HTTPS_PROXY=1`.
- [ ] `ALLOWED_HOSTS` set to the real host name only.
- [ ] A demo password that is not used anywhere else; share it only with intended testers.
- [ ] `DEMO_SIGNUP_OPEN=0` unless you want strangers to create businesses on your server.
- [ ] Only fictional data. The demo has no backups, no PostgreSQL protections (row-level security, restricted DB account) and runs as a single process.
- [ ] The server listens on `127.0.0.1` behind the proxy, not on a public port.

## 6. Upkeep

- **Backup:** stop the service, then copy `backend/demo.sqlite3` (and `.demo_secret_key`). While running, SQLite also keeps `demo.sqlite3-wal` and `-shm` files (WAL mode); stopping the service folds them back into the main file.
- **Update:** pull the new code, then run `npm run build` in `frontend/`, `pip install -r requirements.txt` in `backend/`, and restart the service. Migrations run on start.
- **Fresh start before a presentation:** stop the service, run `python demo.py reset --yes`, start it again.

## 7. Limits to know about

- SQLite serialises writes: requests queue for up to 20 seconds rather than fail. That is fine for a handful of testers and tills, not for load testing.
- Offline use: on `localhost` or over HTTPS, the app keeps working with no connection and syncs when it returns. Over plain HTTP on a LAN address, it works online only (browsers allow offline support only in secure contexts).
- After deploying a new build, open devices show "A new version of the app is ready"; reloading switches them over.
- `next build` downloads the web fonts once at build time (the server needs no internet at runtime).
- Moving to PostgreSQL later needs a `DATABASE_URL` and the PostgreSQL driver, plus the deferred PostgreSQL work (ADR-036 note). Docker packaging can follow.
