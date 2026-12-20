# ADR-066: Batches and expiry

**Status:** Accepted on 20 December 2026, with the suggestions of doc 30 §8. All three stages built.
**Builds on:** ADR-032 (stock ledger), ADR-062 (module switches), doc 30.

## Problem
A pharmacy, or a shop selling perishable goods, must know which batch it holds, when it expires and which sales it went into. Stock was one total per product and branch.

## Decision
- A batch (number, expiry date) and a batch level per branch sit beside the stock total, which is unchanged.
- A stock movement may name a batch. Stock with no batch is the total minus the batches, worked out and never stored.
- Switched on per business, off by default, and then per product.
- A sale that already happened is never refused for its batch; it is flagged. Blocking expired stock is the till's job.

## Consequences
- Since stage 3, selling, returns, transfers, stocktakes and adjustments all move batches. Stock that has no batch can still be there, and is listed until someone counts it.
- The module is marked as a preview until then, and no business type starts with it on.
