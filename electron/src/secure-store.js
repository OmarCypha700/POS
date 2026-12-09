"use strict";

/**
 * Sign-in tokens and the installation id, encrypted with Electron's safeStorage (Windows
 * DPAPI: only this Windows account on this computer can read them). Step 7.4, ADR-054, doc 08
 * §3. The async API is used: the sync one is removed in Electron 46.
 *
 * `crypto` is { isAvailable(), encrypt(text), decrypt(buffer) } so tests can use a fake.
 */

const fs = require("node:fs");
const path = require("node:path");

function electronCrypto(safeStorage) {
  return {
    isAvailable: () => safeStorage.isAsyncEncryptionAvailable(),
    encrypt: (text) => safeStorage.encryptStringAsync(text),
    decrypt: async (buffer) => (await safeStorage.decryptStringAsync(buffer)).result,
  };
}

function createSecureStore({ dir, crypto }) {
  const file = path.join(dir, "secure-store.bin");
  let data = null;
  let queue = Promise.resolve();

  async function load() {
    if (data) return data;
    try {
      data = JSON.parse(await crypto.decrypt(fs.readFileSync(file)));
    } catch (error) {
      // No file yet, or it can't be read on this account: start empty (sign in again).
      if (error.code !== "ENOENT") console.warn("secure store unreadable; starting empty");
      data = {};
    }
    return data;
  }

  async function save() {
    if (!(await crypto.isAvailable())) throw new Error("Windows can't encrypt the sign-in on this account.");
    const encrypted = await crypto.encrypt(JSON.stringify(data));
    fs.mkdirSync(dir, { recursive: true });
    const temp = `${file}.tmp`;
    fs.writeFileSync(temp, encrypted);
    fs.renameSync(temp, file);
  }

  // Writes one at a time, in order: a rotated refresh token must not be overtaken.
  const serial = (work) => (queue = queue.then(work, work));

  return {
    read: (key) => serial(async () => (await load())[key] ?? null),
    write: (key, value) =>
      serial(async () => {
        await load();
        data[key] = value;
        await save();
      }),
    remove: (key) =>
      serial(async () => {
        await load();
        delete data[key];
        await save();
      }),
    clear: () =>
      serial(async () => {
        data = {};
        fs.rmSync(file, { force: true });
      }),
  };
}

module.exports = { createSecureStore, electronCrypto };
