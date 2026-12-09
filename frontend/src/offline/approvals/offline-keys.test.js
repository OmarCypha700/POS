import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { afterEach, describe, expect, it } from "vitest";

import { offlineMessage } from "@/domain/offline-approval";

import { closeRepos, freshRepo } from "../test-support";
import {
  approveOffline, enrolOfflineKey, offlineApprovers, offlineKeys, pruneOfflineKeys,
} from "./offline-keys";

const VECTORS = JSON.parse(
  readFileSync(fileURLToPath(new URL("../../../../contracts/test-vectors/offline-approval.json", import.meta.url)), "utf8"),
);
const { subtle } = globalThis.crypto;
const bytes = (b64) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
const FAST = 1000; // PBKDF2 rounds for tests only; the app uses KEY_ITERATIONS

afterEach(closeRepos);

describe("the signed text (shared vectors with the server)", () => {
  it.each(VECTORS.cases)("builds and signs the $name case exactly as the server checks it", async (c) => {
    expect(offlineMessage(c.fields)).toBe(c.message);
    const key = await subtle.importKey("pkcs8", bytes(VECTORS.key.private_key_pkcs8), { name: "Ed25519" }, false, ["sign"]);
    const signature = await subtle.sign({ name: "Ed25519" }, key, new TextEncoder().encode(c.message));
    expect(btoa(String.fromCharCode(...new Uint8Array(signature)))).toBe(c.signature);
  });

  it.each(VECTORS.tampered)("a changed detail ($change) no longer matches the signature", async (t) => {
    const c = VECTORS.cases.find((x) => x.name === t.case);
    const pub = await subtle.importKey("raw", bytes(VECTORS.key.public_key), { name: "Ed25519" }, false, ["verify"]);
    const text = new TextEncoder().encode(offlineMessage({ ...c.fields, ...t.change }));
    expect(await subtle.verify({ name: "Ed25519" }, pub, bytes(c.signature), text)).toBe(t.valid);
  });
});

const SUPERVISOR = "01938a00-0000-7000-8000-0000000000aa";

function fakeApi(overrides = {}) {
  const calls = [];
  return {
    calls,
    async createOfflineKey(body) {
      calls.push(body);
      return {
        id: `01938a00-0000-7000-8000-00000000000${calls.length}`,
        membership_id: body.approver_id,
        name: "Ama Supervisor",
        actions: ["sales.refund", "sales.void", "sales.discount"],
        limits: { "sales.discount": { max_percent: "10" } },
        expires_at: new Date(Date.now() + 7 * 86_400_000).toISOString(),
        ...overrides,
      };
    },
  };
}

const RETURN = {
  action: "sales.refund", record_id: "r1", target_type: "sale", target_id: "s1",
  amount: "35.00", currency: "GHS", requested_by: "m1",
};

describe("offline approval keys on the till (step 4.5)", () => {
  it("keeps a key locked with the PIN, and the PIN signs an approval the public key verifies", async () => {
    const repo = freshRepo();
    const api = fakeApi();
    const key = await enrolOfflineKey({ repo, api, approverId: SUPERVISOR, pin: "4826", iterations: FAST });
    expect(api.calls[0]).toMatchObject({ approver_id: SUPERVISOR, pin: "4826", algorithm: "Ed25519" });
    const stored = await repo.get("approval_keys", key.id);
    expect(stored.public_key).toBe(api.calls[0].public_key);
    expect(JSON.stringify(stored)).not.toContain("4826"); // the PIN itself is never kept

    const ref = await approveOffline({ repo, keyId: key.id, pin: "4826", fields: RETURN });
    expect(ref).toMatchObject({
      action: "sales.refund",
      offline: { delegation_id: key.id, approver_membership_id: SUPERVISOR, amount: "35.00" },
    });
    const pub = await subtle.importKey("raw", bytes(stored.public_key), { name: "Ed25519" }, false, ["verify"]);
    const text = offlineMessage({ ...RETURN, delegation_id: key.id, signed_at: ref.offline.signed_at });
    expect(await subtle.verify({ name: "Ed25519" }, pub, bytes(ref.offline.signature), new TextEncoder().encode(text))).toBe(true);
  });

  it("refuses a wrong PIN, counts tries and locks after five", async () => {
    const repo = freshRepo();
    const key = await enrolOfflineKey({ repo, api: fakeApi(), approverId: SUPERVISOR, pin: "4826", iterations: FAST });
    const attempt = (pin) => approveOffline({ repo, keyId: key.id, pin, fields: RETURN });
    await expect(attempt("1111")).rejects.toMatchObject({ code: "wrong_pin", attemptsLeft: 4 });
    for (let i = 0; i < 3; i += 1) await attempt("1111").catch(() => {});
    await expect(attempt("1111")).rejects.toMatchObject({ code: "pin_locked" });
    await expect(attempt("4826")).rejects.toMatchObject({ code: "pin_locked" }); // even the right one, for now
    const later = Date.now() + 16 * 60_000;
    await expect(approveOffline({ repo, keyId: key.id, pin: "4826", fields: RETURN, now: later })).resolves.toHaveProperty("offline");
  });

  it("offers only managers whose key covers the action, is in date and allows the discount", async () => {
    const repo = freshRepo();
    await enrolOfflineKey({ repo, api: fakeApi(), approverId: SUPERVISOR, pin: "4826", iterations: FAST });
    expect(await offlineApprovers(repo, { action: "sales.refund" })).toHaveLength(1);
    expect(await offlineApprovers(repo, { action: "sales.discount", percent: "10.00" })).toHaveLength(1);
    expect(await offlineApprovers(repo, { action: "sales.discount", percent: "14.50" })).toHaveLength(0);
    expect(await offlineApprovers(repo, { action: "sales.refund", membershipId: SUPERVISOR })).toHaveLength(0);
    expect(await offlineApprovers(repo, { action: "sales.refund", now: Date.now() + 8 * 86_400_000 })).toHaveLength(0);
  });

  it("replaces a manager's older key and forgets keys the server no longer lists", async () => {
    const repo = freshRepo();
    const api = fakeApi();
    await enrolOfflineKey({ repo, api, approverId: SUPERVISOR, pin: "4826", iterations: FAST });
    const second = await enrolOfflineKey({ repo, api, approverId: SUPERVISOR, pin: "4826", iterations: FAST });
    expect((await offlineKeys(repo)).map((k) => k.id)).toEqual([second.id]);
    await pruneOfflineKeys(repo, [{ ...second, expires_at: "2027-01-01T00:00:00Z" }]);
    expect((await offlineKeys(repo))[0].expires_at).toBe("2027-01-01T00:00:00Z");
    await pruneOfflineKeys(repo, []);
    expect(await offlineKeys(repo)).toEqual([]);
  });
});
