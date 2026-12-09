# ADR-049: Change counter for sync cursors (portable to SQLite)

**Status:** Approved by product owner (1 Dec 2026, with doc 11) · Implemented in step 2.1

## Decision
`platform_core.ChangeCounter` is a single row incremented inside the writing transaction (`next_change_seq()`). Synced models inherit `VersionedModel`, which stamps `server_version` on every save. Ledgers that need a strict order (stock movements) take a `seq` from the same counter, because several rows can share a timestamp.

On PostgreSQL this becomes a sequence plus the safe-watermark rule (doc 06 §5.2), validated in spike S4.

## Rules
- Never use `QuerySet.update()` on a `VersionedModel`: it skips the version bump, so devices would never pull the change.
- Deactivate rather than delete synced rows (e.g. barcodes), so devices learn about removals through pull.

## Related: append-only triggers on SQLite
On SQLite, most column changes rebuild the table and silently drop its triggers. Every migration that alters an append-only table must end with `reapply_append_only_operation(table)` (`platform_core/db.py`). `tests/test_architecture.py::test_every_append_only_table_has_its_database_triggers` fails if any are missing. This was found in step 2.1, when adding `StockMovement.seq` removed the stock ledger's protection.

## Pull rules (step 2.2)
- Read the counter head **before** querying, and return only rows with `cursor < server_version <= head`. A change committed during the pull gets a number above `head`, so the next pull sees it. Reading the head afterwards could skip such a change permanently.
- When nothing more is visible to the device, the next cursor jumps to `head`, so it never rescans rows it cannot see (e.g. other branches' stock).
- A device cursor greater than the head (database reset or restored) gets `409 resync_required`; the device calls `/sync/bootstrap`.

## PostgreSQL check (step 4.0, 2 Dec 2026)
On PostgreSQL the single counter row stays locked (`select_for_update`) until the writing transaction commits, so synced writes commit in change-number order and a pull that reads the head first never skips a change. `tests/test_postgres_concurrency.py` (pull during 30 concurrent writers, 20 parallel stock movements, duplicate push) passes repeatedly on PostgreSQL 18. The safe-watermark rule (doc 06 §5.2) is therefore **not needed while this counter is used**. It becomes needed only if the counter is replaced by a sequence for write throughput (spike S4).
