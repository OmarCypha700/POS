import { validators } from "./validators.generated";

/**
 * Client-side validation of outgoing events against the shared JSON Schemas (ADR-043).
 * The server validates again; this catches app bugs at the till, before a sale is saved,
 * instead of producing an event the server will reject later.
 *
 * The validators are compiled from the schemas ahead of time (scripts/build-validators.mjs),
 * not at run time: the desktop app forbids run-time code compilation (step 7.4). Every
 * schema file version is accepted, "sale.completed@1" to the latest.
 */

export const SYNC_CLIENT_SCHEMA_VERSION = 1;

/** @returns {{ valid: true } | { valid: false, error: string }} */
export function validateEvent(event) {
  const validate = validators[`${event?.type}@${event?.schema}`];
  if (!validate) return { valid: false, error: `Unknown event type ${event?.type}` };
  if (validate(event)) return { valid: true };
  const [first] = validate.errors;
  return { valid: false, error: `${first.instancePath || "(event)"} ${first.message}` };
}
