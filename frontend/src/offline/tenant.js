import { openTenantDb } from "./db";
import { createDexieRepository } from "./repo";

/**
 * The local repository for the business currently signed in on this device. One database
 * per business (offline/db.js); opened lazily and reused.
 */
let current = null;

/** @returns {import("./repo").LocalRepository} */
export function tenantRepository(tenantId) {
  if (!tenantId) throw new Error("No business signed in");
  if (current?.tenantId !== tenantId) {
    current?.repo.close();
    current = { tenantId, repo: createDexieRepository(openTenantDb(tenantId)) };
  }
  return current.repo;
}
