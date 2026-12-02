# ADR-037: Multi-till tills keep an outbox upstream of the LAN server

**Status:** Proposed · **Validated by:** spike S7

## Existing decision
ADR-018: one local PostgreSQL server coordinates tills.

## Problem
With browser tills that depend entirely on the LAN server, a server outage stops all checkout.

## Recommendation
Tills run the same PWA or Electron client with the Dexie store and outbox. Their sync upstream is the LAN server, using the same push/pull protocol. During a LAN server outage, tills continue cash sales locally; on recovery, events sync idempotently and stock contention becomes `negative_stock` conflicts. This is still not "independent till databases merged later": the server remains the single authority, and tills only buffer.

## Impact
No extra protocol; one configuration difference (upstream URL). Phase 4.
