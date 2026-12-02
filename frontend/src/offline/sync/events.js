import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";

import saleCompletedV1 from "@/contracts/sync/sale.completed.v1.schema.json";
import saleCompletedV2 from "@/contracts/sync/sale.completed.v2.schema.json";
import saleCompletedV3 from "@/contracts/sync/sale.completed.v3.schema.json";
import saleCompletedV4 from "@/contracts/sync/sale.completed.v4.schema.json";
import customerCreatedV1 from "@/contracts/sync/customer.created.v1.schema.json";
import paymentRecordedV1 from "@/contracts/sync/customer.payment_recorded.v1.schema.json";
import expenseRecordedV1 from "@/contracts/sync/expense.recorded.v1.schema.json";

/**
 * Client-side validation of outgoing events against the shared JSON Schemas (ADR-043).
 * The server validates again; this catches app bugs at the till, before a sale is saved,
 * instead of producing an event the server will reject later.
 */

const ajv = new Ajv2020({ allErrors: false, strict: false });
addFormats(ajv);

const validators = {
  "sale.completed@1": ajv.compile(saleCompletedV1),
  "sale.completed@2": ajv.compile(saleCompletedV2), // names the seller (ADR-050)
  "sale.completed@3": ajv.compile(saleCompletedV3), // MoMo/card/bank and split (step 3.1)
  "sale.completed@4": ajv.compile(saleCompletedV4), // credit and customer (step 3.3)
  "customer.created@1": ajv.compile(customerCreatedV1),
  "customer.payment_recorded@1": ajv.compile(paymentRecordedV1),
  "expense.recorded@1": ajv.compile(expenseRecordedV1), // step 3.4
};

export const SYNC_CLIENT_SCHEMA_VERSION = 1;

/** @returns {{ valid: true } | { valid: false, error: string }} */
export function validateEvent(event) {
  const validate = validators[`${event?.type}@${event?.schema}`];
  if (!validate) return { valid: false, error: `Unknown event type ${event?.type}` };
  if (validate(event)) return { valid: true };
  const [first] = validate.errors;
  return { valid: false, error: `${first.instancePath || "(event)"} ${first.message}` };
}
