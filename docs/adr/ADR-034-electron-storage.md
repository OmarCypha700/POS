# ADR-034: Electron uses the Dexie/IndexedDB adapter first

**Status:** Proposed · **Validated by:** spike S2

## Existing decision
PRD §9.1 / Spec §8.1: Electron uses "SQLite or another local store / local data service". ADR-017: SQLite after workload validation.

## Problem
A separate SQLite path for Electron means a third storage adapter, native module builds per OS and architecture, and IPC for every query, all before there is evidence that IndexedDB is insufficient on desktop.

## Alternatives
1. **Same Dexie adapter in Electron's Chromium.** No extra code; storage lives in the app's profile directory and is not evicted like browser storage.
2. SQLite in the main process via IPC. Stronger file-level backup story, but higher cost.

## Recommendation
Option 1 now. Revisit if S2 or field data shows performance, size or backup problems. The repository contract (doc 06 §2) keeps a later swap local to one adapter.

## Impact
None now; it reduces the Phase 7 scope.
