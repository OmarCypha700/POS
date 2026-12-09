# Spike S12 — Backup tooling, RPO/RTO and the restore drill (ADR-056)

**Date:** 8 December 2026 · **Status:** The tool choice and the dump-and-restore check are done (step 8.0). **The measured RPO and RTO wait for the staging VPS (step 8.6).** Until then, the doc 07 §7 targets remain proposals and are promised to nobody.

## Questions

1. What runs the nightly per-customer backups and the continuous WAL archiving on each VPS?
2. Does a backup of our schema restore completely on PostgreSQL 18, including the append-only triggers?
3. How are backups encrypted and copied off the server, and how long are they kept?
4. What recovery point (RPO) and recovery time (RTO) can we actually reach? (This needs staging.)

## What I checked (official sources only)

| Tool | State on 8 Dec 2026 | Notes |
|---|---|---|
| **pgBackRest** | Latest **2.60.1** (16 Nov 2026). The maintainer **archived the project on 27 April 2026** after losing sponsorship and **announced on 18 May 2026 that it will continue**, with a group of sponsors. Releases have come out since then. PostgreSQL 18 support arrived in 2.55.0 | Full and incremental backups, WAL archiving, S3-compatible storage, built-in repository encryption, retention, parallel restore. Packaged for Ubuntu |
| **WAL-G** | Latest **3.0.10** (announced 18 Nov 2026) | S3-compatible storage, encryption, WAL archiving. I found no official statement confirming PostgreSQL 18 support |
| **`pg_dump -Fc`** | Part of PostgreSQL | Per-database logical backup. Independent of either tool above |

Sources: [pgBackRest releases](https://pgbackrest.org/release.html), [pgBackRest news](https://pgbackrest.org/news.html), [WAL-G 3.0.10 announcement](https://postgresql.org/about/news/wal-g-3010-released-3448), [PostgreSQL versioning policy](https://www.postgresql.org/support/versioning).

## What was tested on this PC (PostgreSQL 18.7)

| Check | Result |
|---|---|
| `pg_dump -Fc` of the trial server's database: 80 tables, 2,291 rows | **496 KiB in 0.83 s** |
| `pg_restore --no-owner` into a fresh database | Exit 0, **2.37 s**, no messages |
| Row counts per table, source and restored | **Identical for all 80 tables** |
| Append-only triggers (ledger and audit guards) | **13 in the source, 13 restored** |

The local server's `backup_local` command (step 4B.1) already writes a dump, its checksum and the business totals. The dedicated backup job reuses that module. It does not get a second implementation.

The trial database is tiny. Sizes and times for real customers come from staging, with generated data at the sizes in the S8 load profiles.

## Recommendation

- **Per customer, nightly:** `pg_dump -Fc` through the existing backup module, with its checksum and business totals. Each dump is **encrypted before it leaves the server**:
  - AES-256-GCM in chunks;
  - written with the `cryptography` library we already use;
  - a per-customer key, generated at provisioning.

  The encrypted dump is then copied to S3-compatible storage (D8-5). This dump is what a single customer restores and moves from.
- **Per VPS, continuous:** **pgBackRest** for WAL archiving and a weekly full backup of the VPS's PostgreSQL server, using its own repository encryption and the same off-server storage. It is the point-in-time path when a whole server is lost. **WAL-G is the fallback** if pgBackRest stops being maintained again. The nightly dumps don't depend on either tool.
- **Retention (D8-5):** 7 daily, 4 weekly and 6 monthly dumps, plus WAL for 7 days. These can be changed per plan later.
- **The drill:**
  - restore at provisioning;
  - a monthly sample of customers, with every customer at least once a quarter;
  - each restore goes into a scratch database and is reconciled with the doc 06 §11.1 totals and the row counts;
  - the result is reported to the control centre, and a failure raises an alert.
- **Alerts:** a dump older than 26 hours, a failed copy, a failed drill, or WAL archiving more than 15 minutes behind.

## To measure on staging (step 8.6)

1. Dump, encrypt, upload and restore times at three database sizes.
2. Point-in-time recovery to a chosen minute, using pgBackRest.
3. The time from "VPS lost" to "customer serving again" on a new VPS. This is the real RTO.
4. The effect of the nightly jobs on checkout latency while a load profile runs.

These results set the RPO and RTO per plan in doc 07 §7.
