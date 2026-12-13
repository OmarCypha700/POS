import "fake-indexeddb/auto";

import { vi } from "vitest";

import { ApiError } from "@/services/api/client";

import { openTenantDb } from "./db";
import { createDexieRepository } from "./repo";

/** Helpers shared by offline tests. Not shipped (imported only from *.test.js). */

let counter = 0;
const opened = [];

export function freshRepo(prefix = "t") {
  counter += 1;
  const db = openTenantDb(`${prefix}-${counter}-${Math.random().toString(36).slice(2)}`);
  opened.push(db);
  return createDexieRepository(db);
}

export async function closeRepos() {
  for (const db of opened.splice(0)) {
    db.close();
    await db.delete();
  }
}

export const CONTEXT = {
  device_id: "01930000-0000-7000-8000-00000000abcd",
  register_id: "01930000-0000-7000-8000-000000000011",
  register_code: "R1",
  branch_id: "01930000-0000-7000-8000-000000000022",
  branch_code: "ACC",
  currency: "GHS",
  seller_membership_id: "01930000-0000-7000-8000-0000000000aa",
};

export const MILO = {
  product_id: "01930000-0000-7000-8000-000000000101",
  variant_id: "01930000-0000-7000-8000-000000000102",
  name: "Milo 400g",
  unit: "each",
  sku: null,
  price: "35.0000",
  price_version_id: "01930000-0000-7000-8000-000000000103",
  currency: "GHS",
  track_stock: true,
  on_hand: "10.000",
};

export async function seedStock(repo, item = MILO, onHand = "10.000") {
  await repo.put("stock_levels", {
    id: `stock-${item.variant_id}`,
    variant_id: item.variant_id,
    branch_id: CONTEXT.branch_id,
    on_hand: onHand,
    server_version: 1,
  });
}

/**
 * A fake sync server that behaves like the real one: remembers idempotency keys, answers
 * repeats with "duplicate". `decide(event)` returns "accept", "conflict", or
 * {reject: code}; `fail` makes the next request throw an ApiError instead.
 */
export function fakeServer({ decide = () => "accept", extras = () => ({}) } = {}) {
  const seen = new Map();
  const server = {
    requests: [],
    failNext: null,
    customerVersion: 100,
    decide,
    api: {
      post: vi.fn(async (url, body) => {
        server.requests.push(body);
        if (server.failNext) {
          const error = server.failNext;
          server.failNext = null;
          throw error;
        }
        const results = body.events.map((event) => {
          const base = { event_id: event.event_id, idempotency_key: event.idempotency_key };
          if (seen.has(event.idempotency_key)) {
            const original = seen.get(event.idempotency_key);
            return { ...original, status: "duplicate", original_status: original.status };
          }
          const verdict = server.decide(event);
          if (verdict === "held") return { ...base, status: "held" }; // a business being moved
          const { sale, customer, payment, expense } = event.payload;
          const customerId = sale?.customer_id ?? customer?.id ?? payment?.customer_id;
          const extra = {
            ...(sale ? { sale_id: sale.id, server_total: sale.totals.total } : {}),
            ...(payment ? { payment_id: payment.id } : {}),
            ...(expense ? { expense_id: expense.id } : {}),
            ...extras(event),
          };
          if (customerId && verdict !== "accept" && verdict !== "conflict") {
            // rejected: the customer is unchanged
          } else if (customerId) {
            server.customerVersion += 1;
            Object.assign(extra, { customer_id: customerId, customer_version: server.customerVersion });
          }
          let result;
          if (verdict === "accept") {
            result = { ...base, status: "accepted", ...extra, conflicts: [] };
          } else if (verdict === "conflict") {
            result = {
              ...base, status: "accepted_with_conflict", ...extra,
              conflicts: [{ id: "c1", type: "negative_stock", severity: "warning" }],
            };
          } else {
            result = { ...base, status: "rejected", error_code: verdict.reject, error_detail: "nope" };
          }
          seen.set(event.idempotency_key, result);
          return result;
        });
        return { batch_id: body.batch_id, server_time: new Date().toISOString(), results };
      }),
      get: vi.fn(async () => ({ cursor: 1, has_more: false, changes: {} })),
    },
    seen,
  };
  return server;
}

export const networkDown = () => new ApiError({ status: 0, code: "network_error" });
