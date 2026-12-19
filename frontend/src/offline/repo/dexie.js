import { PULL_STORE_MAP } from "./stores";

/**
 * Dexie (IndexedDB) implementation of the LocalRepository contract.
 * @param {import("dexie").Dexie} db  an opened tenant database (offline/db.js)
 * @returns {import("./index").LocalRepository}
 */
export function createDexieRepository(db) {
  const table = (name) => db.table(name);

  return {
    db,

    transaction(stores, fn) {
      return db.transaction("rw", stores, fn);
    },

    get: (store, id) => table(store).get(id),

    async put(store, record) {
      await table(store).put(record);
    },

    async bulkPut(store, records) {
      if (records.length) await table(store).bulkPut(records);
    },

    query(store, { index, equals, limit } = {}) {
      let collection =
        index !== undefined ? table(store).where(index).equals(equals) : table(store).toCollection();
      if (limit) collection = collection.limit(limit);
      return collection.toArray();
    },

    count: (store) => table(store).count(),

    async delete(store, id) {
      await table(store).delete(id);
    },

    async clear(stores) {
      await db.transaction("rw", stores, async () => {
        for (const store of stores) await table(store).clear();
      });
    },

    async getMeta(key) {
      const row = await table("meta").get(key);
      return row?.value;
    },

    async setMeta(key, value) {
      await table("meta").put({ key, value });
    },

    async applyServerChanges(changes, cursor, { replace = [] } = {}) {
      const stores = [...new Set(Object.values(PULL_STORE_MAP)), "meta"];
      await db.transaction("rw", stores, async () => {
        for (const store of replace) await table(store).clear();
        for (const [key, store] of Object.entries(PULL_STORE_MAP)) {
          const rows = changes[key] || [];
          if (rows.length) await table(store).bulkPut(rows);
        }
        await table("meta").put({ key: "pull_cursor", value: cursor });
      });
    },

    async close() {
      db.close();
    },
  };
}
