import { CATALOGUE_STORES } from "../db";

const PAGE_SIZE = 500;
const MAX_PAGES = 1000; // safety stop for a runaway loop

/**
 * Bring the local catalogue (products, variants with prices, barcodes, stock) up to date
 * (doc 06 §5.2, ADR-049).
 *
 * - No cursor yet: download a full snapshot (bootstrap).
 * - Otherwise: pull changes since the cursor, page by page, until nothing more is waiting.
 * - Server says `resync_required` (its data was reset or restored, or what this device may
 *   hold has changed): bootstrap again, replacing the local catalogue only once the new one
 *   has arrived. Unsent sales are never touched here.
 *
 * Each page is written together with its cursor, so an interruption resumes cleanly.
 *
 * @param {{ api: ReturnType<import("@/services/api/client").createApiClient>,
 *           repo: import("../repo").LocalRepository }} deps
 * @returns {Promise<{ mode: "bootstrap"|"incremental"|"resync", changed: number, cursor: number }>}
 */
export async function downloadCatalogue({ api, repo }) {
  const cursor = await repo.getMeta("pull_cursor");
  if (cursor === undefined) return bootstrap(api, repo, "bootstrap");
  try {
    return await pullPages(api, repo, cursor, await repo.getMeta("pull_scope"));
  } catch (error) {
    if (error?.code !== "resync_required") throw error;
    return bootstrap(api, repo, "resync");
  }
}

function countRows(changes) {
  return Object.values(changes).reduce((n, rows) => n + rows.length, 0);
}

async function bootstrap(api, repo, mode) {
  const page = await api.get("/api/v1/sync/bootstrap");
  await repo.applyServerChanges(page.changes, page.cursor, { replace: CATALOGUE_STORES });
  await repo.setMeta("pull_scope", page.scope);
  await repo.setMeta("catalogue_synced_at", new Date().toISOString());
  return { mode, changed: countRows(page.changes), cursor: page.cursor };
}

async function pullPages(api, repo, startCursor, scope) {
  const scoped = scope ? `&scope=${encodeURIComponent(scope)}` : "";
  let cursor = startCursor;
  let changed = 0;
  for (let i = 0; i < MAX_PAGES; i += 1) {
    const page = await api.get(`/api/v1/sync/pull?cursor=${cursor}&limit=${PAGE_SIZE}${scoped}`);
    await repo.applyServerChanges(page.changes, page.cursor);
    changed += countRows(page.changes);
    cursor = page.cursor;
    if (!page.has_more) break;
  }
  await repo.setMeta("catalogue_synced_at", new Date().toISOString());
  return { mode: "incremental", changed, cursor };
}
