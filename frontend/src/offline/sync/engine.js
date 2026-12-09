import { v7 as uuidv7 } from "uuid";

import { APP_VERSION } from "@/lib/config";

import { settleShiftEvent } from "../shifts/shifts";

import { downloadCatalogue as defaultDownload } from "./catalogue-download";
import { SYNC_CLIENT_SCHEMA_VERSION } from "./events";

/**
 * Sends this device's outbox to the server and brings the catalogue up to date
 * (doc 06 §4, doc 11 §5).
 *
 * Outbox entry states:
 *   pending ──send──► sending ──ack──► acked
 *                        │
 *                        ├─ network / server error ─► failed (retried after back-off)
 *                        └─ rejected by server ─────► requires_review (kept; never deleted)
 *
 * Rules that protect sales:
 * - An entry becomes `acked` only when the server explicitly answers for it.
 * - Nothing here deletes an unsent sale. Acked entries are compacted after 30 days; the sale
 *   record itself stays in history.
 * - Interrupted sends ("sending" at start-up) go back to pending. Resending is safe because
 *   the server answers repeated idempotency keys with "duplicate".
 * - Events are sent oldest first, at most `maxBatch` per request.
 */

const BASE_DELAY_MS = 2_000;
const MAX_DELAY_MS = 5 * 60_000;
const BLOCKED_RETRY_MS = { tenant_write_frozen: 60_000, client_upgrade_required: 5 * 60_000 };
const ACKED_RETENTION_MS = 30 * 24 * 60 * 60_000;
const MAX_BATCHES_PER_SYNC = 20;

const READY_STATES = ["pending", "failed"];

/** Exponential back-off with full jitter: random in [1s, min(cap, base·2^(n-1))]. */
export function backoffDelay(attempts, random = Math.random) {
  const ceiling = Math.min(MAX_DELAY_MS, BASE_DELAY_MS * 2 ** Math.max(0, attempts - 1));
  return Math.max(1_000, Math.floor(random() * ceiling));
}

function isTransient(error) {
  return (
    error?.status === 0 ||
    error?.status === 401 || // session ended; events wait for the next sign-in
    error?.status === 408 ||
    error?.status === 429 ||
    (error?.status ?? 0) >= 500
  );
}

function wasAccepted(result) {
  const status = result.status === "duplicate" ? result.original_status : result.status;
  return status === "accepted" || status === "accepted_with_conflict";
}

/**
 * @param {{ api: object, repo: import("../repo").LocalRepository, now?: () => number,
 *           random?: () => number, maxBatch?: number, downloadCatalogue?: Function,
 *           locks?: { request: Function } | null }} deps
 */
