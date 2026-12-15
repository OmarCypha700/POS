# 17 — Local Multi-Till Server: Runbook

**Status:** Steps 4B.1–4B.3 (5 Dec 2026). Covers installing a local server on a Windows PC, running it as Windows tasks, HTTPS for the tills, backups, restore, updates and removal.

**On a new server PC, in this order:** §1 get the PC ready → §2 settings → §3 set up the business → §7 certificates → §8 install → §7 step 3 on each till → check with `status` (§4). To prove a new install with two tills, follow doc 18.

A local server is the same system as the cloud, in `local` mode: one business, on the shop's own network, on PostgreSQL. Tills are the normal app, opened at the server's address. When the server is down, each till keeps selling into its outbox and sends everything when it is back (ADR-037).

## 1. What the server PC needs

- Windows 10 or 11 on a PC used only as the shop's server: 4 GB RAM is enough (8 GB recommended), 64 GB disk or more. The app needs about 85 MB of memory, PostgreSQL a few hundred MB (spike S7).
- PostgreSQL (Windows installer from postgresql.org), with its service set to **Automatic** on the server PC.
- Python 3.12 installed **for all users** (the installer's "Install for all users" option, so it goes in `C:\Program Files`), the program folder (for example `D:\POS`) with `backend\.venv` made with that Python and the backend's packages (`requirements.txt`), and the built app (`frontend\out`). The server runs as a Windows account that cannot read a Python inside someone's user folder.
- Caddy (`caddy.exe`, [caddyserver.com](https://caddyserver.com), Apache 2.0 licence) in `tools\caddy\` in the program folder, or set `CADDY_EXE`.
- A **second disk or USB drive** for backups. A backup on the same disk as the database does not survive that disk failing.
- A fixed LAN address (a reservation in the router; `install` shows the address and the network card's MAC to reserve) and a UPS. `install` sets the PC never to sleep while plugged in.
- Windows must treat the shop's network as **Private** (Settings → Network → Properties); `install` warns if it is Public.

## 2. Settings

Set these as environment variables (or in `backend/.env`, which is never committed):

| Variable | Example | Meaning |
|---|---|---|
| `DATABASE_URL` | `postgres://acpos:<password>@localhost:5432/acpos` | **Required.** The server's database; a local server refuses anything but PostgreSQL |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Addresses tills open the server by. The addresses given to `certificates` are added automatically |
| `BACKUP_DIR` | `E:\POS-backups` | The backup folder, on the second drive. Default: `POS-backups` beside the project folder |
| `BACKUP_KEEP` | `14` | How many nightly backups are kept (doc 07 §7) |
| `PG_BIN` | `C:\Program Files\PostgreSQL\18\bin` | Where `pg_dump` and `pg_restore` are. Found automatically in a standard install |
| `SECRET_KEY` | | Optional. Otherwise made once and kept in `backend/.local_secret_key` |
| `LOCAL_TLS_DIR` | `D:\POS-data\tls` | Where `certificates` keeps the shop's certificates (§7). Default: `backend\.local_tls`. Back it up with the database: it holds the shop's authority key |
| `LOCAL_LOG_DIR` | `D:\POS-data\logs` | The server's and Caddy's logs. Default: `backend\logs` |
| `CADDY_EXE` | `D:\POS\tools\caddy\caddy.exe` | Where Caddy is. Default: `tools\caddy\caddy.exe` in the program folder |
| `CONTROL_CENTRE_URL` | `https://cc.example.com` | Where the server checks in once a day (step 8.4). Unset: no check-in |
| `CONTROL_CENTRE_TOKEN` | | This server's check-in token, from Alfa Calix (`installation_token` in the control centre). Keep it secret |
| `LOCAL_BEHIND_HTTPS` | `0` | Normally left unset: on once certificates exist. Then the server trusts the HTTPS front on this PC to say a request came over HTTPS |

## 3. Set up (once)

1. Create an empty database and a database user for it in PostgreSQL (pgAdmin or `psql`).
2. Build the app: `cd frontend; npm run build`.
3. Create the tables and the shop's business:
   ```powershell
   cd D:\POS\backend
   .\.venv\Scripts\python localserver.py setup --business "Kofi Stores" --owner "Kofi Owusu" --email kofi@example.com
   ```

   It asks for the owner's password twice (or reads `LOCAL_OWNER_PASSWORD`) and never shows it. Other options: `--phone`, `--branch`, `--register`, `--currency`, `--timezone`.

   Add `--business-type` (`shop`, `supermarket`, `wholesale`, `pharmacy`, `takeaway`, `services` or `other`) to start with only that type's features switched on. Without it, all of them start on. The owner changes them later in Settings → Features.

   **The plan.** Once the app ships the control centre's licence key (step 8.5), the plan comes from a **licence file** from Alfa Calix: `--licence D:\kofi.licence`. Until then, licences are off, and the plan is **Business** unless `--plan` says otherwise (decision D-B3), as before. See §13.
4. Nobody can create a business from the app's sign-up screen on a local server, not even the first one: someone else on the network could otherwise get there first. A second `setup` is refused.
5. The owner then signs in on any till and adds the staff in **Staff → Add a person** (each with their own sign-in, role and tills).

## 4. Run

Once installed (§8) the server runs by itself with Windows. To run it by hand instead (for a test):

```powershell
.\.venv\Scripts\python localserver.py serve --host 0.0.0.0 --port 8000
```

It applies any new database changes, then serves the app and the API on `127.0.0.1:8000`, this PC only. The HTTPS front (§7) faces the shop's network. (`--host 0.0.0.0` makes the server itself listen on the network over plain HTTP: tills then work only while it answers, so use it only for testing.)

Check it at any time:

```powershell
.\.venv\Scripts\python localserver.py status
```

It shows the database, the business and its plan, whether the app is built, the HTTPS certificate (its addresses and expiry; **RENEW NOW** in its last 30 days), and the backups: how many, how old the newest is (**OVERDUE** after 26 hours) and the free space on the backup drive. It ends with **All good.** or **Needs attention.**

## 5. Back up

```powershell
.\.venv\Scripts\python localserver.py backup
```

- Safe while the tills are selling: the backup is one consistent snapshot of the database.
- Each backup is two files in `BACKUP_DIR`: `acpos-backup-<date-time>.dump` and a `.json` file beside it with the dump's checksum and every business total at that moment (the same totals as the data export, doc 06 §10).
- The newest 14 are kept; older ones are deleted. Safety copies made before a restore are never deleted automatically.
- `install` (§8) runs it every night (02:00 unless `--backup-at`); the last run's output is in `logs\backup-last.log`. If a night is missed, `status` says OVERDUE after 26 hours.
- Copy backups off the premises now and then (another drive kept elsewhere). The data export (owner, **Settings → Download my data**) is a second, portable copy.
- An audit export (**Audit log → Download the audit log**) can be checked on the server with `python localserver.py manage verify_audit <zip>`, or anywhere with Python using the `verify_audit.py` inside it.
- Two-step sign-in (step 5.5) is paused for now, so nothing here needs its key file and `reset_two_step` has nothing to do. When it is switched back on: its keys are encrypted with a key made from `backend\.local_secret_key` (or `MFA_KEY` in `backend\.env`); the nightly backup holds only the database, so copy that file off the PC once; and if the last owner loses both their phone and their recovery codes, `python localserver.py manage reset_two_step <email or phone>` turns it off for them.
- After 10 wrong passwords in a row an account waits 15 minutes; an owner or general manager can let them in sooner from **Staff** (step 5.6).

## 6. Restore

Only to recover from a failure (broken disk, damaged database, wrong data imported):

1. Stop the server: `localserver.py stop` (as administrator), and anything else using the database. A restore refuses to start while something is connected.
2. Run:
   ```powershell
   .\.venv\Scripts\python localserver.py restore E:\POS-backups\acpos-backup-<date-time>.dump
   ```
   Type `RESTORE` to confirm.
3. It checks the file's checksum (a damaged file is refused and nothing changes), **backs up the current data first** (`acpos-before-restore-<date-time>.dump`), replaces the database, then compares every business total with those recorded in the backup. It ends with **Restored. Every business's totals match the backup.** If the totals differ it says so: do not start the server; restore the safety copy or ask for support.
4. Start the server: `localserver.py start` (as administrator).

**What a restore loses:** everything recorded after the backup was made, including sales the tills had already sent (the tills do not send them again). Those records are still in the safety copy made in step 3. Tills that were first signed in after the backup must sign in again.

## 7. HTTPS for the tills

A till can open the app with no connection to the server, and sign manager approvals offline, only on a secure address (spike S7). So tills reach the server over HTTPS. A public certificate would need the internet, so each shop has **its own certificate authority**, made on the server PC. Each till installs the authority's certificate once.

The authority can vouch only for the shop's own names, `localhost` and private network addresses (192.168.x.x, 10.x.x.x, 172.16–31.x.x): it cannot be used to imitate any other website, even if its key were stolen. Its key never leaves the server PC.

1. Make the certificates, naming every address tills will use (the fixed LAN address, and a name if the router gives one):
   ```powershell
   .\.venv\Scripts\python localserver.py certificates --ip 192.168.1.10 --name pos.local
   ```
   It prints the authority's **fingerprint**; write it down. It also writes a `Caddyfile` for the HTTPS front. The server certificate lasts 800 days (Apple devices accept no more than 825); `status` warns 30 days before it ends. Run the same command again to renew or to add an address: the authority is kept, so tills need nothing new. A new **name** outside the authority needs `--new-authority`, and then every till installs the new certificate.
2. The HTTPS front, Caddy, runs as a Windows task once installed (§8); after making new certificates, `localserver.py stop` then `start`. Caddy serves HTTPS on port 443. On plain HTTP (port 80) it serves only the connect page and sends everything else to HTTPS. (To try it without installing: `tools\caddy\caddy.exe run --config <LOCAL_TLS_DIR>\Caddyfile --adapter caddyfile`, and allow it on **private networks only** when Windows Firewall asks.)
3. On each till, open `http://<server address>/connect/` (or scan the QR code on that page from another device). It gives the shop's certificate, its fingerprint to compare, and the steps for Windows, Android and iPhone. Then open `https://<server address>/` and install the app from the browser.

## 8. Install (runs with Windows)

Open PowerShell with **Run as administrator**, then:

```powershell
cd D:\POS\backend
.\.venv\Scripts\python localserver.py install --dry-run
.\.venv\Scripts\python localserver.py install
```

`--dry-run` shows every step and changes nothing. `install` refuses, and changes nothing, until the business, the built app, the certificates and Caddy are all in place. It then:

- adds four tasks to Task Scheduler, in the folder **AlfaCalixPOS**:
  - **App** (the server) and **HTTPS** (Caddy) start with Windows, before anyone signs in, and restart within a minute if they stop;
  - **Backup** runs every night;
  - **CheckIn** runs at 10:00 each day (§13). Its last output is in `check-in-last.log`;
- runs them as **LOCAL SERVICE**, a built-in Windows account with few rights, not as an administrator. It may read the program and the certificates, and write only the logs and backups folders;
- opens ports 80 and 443 in Windows Firewall for Caddy only, on **private networks** and the **local subnet** only. The app server itself listens on this PC only;
- sets the PC never to sleep or hibernate while plugged in;
- starts the server and HTTPS, and shows the addresses tills open, the network (with the address to reserve in the router), and anything left to do (a Public network, PostgreSQL not set to start Automatically).

Wait a minute, then run `localserver.py status`: the **Tasks** line shows App and HTTPS **Running**. Logs are in `backend\logs` (`LOCAL_LOG_DIR`): `app.log` (the server) and `https.log` (Caddy errors), each kept to 5 files of 10 MB.

Run `install` again at any time to repair, or after changing settings (the backup time with `--backup-at 03:00`). Stop and start the server with `localserver.py stop` and `localserver.py start` (as administrator).

## 9. Update to a new version

1. Put the new version of the program in place, keeping `backend\.env`, `backend\.venv`, `backend\.local_secret_key`, `backend\.local_tls` and `backend\logs`, and build the app (`cd frontend; npm run build`).
2. As administrator:
   ```powershell
   .\.venv\Scripts\python localserver.py update
   ```
   It stops the server, makes a backup (`acpos-before-update-<date-time>.dump`, never deleted automatically), installs the packages, updates the database and starts the server again.
3. If the database update fails, it **restores the backup** (the data is exactly as before the update) and leaves the server stopped. Put the previous version back, then `localserver.py start`, and tell support.

## 10. Remove

As administrator: `localserver.py uninstall`. It removes the three tasks and the firewall rule. **The database, backups, certificates, logs and program are kept**; `install` puts the server back. To remove everything, also uninstall PostgreSQL (after copying the backups somewhere safe) and delete the program folder.

## 11. Payments through a provider (step 6.3)

Only for a business whose plan includes provider payments and whose owner has connected an account (**Payment account** in the app).

- **A local server confirms payments by its own check only.** Paystack sends webhooks only to a public https address, and a server on the shop's network has none. The app shows a warning under the webhook address when this is so. Nothing is lost: while a till waits, the server asks Paystack itself every few seconds, and a payment counts only when that check confirms it (webhooks never decide anyway).
- **The server needs the internet to take these payments.** When it has none, the till cannot ask; the cashier takes the payment another way (cash, or MoMo recorded by hand). A sale is never blocked.
- **Run `check_payments` on a schedule**, so a customer who approved after the till stopped waiting still shows as paid, and payments with no answer expire after 24 hours. Since step 6.4 it also sends approved refunds the provider could not be reached for, and checks refunds still being processed. Every 15 minutes while the shop is open is enough. As administrator, once:
  ```powershell
  schtasks /Create /TN "ACPOS check payments" /SC MINUTE /MO 15 /RU SYSTEM /TR "D:\POS\backend\.venv\Scripts\python.exe D:\POS\backend\localserver.py manage check_payments"
  ```
  (Use the program folder of your install.) `install` does not add this task yet; `uninstall` does not remove it: remove it with `schtasks /Delete /TN "ACPOS check payments"`.
- Such payments then appear on **Payments** as "paid, not used"; a manager attaches each to its sale.

## 12. Tested (steps 4B.1–4B.3, 5 Dec 2026)

On this PC: a fresh database; `setup` in 9 seconds; the sign-up screen refused; the owner signed in on two tills and sold 100 sales over the network; `backup` while the server was running (0.4 MB); 20 more sales; `status` all good; `restore` refused while the server ran; with the server stopped, `restore` gave back exactly the backup (120 sales → 100, totals identical, the 120-sale state kept in the safety copy); the server started again, the owner signed in in the browser and the reports showed the restored sales plus new ones.

HTTPS (4B.2), on this PC: certificates for `pos.local` and the PC's LAN address; Caddy in front of the server; a client trusting only the shop's authority connected over TLS 1.3 by the address, by the name and by `localhost`; a client trusting only the public authorities refused it; plain HTTP moved to HTTPS (308) except the connect page, which served the QR code, the fingerprint and the certificate file (identical to the authority's); the server saw HTTPS requests as secure (HSTS header sent); `status` "All good" with the certificate's expiry. Not yet tried: installing the certificate on a second device and opening the app offline from it (step 4B.4).

Installer (4B.3), on this PC: `install --dry-run` on the trial server listed every step; Windows' own Task Scheduler accepted the three task definitions (as LOCAL SERVICE, no time limit and restart every minute for App and HTTPS, 2 hours for Backup); Caddy accepted the Caddyfile with its log; the server wrote its log file; `status` showed the Tasks line. In the tests, a failed database update put the data back exactly as before. **Not yet done: a real install as administrator, and an install on a clean PC from this runbook alone.**

## 13. Licence and daily check-in (step 8.4, ADR-057)

Once the app carries the control centre's licence key, the server runs on the plan its **licence** gives. The licence is a small signed file the server checks itself, with no internet needed. Until that release, licences are off and nothing here applies.

- **Each day** the **CheckIn** task sends Alfa Calix the server's health and nothing else:
  - the version;
  - whether the last backup is recent;
  - the licence state;
  - how many tills and businesses it has.

  No sales, products, people or names are sent. It gets the current licence back. Run it by hand with `localserver.py check-in`.
- **No internet?** Install a licence file from Alfa Calix with `localserver.py manage install_licence D:\kofi.licence`. A file that isn't genuine, or is for another server, is refused, and the licence in force stays.
- **A licence never stops a sale.**
  - It is valid for 45 days and renewed daily while the shop is a customer.
  - After it runs out there are **30 days' grace**: everything works, and owners and managers see a notice.
  - After that, **adding staff, branches and tills pauses**.
  - Selling, refunds, shifts, reports, exports and adding a replacement phone always work.
- Setting the computer's clock back doesn't help: the server remembers the latest time it has seen.
- `localserver.py status` shows a **Licence** line.
