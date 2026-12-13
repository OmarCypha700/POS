"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { describe, it } = require("node:test");

const { createSecureStore } = require("../src/secure-store");
const { authorityUrl, loadConfig, parseAddress, saveConfig, switchTarget } = require("../src/server-config");

const tempDir = () => fs.mkdtempSync(path.join(os.tmpdir(), "acpos-desktop-test-"));

/** A stand-in for safeStorage: reversible, but the file must not contain the plain text. */
function fakeCrypto({ available = true } = {}) {
  const flip = (buf) => Buffer.from(buf.map((b) => b ^ 0x5a));
  return {
    isAvailable: async () => available,
    encrypt: async (text) => flip(Buffer.from(text, "utf8")),
    decrypt: async (buffer) => flip(buffer).toString("utf8"),
  };
}

describe("server address", () => {
  it("accepts https addresses and keeps only the origin", () => {
    assert.deepEqual(parseAddress("pos.example.com", "cloud"), { origin: "https://pos.example.com" });
    assert.deepEqual(parseAddress(" https://pos.example.com/ ", "cloud"), { origin: "https://pos.example.com" });
    assert.deepEqual(parseAddress("https://192.168.1.20:8443", "local"), { origin: "https://192.168.1.20:8443" });
  });

  it("refuses plain http except to this computer, and never for the shop's local server", () => {
    assert.ok(parseAddress("http://pos.example.com", "cloud").problem);
    assert.deepEqual(parseAddress("http://localhost:8000", "cloud"), { origin: "http://localhost:8000" });
    assert.ok(parseAddress("http://localhost:8000", "local").problem);
    assert.ok(parseAddress("http://192.168.1.20", "local").problem);
  });

  it("refuses other schemes, paths and credentials", () => {
    for (const text of ["", "ftp://x.example", "file:///C:/", "https://x.example/api", "https://a:b@x.example", "https://x.example/?q=1", "https://"]) {
      assert.ok(parseAddress(text, "cloud").problem, text);
    }
  });

  it("fetches the shop's authority from the plain-http setup address", () => {
    assert.equal(authorityUrl("https://192.168.1.20:8443"), "http://192.168.1.20/connect/shop-ca.crt");
    assert.equal(authorityUrl("https://pos-server.local"), "http://pos-server.local/connect/shop-ca.crt");
  });
});

describe("saved server choice", () => {
  it("round-trips, and anything odd means 'set up again'", () => {
    const dir = tempDir();
    assert.equal(loadConfig(dir), null);
    saveConfig(dir, { mode: "local", origin: "https://localhost", authorityPem: "PEM" });
    assert.equal(loadConfig(dir).origin, "https://localhost");

    for (const bad of [
      { version: 2, mode: "cloud", origin: "https://x.example" },
      { version: 1, mode: "other", origin: "https://x.example" },
      { version: 1, mode: "cloud", origin: "http://x.example" },
      { version: 1, mode: "local", origin: "https://localhost" }, // no pinned authority
    ]) {
      fs.writeFileSync(path.join(dir, "server.json"), JSON.stringify(bad));
      assert.equal(loadConfig(dir), null, JSON.stringify(bad));
    }
    fs.writeFileSync(path.join(dir, "server.json"), "{not json");
    assert.equal(loadConfig(dir), null);
  });
});

describe("encrypted store", () => {
  it("keeps values encrypted on disk and reads them back", async () => {
    const dir = tempDir();
    const store = createSecureStore({ dir, crypto: fakeCrypto() });
    await store.write("session", { refresh_token: "very-secret-refresh" });
    await store.write("installation_id", "inst-1");
    const raw = fs.readFileSync(path.join(dir, "secure-store.bin"));
    assert.ok(!raw.toString("utf8").includes("very-secret-refresh"));

    const again = createSecureStore({ dir, crypto: fakeCrypto() });
    assert.deepEqual(await again.read("session"), { refresh_token: "very-secret-refresh" });
    assert.equal(await again.read("installation_id"), "inst-1");
    await again.remove("session");
    assert.equal(await again.read("session"), null);
    await again.clear();
    assert.equal(fs.existsSync(path.join(dir, "secure-store.bin")), false);
  });

  it("keeps writes in order (a rotated refresh token is never overtaken)", async () => {
    const dir = tempDir();
    const store = createSecureStore({ dir, crypto: fakeCrypto() });
    await Promise.all(Array.from({ length: 20 }, (_, i) => store.write("session", { n: i })));
    const again = createSecureStore({ dir, crypto: fakeCrypto() });
    assert.deepEqual(await again.read("session"), { n: 19 });
  });

  it("refuses to write when Windows can't encrypt, and never writes plain text", async () => {
    const dir = tempDir();
    const store = createSecureStore({ dir, crypto: fakeCrypto({ available: false }) });
    await assert.rejects(store.write("session", { a: 1 }));
    assert.equal(fs.existsSync(path.join(dir, "secure-store.bin")), false);
  });

  it("starts empty when the file can't be read on this account", async () => {
    const dir = tempDir();
    fs.writeFileSync(path.join(dir, "secure-store.bin"), "garbage");
    const store = createSecureStore({
      dir,
      crypto: { ...fakeCrypto(), decrypt: async () => { throw new Error("other account"); } },
    });
    const warn = console.warn;
    console.warn = () => {};
    try {
      assert.equal(await store.read("session"), null);
    } finally {
      console.warn = warn;
    }
  });
});

describe("switching to where a business moved (step 9.4)", () => {
  it("takes a secure address, as a cloud server", () => {
    assert.deepEqual(switchTarget("https://pos.example.com", "https://old.local"), {
      origin: "https://pos.example.com",
    });
  });

  it("refuses what Change server would refuse, and the server it already uses", () => {
    for (const bad of ["http://pos.example.com", "https://a:b@pos.example.com", "https://pos.example.com/x", ""]) {
      assert.ok(switchTarget(bad, "https://old.local").problem, bad);
    }
    assert.ok(switchTarget("https://pos.example.com/", "https://pos.example.com").problem);
  });

  it("forgets only the sign-in: the till keeps its identity", async () => {
    const dir = tempDir();
    const store = createSecureStore({ dir, crypto: fakeCrypto() });
    await store.write("installation_id", "till-1");
    await store.write("session", { token: "x" });
    await store.remove("session");
    const again = createSecureStore({ dir, crypto: fakeCrypto() });
    assert.equal(await again.read("installation_id"), "till-1");
    assert.equal(await again.read("session"), null);
  });
});
