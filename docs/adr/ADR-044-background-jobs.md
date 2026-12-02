# ADR-044: Celery + Redis from Phase 2

**Status:** Proposed

## Problem
The Spec lists Celery + Redis "where required" without timing. Phase 1 does not need them; Phase 2 does (projection rebuilds, exports, conflict notifications).

## Recommendation
No background workers in Phase 1. Celery + Redis are added in Phase 2 with idempotent tasks and an explicit retry policy. Sync push stays synchronous, because the device needs acknowledgements.

## Impact
A smaller Phase 1 stack.

## Amendment (1 Dec 2026, approved with doc 11)
No Celery/Redis in Phase 2 either. Stock levels and conflicts are updated synchronously in the sync transaction, keeping the no-Docker demo to one process. Background jobs return when there is genuinely asynchronous work (exports, notifications).
