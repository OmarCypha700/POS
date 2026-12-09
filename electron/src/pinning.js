"use strict";

/**
 * The shop's local server is trusted only through the certificate authority pinned at setup
 * (step 7.4, ADR-054, S7 option C). Windows never has to trust the shop's certificate, and
 * any other certificate is refused, even one Windows would accept.
 *
 * Pure Node (no Electron), so it is tested directly (test/pinning.test.js).
 */

const { X509Certificate } = require("node:crypto");
const net = require("node:net");

/** "ab:CD …" or "abcd…" → "ABCD…" (64 hex digits), or null when it isn't a SHA-256. */
function normaliseFingerprint(text) {
  const hex = String(text ?? "").replace(/[^0-9a-f]/gi, "").toUpperCase();
  return hex.length === 64 ? hex : null;
}

/** The SHA-256 fingerprint of a PEM certificate, as 64 hex digits. */
function fingerprintOf(pem) {
  return normaliseFingerprint(new X509Certificate(pem).fingerprint256);
}

function within(cert, now) {
  return new Date(cert.validFrom) <= now && now <= new Date(cert.validTo);
}

/**
 * Whether a server's certificate chain is good for `hostname`, judged only against the pinned
 * authority. `chain` is PEM certificates, the server's own first. Returns { ok, why }.
 */
function verifyPinned({ chain, hostname, authorityPem, now = new Date() }) {
  let authority;
  let certs;
  try {
    authority = new X509Certificate(authorityPem);
    certs = chain.map((pem) => new X509Certificate(pem));
  } catch {
    return { ok: false, why: "unreadable certificate" };
  }
  if (!certs.length) return { ok: false, why: "no certificate" };
  const leaf = certs[0];
  if (!within(leaf, now)) return { ok: false, why: "certificate out of date" };
  const host = String(hostname).replace(/^\[|\]$/g, "");
  const matches = net.isIP(host) ? leaf.checkIP(host) : leaf.checkHost(host);
  if (!matches) return { ok: false, why: "certificate is for another address" };
  if (!authority.ca || !within(authority, now)) return { ok: false, why: "pinned authority unusable" };

  // Walk up the chain the server sent until a certificate signed by the pinned authority.
  let current = leaf;
  for (let step = 0; step < 4; step += 1) {
    if (current.checkIssued(authority) && current.verify(authority.publicKey)) return { ok: true, why: "" };
    const issuer = certs.find(
      (c) => c !== current && c.ca && within(c, now) && current.checkIssued(c) && current.verify(c.publicKey),
    );
    if (!issuer) break;
    current = issuer;
  }
  return { ok: false, why: "not signed by the shop's certificate authority" };
}

/** An Electron Certificate (with issuerCert links) as PEM certificates, the server's first. */
function chainFromElectron(certificate) {
  const out = [];
  for (let c = certificate; c && out.length < 6; c = c.issuerCert) {
    if (!c.data || out.includes(c.data)) break;
    out.push(c.data);
  }
  return out;
}

module.exports = { normaliseFingerprint, fingerprintOf, verifyPinned, chainFromElectron };
