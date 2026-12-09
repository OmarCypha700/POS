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
| `stock@demo.test` | Stock Clerk | Kumasi branch: receives transfers and counts stock (step 4.6) |

The password is `--password`, or `$DEMO_PASSWORD`, or randomly generated. It is printed once when the data is created and stored only as a hash.

## 2. Windows PC (local testing or a LAN demo)

Needs Python 3.12 and Node.js 22.

```powershell
cd "D:\POS\frontend"
npm install
npm run build

cd "D:\POS\backend"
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
| `FRONTEND_DIST` | `frontend/out` | Where the built frontend is. Set but empty: serve the API only (§8) |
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

## 8. PythonAnywhere (API) and Vercel (web app)

A public demo with no server of your own. PythonAnywhere runs the Django API on SQLite, and Vercel serves the built web app. The app calls the API across sites, which the API allows for the app's address only.

```text
Browser ──HTTPS──► YOURAPP.vercel.app             (the web app: static files only)
        ──HTTPS──► YOURNAME.pythonanywhere.com    (the API: deploy/pythonanywhere/wsgi.py → demo settings → SQLite)
```

**What is in the repository for this:**
- `deploy/pythonanywhere/wsgi.py`: the WSGI file to paste into PythonAnywhere;
- `deploy/pythonanywhere/acpos-demo.env.example`: its settings;
- `frontend/vercel.json`: Vercel's build and headers.

**Checked on this PC (8 Dec 2026):**
- The WSGI file ran as the API on one port and the built app on another.
- Signing in, reading the account and pulling data all worked across sites.
- Other sites are refused.
- The app showed the right message for a wrong password.

**It has not yet been tried on PythonAnywhere or Vercel themselves.** Their screens change, so if a step below doesn't match what you see, follow their help pages for the same thing.

**Before you start:** the code must be on GitHub (or similar), with everything committed. Both services take it from there. For a private repository, PythonAnywhere needs access to clone it; GitHub's help on deploy keys covers this.

### 8.1 PythonAnywhere: the API

In a **Bash console** on PythonAnywhere (replace the repository address with yours):

```bash
git clone https://github.com/YOU/POS.git ~/POS
python3.12 -m venv ~/acpos-venv
~/acpos-venv/bin/pip install -r ~/POS/backend/requirements.txt
cp ~/POS/deploy/pythonanywhere/acpos-demo.env.example ~/acpos-demo.env
nano ~/acpos-demo.env          # put in your PythonAnywhere name and your Vercel app's name
```

Create the database and the demo accounts. The commands read the same settings file:

```bash
cd ~/POS/backend
set -a; . ~/acpos-demo.env; set +a
~/acpos-venv/bin/python demo.py manage migrate
~/acpos-venv/bin/python demo.py seed --password 'CHOOSE-A-NEW-ONE'
```

Use a new password that you use nowhere else.

On the **Web** tab:
1. Add a new web app, choose **Manual configuration** and **Python 3.12**.
2. Set the **virtualenv** to `/home/YOURNAME/acpos-venv`.
3. Open the **WSGI configuration file** it links to. Replace everything in it with the contents of `deploy/pythonanywhere/wsgi.py`.
4. Turn on **Force HTTPS**. Leave `DEMO_BEHIND_HTTPS_PROXY` unset: PythonAnywhere handles HTTPS itself.
5. **Reload** the web app. Then open `https://YOURNAME.pythonanywhere.com/readyz`: it should say ready. The site's front page shows "Not found", which is expected: the app is on Vercel.

### 8.2 Vercel: the web app

1. Create a new project from the repository. Set the **Root Directory** to `frontend`. `vercel.json` sets the build (`npm run build`, output `out`).
2. In the project's settings, choose **Node.js 22**.
3. Add the environment variable **`NEXT_PUBLIC_API_BASE_URL`** = `https://YOURNAME.pythonanywhere.com` (no trailing slash).
4. Deploy. Your app's address (e.g. `https://YOURAPP.vercel.app`) must match `CORS_ALLOWED_ORIGINS` in `~/acpos-demo.env`. If it differs, correct the file and **Reload** on PythonAnywhere.

The API address is built into the app. If you change it, redeploy on Vercel.

### 8.3 Upkeep

- **Fresh start before showing it:** in a Bash console, load the settings as above, run `~/acpos-venv/bin/python demo.py reset --yes --password '...'`, then **Reload** the web app.
- **Updating:**
  - On PythonAnywhere: `git pull`, `pip install -r requirements.txt`, then `demo.py manage migrate`, then **Reload**.
  - On Vercel: it rebuilds on every push.
- **Logs:** the error and server logs are linked from the Web tab.

### 8.4 Limits on these services

- **Free PythonAnywhere accounts can reach only some outside sites.** The demo uses the pretend payment provider (`PAYMENTS_FAKE_PROVIDER=1`), so Paystack is not needed. Free web apps also have to be renewed from time to time. Check PythonAnywhere's current terms for both.
- SQLite on PythonAnywhere is fine for a handful of testers. Don't load-test it.
- Both sites are HTTPS, so the app keeps working offline and syncs when the connection returns (§7).
- With sign-up closed (`DEMO_SIGNUP_OPEN=0`), the sign-in page tells new visitors to ask the owner for an account. The words are written for a shop's own server.
- Everything in §5 still applies: fictional data only, a password used nowhere else, no backups.

## 9. PythonAnywhere only (API and web app on one site)

This is simpler than §8: one address, and no cross-site settings. The same WSGI file serves the API and the built web app, the way `demo.py serve` does on a PC. PythonAnywhere may not have a recent enough Node.js, so the web app is built on your PC and uploaded. It is about 4 MB.

Neither this nor §8 has been tried on PythonAnywhere itself yet. This one uses the same settings as the local demo.

**On your PC.** Build the app without `NEXT_PUBLIC_API_BASE_URL`, so it talks to the site it is loaded from. Then zip it:

```powershell
cd D:\POS\frontend; npm run build
```

```powershell
Compress-Archive -Path D:\POS\frontend\out\* -DestinationPath D:\POS\frontend\out.zip -Force
```

**On PythonAnywhere:**
1. In a Bash console, clone the repository, make the virtualenv, install the packages and copy the settings file, as in §8.1.
2. Edit `~/acpos-demo.env`. **This is what differs from §8:**
   - `ALLOWED_HOSTS=YOURNAME.pythonanywhere.com`;
   - **delete** the `CORS_ALLOWED_ORIGINS` line (there is no second site);
   - `FRONTEND_DIST=/home/YOURNAME/POS/frontend/out`.
3. Upload `out.zip` to `/home/YOURNAME/POS/frontend/` from the **Files** tab, then unpack it:

   ```bash
   cd ~/POS/frontend && unzip -o out.zip -d out && rm out.zip
   ```

4. Create the database and the demo accounts, as in §8.1 (`migrate`, then `seed --password '...'`). Use a new password that you use nowhere else.
5. On the **Web** tab, do the same as §8.1:
   - add a new web app with **Manual configuration** and **Python 3.12**;
   - set the virtualenv;
   - paste `deploy/pythonanywhere/wsgi.py` into the WSGI configuration file;
   - turn on **Force HTTPS**;
   - **Reload**.
6. Open `https://YOURNAME.pythonanywhere.com`: you should see the sign-in page.

**Updating:**
- **New web app:** rebuild on your PC, then zip, upload and unzip again.
- **New backend code:** `git pull`, then `pip install -r requirements.txt` and `demo.py manage migrate`.
- **Either way:** **Reload** on the Web tab afterwards.

Fresh start, logs and limits are as in §8.3 and §8.4.
