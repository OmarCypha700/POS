# Spike S7 — Local multi-till server (ADR-018, ADR-037)

**Date:** 5 December 2026 · **Status:** Done. The product owner accepted the three recommendations on 5 Dec 2026 (doc 16 §11).

## Question

How should a shop with several tills run the system on its own network, so that the tills keep selling together when the internet is down, and each till keeps selling when that local server is down (exit criterion 4)? How is the server installed, how do the tills trust it, and what does it need?

## What was tested (on this PC, Windows 11, PostgreSQL 18)

The backend ran in **`local` mode** (`DEPLOYMENT_MODE=local`) on its own PostgreSQL database, served by waitress (8 threads) with the built app, exactly as the demo serves it. Two tills sold through it over HTTP.

| Check | Result |
|---|---|
| Fresh database: create the tables | 9 seconds |
| First start: the sign-up screen creates the shop's business | Works, with no cloud: sign-up is allowed only while the server has no business |
| A second business on the same server | Refused (`signup_closed`), as intended |
| The new business's plan | **Free Mobile**, so a second till hit the device limit. A local server has no cloud sign-up to choose a plan: the installer must set it (§6, D-B3) |
| Two tills, 250 sales each at the same time (2 products a sale) | **First run: one server error.** PostgreSQL stopped a **deadlock**: one sale held stock for item X and the change counter and waited for item Y; the other held Y and waited for the counter. That till would have sent the sale again later (nothing lost), but it is a real bug, **in the cloud too**. Fixed (below) |
| Same, after the fix | **500 sales, none refused, no errors.** Median 102 ms per sale, 95% under 146 ms, slowest 240 ms. Each product's stock exactly what was sold |
| Memory | App server about **85 MB**; PostgreSQL a few hundred MB. The app (built frontend) is **2.1 MB** |
| A till when the local server is down | The same as a till when the cloud is down, already built and tested since Phase 2 (doc 12 §3): it sells into its outbox and sends when the server is back. Nothing new is needed, **if** the till is on a secure address (next row) |
| Offline on a LAN address | Browsers allow the service worker (which lets the app open with no connection) and WebCrypto (offline manager approvals) **only on a secure address**: `https://` or `localhost`. A till opening `http://192.168.1.10` works only while the server answers (already noted in doc 10). **So the local server must serve HTTPS that the tills trust** |

Not tested here: Docker (not installed on this PC, decision D2 chose native installs); a second physical device on a real shop network; installing a certificate on Android and iPhone. These are in the 4B plan.

### The deadlock fix

Every change that devices must pull takes the **change counter** (ADR-049) and holds its lock until commit, so writers already queue on it. A sale locked a product's stock **before** reaching the counter, which allowed the cycle above. Now every stock change takes the counter **first** (`hold_change_counter()` in `record_movement`). This costs nothing (the writers were queued anyway) and removes every lock cycle through stock: a transfer, stocktake, goods receipt, return or sale can no longer deadlock with another. New PostgreSQL test: 4 tills selling the same two items in opposite orders, 60 sales, all accepted.

The single counter means all writes queue one after another (about 19 sales a second on this PC with two tills). That is plenty for a shop and is already listed for the cloud under S4 (push throughput).

## Options

### Packaging (D-B1)

| Option | For | Against |
|---|---|---|
| **A. Native Windows install** on a dedicated PC (mini-PC or back-office PC): Python app + PostgreSQL's Windows installer + a TLS front, as Windows services | Everything in this spike ran this way; same choice as D2 (native PostgreSQL, no Docker); Windows PCs are easy to buy and support in Ghana; staff know Windows | Windows updates and restarts, antivirus, power settings must be configured; we build a Windows installer |
| B. Linux mini-PC with Docker Compose (doc 07 §6) | Same bundle as future cloud hosting (Phase 8); fewer surprise restarts | No compose bundle exists yet; cannot be tested on this PC; needs Linux skills for support; we would supply the box |
| C. Docker Desktop on Windows | One bundle | Heavy, needs WSL2, unreliable at boot; licence terms for larger companies. Not recommended |

**Recommendation: A** for 4B, on a PC used only as the shop's server. B can come with the Phase 8 compose bundle if customers want an appliance.

### HTTPS that tills trust (D-B2)

| Option | For | Against |
|---|---|---|
| **A. A private certificate authority made at install**, one per shop. The server's certificate names its LAN address (and a name such as `pos.local`). Each till installs the shop's authority certificate once (a setup page gives the file, a QR code and steps per device) | Works with no internet at all; nothing leaves the shop; certificates can last years | One extra setup step per till; on phones, installing a certificate is a settings task (to be checked on Android and iPhone in 4B) |
| B. A public name per shop (e.g. `shop123.pos.<our domain>`) pointing at the LAN address, with a public certificate | No step on the tills | **Fails when the internet is down**: tills cannot look up the name, which is exactly when the server is needed. Some routers also block public names that point at local addresses. Rejected |
| C. Desktop tills in the Electron app (Phase 7), which can trust the shop's certificate itself | No step on desktop tills | Phase 7; phones and tablets still need A |

**Recommendation: A**, with C added in Phase 7 for desktop tills. The TLS front: **Caddy** (one program, open source, Apache 2.0 licence; serves HTTPS with the certificate we make). Downloading it needs your yes.

### Plan on a local server (D-B3)

A local server cannot check the plan with the cloud (signed licences are Phase 8, ADR-040). **Recommendation:** the installer sets the plan (Business by default) when it creates the business, and the server keeps it; licences replace this in Phase 8.

## Design for 4B

- **Same code, `local` mode.** One business per server; sign-up only on first start; the server serves the app and the API from one HTTPS address. Tills are the same PWA, pointed at the server simply by opening its address. No new sync protocol (ADR-037).
- **Till fallback (criterion 4).** Server up: tills sell through it, stock is shared at once. Server down: each till keeps selling into its outbox, as with the cloud; when the server returns, events are sent once (idempotent) and stock clashes become `negative_stock` flags. Already built; 4B proves it on two real devices.
- **Install** (a runbook first, then an installer): PostgreSQL (native, service set to Automatic on the server PC), the app as a Windows service, Caddy as a Windows service on port 443, firewall rule for the LAN only, fixed LAN address (router reservation), power settings (never sleep), UPS recommended.
- **Backups:** nightly `pg_dump` to a second disk or USB drive, 14 kept (doc 07 §7), plus the existing data export; a restore command and a restore test at install.
- **Updates:** stop, back up, install, migrate, start; a failed migration restores the backup.
- **Not in 4B:** linking the local server to the cloud (hybrid, roadmap Phase 10); payments that need the internet (Phase 6); signed licences (Phase 8).

## Decision

Accepted 5 Dec 2026: D-B1 native Windows install on a dedicated PC; D-B2 a private certificate authority per shop, Caddy as the HTTPS front; D-B3 the installer sets the plan, Business by default. The deadlock fix is in and tested.
