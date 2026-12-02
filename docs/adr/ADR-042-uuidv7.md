# ADR-042: UUIDv7 identifiers

**Status:** Proposed

## Problem
ADR-010 requires UUIDs but does not name a version. Random UUIDv4 primary keys fragment B-tree indexes on high-insert tables (sales, ledgers).

## Recommendation
UUIDv7 (time-ordered, RFC 9562) for all primary keys. Generated on the device for offline-created records (a small vetted JS library) and on the server in Python (stdlib `uuid.uuid7` where the runtime provides it, otherwise a small vetted library). The embedded timestamp is **not** trusted for ordering or business time.

## Impact
Phase 1 base model.
