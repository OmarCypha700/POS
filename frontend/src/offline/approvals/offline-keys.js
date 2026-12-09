import Big from "big.js";

import { offlineMessage } from "@/domain/offline-approval";

/**
 * Managers' keys for approving on this till without internet (step 4.5, ADR-038, spike S6).
 *
 * Set up (online): a manager types their PIN on this till. The till makes an Ed25519 key pair
 * and keeps the private key only wrapped with a key derived from the PIN (PBKDF2-SHA256, then
 * AES-GCM). The server keeps the public key; its id is the key's id here.
 *
 * Approve (offline): the PIN unwraps the key in memory (it cannot be read back out) and the
 * till signs exactly what is approved (domain/offline-approval.js). A wrong PIN cannot unwrap
 * it; five wrong tries lock it on this till for 15 minutes (D13).
 *
 * The till forgets keys the server no longer lists (expired, removed, PIN changed).
 */

export const KEY_ITERATIONS = 600_000; // spike S6: about 0.3 s on a PC
export const MAX_TRIES = 5;
export const LOCK_MINUTES = 15;
const ALGORITHM = "Ed25519";

export class OfflineApprovalError extends Error {
  constructor(code, message, extra = {}) {
    super(message);
    this.name = "OfflineApprovalError";
    this.code = code;
    Object.assign(this, extra);
  }
}

function toBase64(buffer) {
  let text = "";
  for (const byte of new Uint8Array(buffer)) text += String.fromCharCode(byte);
  return btoa(text);
}

function subtleCrypto(subtle) {
  const found = subtle ?? globalThis.crypto?.subtle;
  if (!found) throw new OfflineApprovalError("unsupported", "This browser cannot approve without internet.");
  return found;
}

async function pinKey(subtle, pin, salt, iterations) {
  const base = await subtle.importKey("raw", new TextEncoder().encode(pin), "PBKDF2", false, ["deriveKey"]);
  return subtle.deriveKey(
    { name: "PBKDF2", hash: "SHA-256", salt, iterations },
    base,
    { name: "AES-GCM", length: 256 },
    false,
    ["wrapKey", "unwrapKey"],
  );
}

/**
 * Make a key pair locked with the manager's PIN. Nothing is stored yet: the server must
 * accept the public key first (it checks the PIN too).
 * @returns {Promise<{ algorithm: string, public_key: string, wrapped: ArrayBuffer,
 *   salt: Uint8Array, iv: Uint8Array, iterations: number, ms: number }>}
 */
export async function makeOfflineKey(pin, { subtle, iterations = KEY_ITERATIONS } = {}) {
  const crypto = subtleCrypto(subtle);
  const started = Date.now();
  const pair = await crypto.generateKey({ name: ALGORITHM }, true, ["sign", "verify"]);
  const salt = globalThis.crypto.getRandomValues(new Uint8Array(16));
  const iv = globalThis.crypto.getRandomValues(new Uint8Array(12));
  const wrapping = await pinKey(crypto, pin, salt, iterations);
  const wrapped = await crypto.wrapKey("pkcs8", pair.privateKey, wrapping, { name: "AES-GCM", iv });
  const publicRaw = await crypto.exportKey("raw", pair.publicKey);
  return {
    algorithm: ALGORITHM,
    public_key: toBase64(publicRaw),
    wrapped,
    salt,
    iv,
    iterations,
    ms: Date.now() - started, // shown when set up (S6: measure on low-cost phones)
  };
}

/**
 * Set up offline approval for a manager on this till: make the key, register it with the
 * server (which checks the PIN), then keep it. Replaces this manager's earlier key here.
 * @param {{ repo: object, api: { createOfflineKey: Function }, approverId: string,
 *   pin: string, subtle?: SubtleCrypto, iterations?: number }} args
 */
export async function enrolOfflineKey({ repo, api, approverId, pin, subtle, iterations }) {
  const made = await makeOfflineKey(pin, { subtle, iterations });
  const server = await api.createOfflineKey({
    approver_id: approverId,
    pin,
    public_key: made.public_key,
    algorithm: made.algorithm,
  });
  const record = {
    id: server.id,
    membership_id: server.membership_id,
    name: server.name,
    actions: server.actions,
    limits: server.limits ?? {},
    expires_at: server.expires_at,
    algorithm: made.algorithm,
    public_key: made.public_key,
    wrapped: made.wrapped,
    salt: made.salt,
    iv: made.iv,
    iterations: made.iterations,
    failed_attempts: 0,
    locked_until: null,
    set_up_ms: made.ms,
  };
  await repo.transaction(["approval_keys"], async () => {
    for (const old of await repo.query("approval_keys", { index: "membership_id", equals: record.membership_id })) {
      await repo.delete("approval_keys", old.id);
    }
    await repo.put("approval_keys", record);
  });
  return record;
}

