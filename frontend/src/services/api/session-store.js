import { v7 as uuidv7 } from "uuid";

import { openDeviceDb } from "@/offline/db";

/**
 * The installation id and session tokens, kept in the "acpos-device" IndexedDB database
 * (doc 08 §3; previously localStorage).
 *
 * Reads are synchronous from an in-memory copy filled by `load()`, which the app awaits once
 * at start-up (AppBootstrap). Writes are awaited so a rotated refresh token is on disk before
 * it is used: losing it would make the next refresh look like token reuse and end the
 * session (ADR-035).
 *
 * @typedef {{ access_token: string, access_expires_at: string,
 *             refresh_token: string, refresh_expires_at: string,
 *             device_id: string, membership_id: string, tenant_id: string }} Session
 *
 * @typedef {{ read: (key: string) => Promise<any>, write: (key: string, value: any) =>
 *             Promise<void>, remove: (key: string) => Promise<void> }} SessionBackend
 */

const INSTALLATION_KEY = "installation_id";
const SESSION_KEY = "session";
// Phase 1 kept these in localStorage; moved on first load.
const LEGACY_KEYS = { installation: "acpos.installation_id", session: "acpos.session" };

/** @returns {SessionBackend} */
export function indexedDbBackend(openDb = openDeviceDb) {
  let db;
  const meta = () => {
    db = db ?? openDb();
    return db.table("meta");
  };
  return {
    read: async (key) => (await meta().get(key))?.value,
    write: async (key, value) => {
      await meta().put({ key, value });
    },
    remove: async (key) => {
      await meta().delete(key);
    },
  };
}

/** @returns {SessionBackend} */
export function memoryBackend(initial = {}) {
  const data = new Map(Object.entries(initial));
  return {
    read: async (key) => data.get(key),
    write: async (key, value) => {
      data.set(key, value);
    },
    remove: async (key) => {
      data.delete(key);
    },
  };
}

async function migrateFromLocalStorage(backend) {
  const storage = globalThis.localStorage;
  if (!storage) return;
  const installation = storage.getItem(LEGACY_KEYS.installation);
  const session = storage.getItem(LEGACY_KEYS.session);
  if (installation && !(await backend.read(INSTALLATION_KEY))) {
    await backend.write(INSTALLATION_KEY, installation);
  }
  if (session && !(await backend.read(SESSION_KEY))) {
    try {
      await backend.write(SESSION_KEY, JSON.parse(session));
    } catch {
      // corrupt legacy value: ignore, the user signs in again
    }
  }
  storage.removeItem(LEGACY_KEYS.installation);
  storage.removeItem(LEGACY_KEYS.session);
}

/**
 * The desktop app (step 7.4) keeps these in its own store, encrypted with the Windows
 * account's key (Electron safeStorage), instead of IndexedDB.
 * @returns {SessionBackend | null}
 */
export function desktopBackend(desktop = globalThis.acposDesktop) {
  const store = desktop?.secureStore;
  if (!store) return null;
  return {
    read: async (key) => (await store.read(key)) ?? undefined,
    write: (key, value) => store.write(key, value),
    remove: (key) => store.remove(key),
  };
}

/** @param {SessionBackend} [backend] */
export function createSessionStore(backend) {
  let cache = { loaded: false, installationId: null, session: null };
  let loading = null;
  const getBackend = () => (backend = backend ?? desktopBackend() ?? indexedDbBackend());

  function requireLoaded() {
    if (!cache.loaded) throw new Error("sessionStore.load() must finish before use");
  }

  return {
    /** Read from storage once; safe to call repeatedly. */
    load() {
      loading =
        loading ??
        (async () => {
          const b = getBackend();
          await migrateFromLocalStorage(b);
          let installationId = await b.read(INSTALLATION_KEY);
          if (!installationId) {
            installationId = uuidv7(); // ADR-042
            await b.write(INSTALLATION_KEY, installationId);
          }
          cache = { loaded: true, installationId, session: (await b.read(SESSION_KEY)) ?? null };
        })();
      return loading;
    },

    get loaded() {
      return cache.loaded;
    },

    /** Stable id for this installation (UUIDv7). */
    installationId() {
      requireLoaded();
      return cache.installationId;
    },

    /** @returns {Session | null} */
    getSession() {
      requireLoaded();
      return cache.session;
    },

    /** @param {Session} session */
    async setSession(session) {
      requireLoaded();
      await getBackend().write(SESSION_KEY, session);
      cache = { ...cache, session };
    },

    async clearSession() {
      requireLoaded();
      cache = { ...cache, session: null };
      await getBackend().remove(SESSION_KEY);
    },
  };
}

export const sessionStore = createSessionStore();
