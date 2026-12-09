"""Test certificates for electron/test/pinning.test.js (step 7.4). Certificates only, no keys."""
import datetime as dt, ipaddress, sys
from pathlib import Path
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

out = Path(sys.argv[1])
now = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)
def name(cn): return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
def ca(cn):
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder().subject_name(name(cn)).issuer_name(name(cn)).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now).not_valid_after(now + dt.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False,
                           key_encipherment=False, data_encipherment=False, key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
            .sign(key, hashes.SHA256()))
    return key, cert
def leaf(issuer_name, issuer_key, *, days=365, start=now, names=("localhost",), ips=("127.0.0.1",)):
    key = ec.generate_private_key(ec.SECP256R1())
    san = [x509.DNSName(n) for n in names] + [x509.IPAddress(ipaddress.ip_address(i)) for i in ips]
    return (x509.CertificateBuilder().subject_name(name("Shop server")).issuer_name(issuer_name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(start).not_valid_after(start + dt.timedelta(days=days))
            .add_extension(x509.SubjectAlternativeName(san), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(issuer_key, hashes.SHA256()))
def pem(c): return c.public_bytes(serialization.Encoding.PEM).decode()
ka, a = ca("Test Shop CA")
kb, b = ca("Rogue CA")
files = {
    "shop-ca.pem": pem(a),
    "rogue-ca.pem": pem(b),
    "server.pem": pem(leaf(a.subject, ka)),
    "server-other-host.pem": pem(leaf(a.subject, ka, names=("till.example",), ips=())),
    "server-expired.pem": pem(leaf(a.subject, ka, start=now - dt.timedelta(days=400), days=30)),
    "rogue-server.pem": pem(leaf(b.subject, kb)),
    # Claims the shop CA as issuer but is signed by the rogue key.
    "forged-server.pem": pem(leaf(a.subject, kb)),
}
for n, t in files.items(): (out / n).write_text(t)
(out / "shop-ca.fingerprint").write_text(a.fingerprint(hashes.SHA256()).hex(":").upper() + "\n")
print("ok", len(files))
