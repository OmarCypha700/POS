# ADR-058: Control centre

**Status:** **Accepted** by the product owner on 8 Dec 2026. Proposed in step 8.0. It details ADR-029 and doc 07 §9 and follows D8-6, D8-7 and D8-10.

## Problem
Staff need one place to manage customers, installations, licences, VPSes, provisioning, backups and support. That place holds every customer's secrets, so it is the most valuable target we run.

## Decision
- **A separate Django project** in `control-centre/` with its own database, settings and deployment. It imports nothing from `backend/apps`, and import-linter checks this. Shared formats, such as the licence and heartbeat, are JSON Schemas in `contracts/`.
- **Staff only:** a password plus a required authenticator-app code (TOTP) for every account, and no sign-up. It can optionally be limited to known IP addresses.
  - The TOTP code is written for the control centre alone. Customer two-step sign-in (ADR-051) stays paused and is not reused.
- **Holds:**
  - customers;
  - installations (deployment, VPS, domain, version, plan);
  - licences;
  - the VPS inventory;
  - jobs and their logs;
  - backup and drill results;
  - heartbeats;
  - support notes;
  - an append-only staff audit log.
- **Never holds** sales, products, customers' customers or anything transactional. The heartbeat schema allows only:
  - version;
  - health;
  - backup age;
  - licence state;
  - counts of devices and businesses.
- **Secrets** (customer database passwords, backup keys) are encrypted with a key kept in a file outside the database.
- **Only outbound from installations.** Heartbeats are sent and licences fetched. The control centre never connects into a customer's stack, and POS work never waits for it.
- **Two-person rule:** deprovisioning and deleting data after the 90-day hold (D8-6) need a second staff member's confirmation.
- **Alerts:** sent by email to one address chosen by the owner (D8-10).

## Alternatives considered
1. **An admin area inside the POS:** mixes staff power with customer data, which is exactly what ADR-029 avoids.
2. **A third-party admin product:** it would still hold secrets, with less control over what it stores.

## Consequences
- One more Django project to update and test. It reuses the same toolchain and checks (ruff, pytest, import-linter).
- It is hosted on its own VPS or container, apart from customer stacks.

## Implementation status (step 8.3, 8 Dec 2026)
Built in `control-centre/`:
- **Sign-in:** staff sign in with a password plus an authenticator code. The code check is written in-house (RFC 6238) and tested against the RFC's published values, so no package was added.
- **Records:** customers, installations, the VPS inventory and support notes.
- **Staff log:** append-only, enforced by database triggers, and chained by hash.
- **Secrets:** sealed with AES-256-GCM using a key file outside the database.
- **Network limit:** optional, set with `STAFF_ALLOWED_NETWORKS`.

`import-linter` checks that nothing is imported from the POS. 70 tests pass on SQLite and PostgreSQL 18.

**Still to come:**
- backup status (8.6);
- email alerts.

## Implementation status (step 8.5, 8 Dec 2026)
- **Provisioning keeps the outbound-only rule.** The control centre prints a spec (`provisioning_spec`), and staff pipe it over SSH to `deploy/provision.py` on the VPS. The control centre holds no SSH keys and never connects to a VPS or an installation.
- **Secrets** are generated once into the vault and reused on every re-run.
- **The two-person rule** is enforced in the service and in the database (a check constraint). Removal is asked for by one staff member and confirmed by another, only after the hold ends. Each step needs a new authenticator code, and finishing deletes the installation's secrets and check-in token.
- **Difference:** removal is done with `manage.py removal` on the control centre's server, not through admin pages, because each step needs a code. The admin shows removals read-only.
- Licences and check-in were built in step 8.4 (see ADR-057).

