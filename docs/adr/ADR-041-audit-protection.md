# ADR-041: Audit records protected by DB privileges and a hash chain

**Status:** Proposed

## Problem
ADR-026 requires protection "from ordinary modification/deletion". Application-level protection alone can be bypassed by anyone with the application DB credentials.

## Recommendation
- Two DB roles: a migration role (DDL) and a runtime role. The runtime role has INSERT and SELECT only on audit and ledger tables (grants applied by a migration).
- AuditEvent has a per-tenant `seq` and `hash = SHA-256(prev_hash || canonical_json(event))`. A daily job verifies the chains and alerts on breaks.
- Audit is written in the same transaction as the change it records.

## Impact
Phase 1. A test proves the runtime role cannot UPDATE or DELETE audit rows.

## Implementation status (M1, 30 Nov 2026)
Implemented: per-tenant hash chain with a locked chain-head row (`AuditChainHead`), ORM-level refusal of update/delete, and database triggers rejecting UPDATE/DELETE on `audit_auditevent` (SQLite and PostgreSQL variants). Tests prove raw SQL UPDATE/DELETE fail. **Deferred until PostgreSQL:** the separate runtime role without UPDATE/DELETE privileges, which is stronger than triggers because a table owner can disable triggers.
