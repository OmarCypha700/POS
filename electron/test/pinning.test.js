"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { describe, it } = require("node:test");

const { chainFromElectron, fingerprintOf, normaliseFingerprint, verifyPinned } = require("../src/pinning");

const fixture = (name) => fs.readFileSync(path.join(__dirname, "fixtures", name), "utf8");
const SHOP_CA = fixture("shop-ca.pem");
const NOW = new Date("2026-12-08T12:00:00Z");
const check = (leafName, hostname = "localhost", authorityPem = SHOP_CA) =>
  verifyPinned({ chain: [fixture(leafName)], hostname, authorityPem, now: NOW });

describe("fingerprints", () => {
  it("accepts the usual ways of writing one", () => {
    const hex = "AB".repeat(32);
    assert.equal(normaliseFingerprint("ab:".repeat(31) + "ab"), hex);
    assert.equal(normaliseFingerprint(` ${"ab ".repeat(32)}`), hex);
    assert.equal(normaliseFingerprint("ab".repeat(31)), null, "too short");
    assert.equal(normaliseFingerprint("not a fingerprint"), null);
  });

  it("matches the shop authority's published fingerprint", () => {
    assert.equal(fingerprintOf(SHOP_CA), normaliseFingerprint(fixture("shop-ca.fingerprint")));
    assert.notEqual(fingerprintOf(fixture("rogue-ca.pem")), fingerprintOf(SHOP_CA));
  });
});

describe("the local server's certificate", () => {
  it("is accepted when the shop's authority signed it for this address", () => {
    assert.deepEqual(check("server.pem", "localhost"), { ok: true, why: "" });
    assert.equal(check("server.pem", "127.0.0.1").ok, true);
  });

  it("is refused when another authority signed it, even a valid one", () => {
    assert.deepEqual(check("rogue-server.pem"), { ok: false, why: "not signed by the shop's certificate authority" });
  });

  it("is refused when it names the shop's authority but wasn't signed by it", () => {
    assert.equal(check("forged-server.pem").ok, false);
  });

  it("is refused for another address", () => {
    assert.deepEqual(check("server-other-host.pem"), { ok: false, why: "certificate is for another address" });
    assert.equal(check("server.pem", "192.168.1.20").ok, false);
  });

  it("is refused when out of date", () => {
    assert.deepEqual(check("server-expired.pem"), { ok: false, why: "certificate out of date" });
  });

  it("is refused when the pinned authority is someone else's", () => {
    assert.equal(check("server.pem", "localhost", fixture("rogue-ca.pem")).ok, false);
  });

  it("is refused when the pinned 'authority' is only a server certificate", () => {
    assert.equal(check("server.pem", "localhost", fixture("server.pem")).ok, false);
  });

  it("is refused when unreadable or missing", () => {
    assert.equal(verifyPinned({ chain: ["junk"], hostname: "localhost", authorityPem: SHOP_CA, now: NOW }).ok, false);
    assert.equal(verifyPinned({ chain: [], hostname: "localhost", authorityPem: SHOP_CA, now: NOW }).ok, false);
  });

  it("ignores a rogue authority the server adds to its chain", () => {
    const chain = [fixture("rogue-server.pem"), fixture("rogue-ca.pem")];
    assert.equal(verifyPinned({ chain, hostname: "localhost", authorityPem: SHOP_CA, now: NOW }).ok, false);
  });
});

describe("Electron's certificate objects", () => {
  it("become a chain, the server's first, without looping", () => {
    const ca = { data: SHOP_CA };
    ca.issuerCert = ca; // a self-signed root points at itself
    const leaf = { data: fixture("server.pem"), issuerCert: ca };
    assert.deepEqual(chainFromElectron(leaf), [fixture("server.pem"), SHOP_CA]);
  });
});
