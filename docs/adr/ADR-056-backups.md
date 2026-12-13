# ADR-056: Backups for hosted installations

**Status:** **Accepted** by the product owner on 8 Dec 2026. Proposed in step 8.0, from spike S12 ([spikes/S12-backups.md](../spikes/S12-backups.md)). The RPO and RTO figures are set after the staging measurements in step 8.6.

## Problem
Doc 07 §7 left the tool choice to S12: pgBackRest or WAL-G. It also left open:
- per-customer encryption;
- retention;
- how restores are proven.

pgBackRest's maintenance was in doubt in April and May 2026.

## Decision
- **Nightly, per customer:** `pg_dump -Fc` through the existing backup module (dump, checksum, business totals). It is encrypted with AES-256-GCM using a per-customer key, then copied to S3-compatible storage with a different provider or region from the VPS.
- **Continuous, per VPS:** **pgBackRest** (2.60.1, maintained again since May 2026) handles WAL archiving and a weekly full backup, with repository encryption. **WAL-G is the named fallback.**
- **Retention:** 7 daily, 4 weekly and 6 monthly dumps, plus WAL for 7 days.
- **Restore drill:**
  - at provisioning;
  - monthly for a sample of customers;
  - quarterly for every customer.

  Each restore goes into a scratch database, is reconciled against row counts and business totals, and is reported to the control centre.
- **Alerts:**
  - a dump older than 26 hours;
  - a failed copy or drill;
  - WAL archiving more than 15 minutes behind.

## Alternatives considered
1. **WAL-G only:** a good tool, but there was no official statement of PostgreSQL 18 support when this was written.
2. **Dumps only:** simple, but the recovery point would be up to 24 hours.
3. **The VPS provider's disk snapshots only:** they stay with the same provider, aren't encrypted per customer and can't restore a single customer.

## Consequences
- Two backup paths to run. The dumps carry single-customer restore and moves, and pgBackRest carries whole-server recovery.
- Nothing about RPO or RTO is promised until step 8.6 has measured it.

## Implementation status (step 8.6, 9 Dec 2026)
- **Nightly dumps:** built as decided.
  - Each dump is sealed with AES-256-GCM in chunks.
  - The key comes from the customer's own key through HKDF, with a random salt per file.
  - Sealing happens inside the customer's container, so the VPS and the storage provider never hold a key.
- **Retention:** 7, 4 and 6 copies off the server, through rclone to S3-compatible storage, plus 2 on the VPS.
- **Restore checks:** into a `_drill` scratch database, comparing business totals. They run at provisioning, monthly for at least the oldest third of customers, and for everyone at least once a quarter.
- **Reports:** results go to the control centre through the check-in.
- **Differences so far:**
  - pgBackRest WAL archiving is not built yet: it needs staging.
  - Alerts are a list (`manage.py attention`) and a `degraded` health, not emails yet (D8-10).
  - The restore check compares business totals, not row counts per table: the totals are what the dump records.