export function createSyncEngine({
  api,
  repo,
  now = Date.now,
  random = Math.random,
  maxBatch = 200,
  downloadCatalogue = defaultDownload,
  locks = globalThis.navigator?.locks ?? null,
}) {
  const listeners = new Set();
  let running = null;
  let recovered = false;
  const memory = { lastSuccessAt: null, lastError: null, blocked: null };

  const notify = () => listeners.forEach((fn) => fn());

  async function readyEntries({ retryNow = false } = {}) {
    const t = now();
    const rows = [];
    for (const state of READY_STATES) {
      rows.push(...(await repo.query("outbox", { index: "state", equals: state })));
    }
    // Strictly in the order they were made: a later event can depend on an earlier one (a
    // shift's cash moves and close on its open, a sale on a new customer). So stop at the
    // first event still waiting out its back-off, even if newer ones are ready.
    rows.sort((a, b) => a.device_seq - b.device_seq);
    // `retryNow` (someone pressed Sync now, or the network just came back) skips the wait.
    const due = retryNow ? -1 : rows.findIndex((row) => (row.next_attempt_at ?? 0) > t);
    return rows.slice(0, due === -1 ? rows.length : due).slice(0, maxBatch);
  }

  async function recoverInterrupted() {
    if (recovered) return;
    const stuck = await repo.query("outbox", { index: "state", equals: "sending" });
    await repo.transaction(["outbox"], async () => {
      for (const row of stuck) await repo.put("outbox", { ...row, state: "pending" });
    });
    recovered = true;
  }

  /** Save each entry's new outbox state, and mirror the outcome onto the local records the
   * event made: the sale, its customer entry (credit or payment), or a new customer. */
  async function settle(entries, update) {
    const stores = [
      "outbox", "sales", "customers", "customer_entries", "expenses", "shifts", "cash_movements", "reversals",
    ];
    await repo.transaction(stores, async () => {
      for (const entry of entries) {
        const { outbox, sale: outcome } = update(entry);
        await repo.put("outbox", { ...entry, ...outbox });
        if (!outcome) continue;
        const payload = entry.event.payload ?? {};
        const saleId = payload.sale?.id;
        const local = saleId && (await repo.get("sales", saleId));
        if (local) await repo.put("sales", { ...local, ...outcome });

        const customerVersion = outbox.result?.customer_version ?? null;
        const linked = await repo.query("customer_entries", {
          index: "event_id",
          equals: entry.event_id,
        });
        for (const row of linked) {
          await repo.put("customer_entries", {
            ...row,
            sync_status: outcome.sync_status,
            customer_version: customerVersion,
            error_code: outcome.error_code ?? null,
          });
        }
        const expense = payload.expense?.id && (await repo.get("expenses", payload.expense.id));
        if (expense) {
          await repo.put("expenses", {
            ...expense,
            sync_status: outcome.sync_status,
            error_code: outcome.error_code ?? null,
            conflicts: outcome.conflicts ?? expense.conflicts ?? [],
          });
        }
        await settleShiftEvent(repo, entry.event, outcome, outbox.result);
        const reversalId = (payload.void ?? payload.return)?.id;
        const reversal = reversalId && (await repo.get("reversals", reversalId));
        if (reversal) {
          await repo.put("reversals", {
            ...reversal,
            sync_status: outcome.sync_status,
            error_code: outcome.error_code ?? null,
            conflicts: outcome.conflicts ?? reversal.conflicts ?? [],
            server_refund_total: outbox.result?.refund_total ?? reversal.server_refund_total ?? null,
          });
        }
        const created = payload.customer?.id && (await repo.get("customers", payload.customer.id));
        if (created?.local) {
          await repo.put("customers", {
            ...created,
            sync_status: outcome.sync_status,
            error_code: outcome.error_code ?? null,
          });
        }
      }
    });
  }

  async function sendOneBatch(options) {
    const entries = await readyEntries(options);
    if (!entries.length) return 0;
    await repo.transaction(["outbox"], async () => {
      for (const e of entries) await repo.put("outbox", { ...e, state: "sending" });
    });
    notify();

    let response;
    try {
      response = await api.post("/api/v1/sync/push", {
        batch_id: uuidv7(),
        client_schema_version: SYNC_CLIENT_SCHEMA_VERSION,
        app_version: APP_VERSION,
        events: entries.map((e) => e.event),
      });
    } catch (error) {
      const blockedFor = BLOCKED_RETRY_MS[error?.code];
      if (blockedFor) {
        memory.blocked = error.code;
        await settle(entries, () => ({
          outbox: { state: "pending", next_attempt_at: now() + blockedFor },
        }));
      } else if (isTransient(error)) {
        if (error.status === 401) memory.blocked = "signed_out";
        await settle(entries, (e) => ({
          outbox: {
            state: "failed",
            attempts: (e.attempts ?? 0) + 1,
            next_attempt_at: now() + backoffDelay((e.attempts ?? 0) + 1, random),
            last_error: error.code || "network_error",
          },
        }));
      } else {
        // The server refused the whole request for a reason retrying cannot fix. Keep every
        // sale for review rather than resend forever.
        await settle(entries, () => ({
          outbox: { state: "requires_review", last_error: error.code || "request_rejected" },
          sale: { sync_status: "needs_attention", error_code: error.code, error_detail: error.message },
        }));
      }
      memory.lastError = error.code || "network_error";
      throw error;
    }

    const byId = new Map(response.results.map((r) => [r.event_id, r]));
    await settle(entries, (entry) => {
      const result = byId.get(entry.event_id);
      if (!result) {
        return {
          outbox: {
            state: "failed",
            attempts: (entry.attempts ?? 0) + 1,
            next_attempt_at: now() + backoffDelay((entry.attempts ?? 0) + 1, random),
            last_error: "no_result",
          },
        };
      }
      if (wasAccepted(result)) {
        return {
          outbox: { state: "acked", acked_at: now(), result, last_error: null },
          sale: {
            sync_status: "synced",
            server_total: result.server_total ?? null,
            conflicts: result.conflicts ?? [],
          },
        };
      }
      return {
        outbox: { state: "requires_review", result, last_error: result.error_code },
        sale: {
          sync_status: "needs_attention",
          error_code: result.error_code,
          error_detail: result.error_detail,
        },
      };
    });
    memory.blocked = null;
    memory.lastError = null;
    memory.lastSuccessAt = now();
    return entries.length;
  }

  async function compactAcked() {
    const cutoff = now() - ACKED_RETENTION_MS;
    const acked = await repo.query("outbox", { index: "state", equals: "acked" });
    for (const row of acked) {
      if ((row.acked_at ?? 0) < cutoff) await repo.delete("outbox", row.event_id);
    }
  }

  async function runSync({ catalogue = true, retryNow = false } = {}) {
    await recoverInterrupted();
    let pushError = null;
    try {
      for (let i = 0; i < MAX_BATCHES_PER_SYNC; i += 1) {
        if ((await sendOneBatch({ retryNow: retryNow && i === 0 })) < maxBatch) break;
      }
    } catch (error) {
      pushError = error;
    }
    // Pull after push, so the server's stock already includes this device's sales.
    if (catalogue && !pushError) {
      try {
        await downloadCatalogue({ api, repo });
      } catch (error) {
        memory.lastError = error.code || "network_error";
      }
    }
    await compactAcked();
    notify();
  }

  return {
    /** Send what is ready and refresh the catalogue. Concurrent calls share one run;
     * other tabs wait for the cross-tab lock. */
    syncNow(options) {
      if (!running) {
        const task = () => runSync(options);
        running = (locks ? locks.request("acpos-sync", task) : task()).finally(() => {
          running = null;
          notify();
        });
      }
      return running;
    },

    get isSyncing() {
      return running !== null;
    },

    async status() {
      const count = async (state) =>
        (await repo.query("outbox", { index: "state", equals: state })).length;
      const waiting = [];
      for (const state of ["pending", "sending", "failed"]) {
        waiting.push(...(await repo.query("outbox", { index: "state", equals: state })));
      }
      const oldest = waiting.reduce(
        (min, row) => (min === null || row.created_at < min ? row.created_at : min),
        null,
      );
      return {
        waiting: waiting.length,
        failed: await count("failed"),
        needsAttention: await count("requires_review"),
        oldestWaitingAt: oldest,
        lastSuccessAt: memory.lastSuccessAt,
        lastError: memory.lastError,
        blocked: memory.blocked,
        catalogueSyncedAt: (await repo.getMeta("catalogue_synced_at")) ?? null,
        syncing: running !== null,
        checkedAt: now(), // reference time for "N min ago" displays
      };
    },

    /** Entries the server rejected, newest first. */
    async needsAttention() {
      const rows = await repo.query("outbox", { index: "state", equals: "requires_review" });
      return rows.sort((a, b) => b.device_seq - a.device_seq);
    },

    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
  };
}
