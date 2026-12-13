# Alfa Calix Control Centre

Staff-only system for running hosted customers (ADR-058, Phase 8 step 8.3). It is a separate
Django project with its own database. It shares no code with the POS, and import-linter
checks this.

**Holds:**
- customers;
- installations;
- the VPS inventory;
- support notes;
- installation secrets (sealed);
- plan terms, the signed licences issued and the installations' check-ins;
- an append-only staff log.

**Never holds:** sales, products, shoppers or any shop's own records.

## Sign-in

Every staff account needs a password (at least 14 characters) and a code from an authenticator app. A password alone never signs in.
- Five failed attempts lock the account for 15 minutes.
- Each code works only once.
- Sessions last at most 8 hours, and end when the browser closes.

Staff are added on the control centre's server, never through a web page:

```
python manage.py add_staff ama --email ama@example.com --role operations
python manage.py reset_staff_code ama      # lost or new phone
```

The command asks for the password; it is never passed as an argument. It then shows the authenticator key once, and the account works only after a code from the phone is entered.

**Roles:**

| Role | Can do |
|---|---|
| `support` | Look at customers, installations and VPSes, add support notes, and read the staff log |
| `operations` | Everything `support` can, plus add and change records and store and show secrets |
| `admin` | Everything, including switching staff accounts off |

Nothing is ever deleted from the admin pages. Installations move between states instead. Leaving starts the 90-day hold (D8-6), and removal is done by a deprovisioning job (later step), which needs a second staff member.

## Secrets

Secrets are sealed with AES-256-GCM using a key file kept outside the database (`VAULT_KEY_FILE`). Each value is bound to its installation and name, so a sealed value copied to another record won't open.

The admin never shows a value. Showing one needs:
- the `operations` or `admin` role;
- a **new** code from the authenticator app;
- a reason.

Every showing is written to the staff log.

```
python manage.py vault_key create    # first time
python manage.py vault_key add       # new current key
python manage.py vault_key rotate    # re-seal everything with it
python manage.py vault_key check     # prove every value opens
```

**Back up the key file apart from the database.** Without it, nothing stored can be opened.

## Licences and check-ins (step 8.4, ADR-057)

**Signing.** Licences are signed with Ed25519, using a key file kept outside the database (`LICENCE_KEY_FILE`). The POS checks them offline with public keys built into the app.

```
python manage.py licence_key create    # once, on the control centre's server (step 8.5)
python manage.py licence_key public    # the lines for backend/apps/subscriptions/licence_keys.py
python manage.py licence_key add       # the next key: ship its public key in a POS release FIRST
```

**Plan terms.** Each plan's limits are on the **Plan terms** page (admins only). They start from the POS's placeholder values, and every licence carries the values as they are when it is signed.

**Check-in.** An installation checks in with its own token:

```
python manage.py installation_token kumasi-mart     # shown once; goes into CONTROL_CENTRE_TOKEN
```

- It posts `/api/check-in` once a day with its health and nothing else (`contracts/control-centre/check-in.v1`), and gets its licence back.
- An active local or dedicated installation is given a new 45-day licence once a day.
- A suspended or leaving installation gets no new licence. The last one runs out, then the POS's 30 days' grace start. **Selling never stops.**
- The check-in address stays reachable when staff pages are limited to known networks.

**Licence files.** For a new local server, or a site with no internet:

```
python manage.py issue_licence kumasi-mart --out kumasi.licence
```

Staff can also choose **Issue a licence now** on the installations list.

## Provisioning and removal (step 8.5, ADR-058)

The control centre never connects to a VPS. On **this server**, a staff member prints a spec and pipes it over SSH to `deploy/provision.py` on the customer's VPS. Each command asks for a **new authenticator code** and is logged.

```
python manage.py provisioning_spec kumasi-mart --staff ama | ssh vps-a sudo python3 /srv/acpos/deploy/provision.py apply --dry-run -
python manage.py provisioning_spec kumasi-mart --staff ama | ssh vps-a sudo python3 /srv/acpos/deploy/provision.py apply -
```

- The first run makes the installation's secrets and seals them in the vault. Later runs reuse them, so running it again is safe.
- It refuses to print to a screen: the spec holds secrets.
- **The owner's first password** is among them. Show it on the secret's page (new code and reason) and give it to the owner by phone. They change it after signing in.
- When the HTTPS check passes, mark the installation **Active**.

**Removal needs two people**, once the installation has been leaving for 90 days:

```
python manage.py removal request kumasi-mart --staff ama --reason "Contract ended on ..."
python manage.py removal confirm 1 --staff kofi          # someone else, after the hold
python manage.py removal spec 1 --staff kofi | ssh vps-a sudo python3 /srv/acpos/deploy/provision.py remove --confirm kumasi-mart -
python manage.py removal finish 1 --staff kofi           # deletes its secrets and token
```

`removal cancel ID` and `removal list` are there too. `provision.py remove` also deletes the customer's backups.

## The shared cloud's spec (ADR-060)

```
manage.py host_spec SLUG --staff YOU | ssh SERVER sudo python3 \
    /root/acpos/deploy/host.py setup --acme-email OPS@EXAMPLE --dry-run -
```

This is for an installation whose deployment is `shared`. It hands over the secrets from the vault: no licence and no first owner, because businesses sign up. It needs a fresh code, like `provisioning_spec`, and re-running it hands over the same secrets.

## What needs attention (step 8.6)

```
python manage.py attention
```

It lists the running installations with:
- no check-in for 26 hours;
- a backup older than 26 hours (or none reported);
- a restore check that failed, or none in the last quarter (dedicated installations).

It exits 1 when there is anything, so a scheduler can raise it. Email alerts come later (D8-10).

## Running it here

It uses the backend's virtual environment, which has the same pinned packages:

```
..\backend\.venv\Scripts\python manage.py migrate
..\backend\.venv\Scripts\python manage.py vault_key create
..\backend\.venv\Scripts\python -m pytest
..\backend\.venv\Scripts\lint-imports
```

Development uses `cc-dev.sqlite3` and `.dev-vault.key`, and git ignores both.

To run the tests on PostgreSQL, set `CC_DB=postgres` and `DATABASE_URL`.

Production settings (`cc.settings.production`) need:
- `SECRET_KEY`;
- `ALLOWED_HOSTS`;
- `DATABASE_URL`;
- `VAULT_KEY_FILE`;
- `LICENCE_KEY_FILE`;
- `STATIC_ROOT`;
- `PUBLIC_URL` (https: installations check in there);
- `CONTRACTS_DIR` (when not beside the code).

They refuse to start without them. `STAFF_ALLOWED_NETWORKS` (comma-separated) optionally limits access to known networks. `BACKEND_IMAGE` names the POS image without its tag (the installation's version is the tag).
