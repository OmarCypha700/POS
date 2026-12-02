# ADR-043: Shared contracts between Python and JavaScript

**Status:** Proposed

## Problem
Without TypeScript or a shared language, the client and server can drift on API shapes, sync payloads and calculations (totals, tax, rounding).

## Recommendation
`contracts/` holds:
- the generated `openapi.yaml` (drf-spectacular, drift-checked in CI);
- a JSON Schema per sync event type, validated by `jsonschema` on the server and Ajv on the client;
- `errors.json` with stable error codes;
- golden calculation vectors, run by both pytest and Vitest.

The client calculation module (`frontend/src/domain/`) is used only for preview and offline. The server recomputes and is authoritative.

## Impact
Phase 1 (OpenAPI), Phase 2 (sync schemas), Phase 3 (vectors).
