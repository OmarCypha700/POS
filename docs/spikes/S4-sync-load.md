# Spike S4 — Sync under load (SQLite)

**Date:** 1 December 2026 · **Status:** Done for SQLite; PostgreSQL part pending.

## Question

Does push stay correct with a large backlog (a device offline for days), and is it fast enough?

## Test

`backend/tests/test_sync_load.py` (marked `slow`; run with `pytest -m slow -s`):
- 10,000 cash sales from one device, pushed in 50 batches of 200, then every batch pushed again;
- one batch of 200 containing a malformed event in the middle.

## Results (developer laptop, Windows, SQLite in the test database)

| Measure | Result |
|---|---|
| Correctness | **All 10,000 accepted once**; the replay returned only `duplicate`; exactly 10,000 sales; stock exactly 10,000 lower; no sequence gaps |
| Bad event in a full batch | The other 199 accepted; only the bad one rejected |
| Throughput, first push | 344 s total → **~29 sales/s**; median 7.3 s per batch of 200 (slowest 8.1 s) |
| Replay of all 10,000 | 22 s (duplicates are cheap) |
| Database queries | **~42 per sale** (profiled on one batch) |

## What the numbers mean

- A shop selling 300 sales a day catches up a full day in about 10 s, in the background, while the till keeps selling.
- A device offline for a week (~2,000 sales) needs a little over a minute. Acceptable, since nothing blocks the cashier, but worth improving before large shops.

## Where the time goes, and cheap improvements for later

Most queries are necessary writes (sale, line, tender, stock movement, stock level, audit event, inbox record, change counter). Avoidable per-sale reads:

| Read | Per batch of 200 | Improvement |
|---|---|---|
| Price versions | 600 | Cache acceptable prices per product for the batch |
| Organisation, register, branch | 600 | Look up once per batch |
| Device sync state | 400 (read + write) | Update once per batch |

Together these remove roughly a third of the queries. They are not done now: sending happens in the background, and PostgreSQL will change the numbers anyway.

## Pending: PostgreSQL

`backend/tests/test_postgres_concurrency.py` holds three tests that only mean something with concurrent writers (marked `postgres`, skipped on SQLite):
1. 20 parallel stock movements lose no update (`select_for_update`);
2. the same event pushed by two requests at once is recorded once;
3. pull never skips a change committed during another pull (the safe-watermark rule, ADR-049).

Run them with `pytest -m postgres` once PostgreSQL is introduced; the third is expected to need the watermark work described in ADR-049.
