# ADR-047: Phase 2 includes a minimal products, stock and cash-sale slice

**Status:** Approved by product owner (1 Dec 2026, with doc 11)

## Decision
Phase 2 proves offline sync with a real `sale.completed` event, so it includes products (one default variant each), immutable price versions, an append-only stock ledger with per-branch levels, and cash checkout. Everything else from Phase 3 stays in Phase 3 (doc 11 §2).

## Rationale
A dummy sync record would prove the protocol but not the stock and money rules that sync exists to protect, and would leave nothing to demonstrate.