/** Keep only the keys the server still lists for this till, with its expiry and limits. */
export async function pruneOfflineKeys(repo, listed) {
  if (!Array.isArray(listed)) return;
  const byId = new Map(listed.map((row) => [row.id, row]));
  await repo.transaction(["approval_keys"], async () => {
    for (const key of await repo.query("approval_keys")) {
      const row = byId.get(key.id);
      if (!row) await repo.delete("approval_keys", key.id);
      else await repo.put("approval_keys", { ...key, name: row.name, actions: row.actions, limits: row.limits ?? {}, expires_at: row.expires_at });
    }
  });
}

/** Remove a key from this till (the server is told separately, when online). */
export async function forgetOfflineKey(repo, id) {
  await repo.delete("approval_keys", id);
}

function percentAllowed(key, action, percent) {
  if (action !== "sales.discount" || percent == null) return true;
  const limit = key.limits?.["sales.discount"]?.max_percent;
  return limit == null || new Big(percent).lte(limit);
}

/**
 * Managers who can approve this here without internet, by name.
 * @param {{ action: string, percent?: string|null, now?: number, membershipId?: string }} ask
 */
export async function offlineApprovers(repo, { action, percent = null, now = Date.now(), membershipId = null }) {
  const keys = await repo.query("approval_keys");
  return keys
    .filter(
      (key) =>
        new Date(key.expires_at).getTime() > now &&
        key.actions.includes(action) &&
        percentAllowed(key, action, percent) &&
        key.membership_id !== membershipId,
    )
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** All keys kept on this till, for Settings. */
export async function offlineKeys(repo) {
  return (await repo.query("approval_keys")).sort((a, b) => a.name.localeCompare(b.name));
}

/**
 * A manager approves without internet: their PIN unlocks their key and the till signs what is
 * approved. Returns the approval to put in the record's `approvals`.
 * @param {{ repo: object, keyId: string, pin: string, subtle?: SubtleCrypto, now?: number,
 *   fields: { action: string, record_id: string, target_type: string, target_id: string,
 *     amount: string, currency: string, percent?: string|null, requested_by: string } }} args
 */
export async function approveOffline({ repo, keyId, pin, fields, subtle, now = Date.now() }) {
  const crypto = subtleCrypto(subtle);
  const key = await repo.get("approval_keys", keyId);
  if (!key) throw new OfflineApprovalError("no_key", "This manager cannot approve on this till without internet.");
  if (new Date(key.expires_at).getTime() <= now) {
    throw new OfflineApprovalError("key_expired", "This manager's offline approval has expired. Approve online to renew it.");
  }
  if (key.locked_until && new Date(key.locked_until).getTime() > now) {
    const minutes = Math.max(1, Math.ceil((new Date(key.locked_until).getTime() - now) / 60_000));
    throw new OfflineApprovalError("pin_locked", `Too many wrong PINs. Try again in ${minutes} minutes.`);
  }
  let privateKey;
  try {
    const wrapping = await pinKey(crypto, pin, key.salt, key.iterations);
    privateKey = await crypto.unwrapKey("pkcs8", key.wrapped, wrapping, { name: "AES-GCM", iv: key.iv },
      { name: ALGORITHM }, false, ["sign"]);
  } catch {
    const tries = (key.failed_attempts ?? 0) + 1;
    const left = MAX_TRIES - tries;
    if (left <= 0) {
      await repo.put("approval_keys", {
        ...key,
        failed_attempts: 0,
        locked_until: new Date(now + LOCK_MINUTES * 60_000).toISOString(),
      });
      throw new OfflineApprovalError("pin_locked", `Too many wrong PINs. Locked on this till for ${LOCK_MINUTES} minutes.`);
    }
    await repo.put("approval_keys", { ...key, failed_attempts: tries });
    throw new OfflineApprovalError("wrong_pin", `Wrong PIN. ${left} ${left === 1 ? "try" : "tries"} left.`, {
      attemptsLeft: left,
    });
  }
  if (key.failed_attempts) await repo.put("approval_keys", { ...key, failed_attempts: 0, locked_until: null });
  const signedAt = new Date(now).toISOString();
  const signed = { ...fields, delegation_id: key.id, signed_at: signedAt };
  const signature = await crypto.sign({ name: ALGORITHM }, privateKey, new TextEncoder().encode(offlineMessage(signed)));
  return {
    action: fields.action,
    offline: {
      delegation_id: key.id,
      approver_membership_id: key.membership_id,
      amount: fields.amount,
      ...(fields.percent != null ? { percent: fields.percent } : {}),
      signed_at: signedAt,
      signature: toBase64(signature),
    },
  };
}
