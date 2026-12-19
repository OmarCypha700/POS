/**
 * Local repository contract (doc 06 §2).
 *
 * Domain code (checkout, catalogue, sync) talks only to this interface. The Dexie adapter
 * implements it for browsers, PWA and Electron; a Capacitor SQLite adapter can implement it
 * later (spike S3) and must pass the same contract tests (repository.contract.js).
 *
 * @typedef {object} LocalRepository
 * @property {(stores: string[], fn: () => Promise<any>) => Promise<any>} transaction
 *   Runs `fn` atomically across `stores`: if `fn` throws, nothing it wrote is kept.
 * @property {(store: string, id: string) => Promise<object|undefined>} get
 * @property {(store: string, record: object) => Promise<void>} put
 * @property {(store: string, records: object[]) => Promise<void>} bulkPut
 * @property {(store: string, query?: {index?: string, equals?: any, limit?: number}) =>
 *   Promise<object[]>} query
 * @property {(store: string) => Promise<number>} count
 * @property {(store: string, id: string) => Promise<void>} delete
 * @property {(stores: string[]) => Promise<void>} clear
 * @property {(key: string) => Promise<any>} getMeta
 * @property {(key: string, value: any) => Promise<void>} setMeta
 * @property {(changes: Record<string, object[]>, cursor: number,
 *   options?: { replace?: string[] }) => Promise<void>}
 *   applyServerChanges  Writes pulled rows and the new cursor in one transaction, emptying
 *   the `replace` stores first.
 * @property {() => Promise<void>} close
 *
 * Outbox (step 2.4) uses the same generic methods on the `outbox` store; its rules live in
 * offline/sales/record-sale.js (writing) and offline/sync/engine.js (sending).
 */

export const REPOSITORY_METHODS = [
  "transaction",
  "get",
  "put",
  "bulkPut",
  "query",
  "count",
  "delete",
  "clear",
  "getMeta",
  "setMeta",
  "applyServerChanges",
  "close",
];

export { createDexieRepository } from "./dexie";
export { PULL_STORE_MAP } from "./stores";
