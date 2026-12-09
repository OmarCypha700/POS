"""HTTPS on a shop's own network (step 4B.2, spike S7, decision D-B2).

Browsers let the app start offline and sign manager approvals only on a secure address, so
tills must reach the local server over HTTPS that they trust. A public certificate cannot
work without the internet, so each shop gets its **own certificate authority**, made at
install. Each till installs that authority's certificate once (from the /connect/ page).

The authority is limited by name constraints to the shop's own names, `localhost` and
private network addresses: even if its key were stolen, it could not be used to imitate
any other website. Its key stays on the server PC, in LOCAL_TLS_DIR.
"""

import datetime
import ipaddress
import json
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

CA_YEARS = 10
# Apple devices accept certificates from an installed authority for at most 825 days.
SERVER_DAYS = 800
RENEW_WITHIN_DAYS = 30
PRIVATE_NETWORKS = [
    ipaddress.ip_network(n)
    for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8")
]

CA_CERT, CA_KEY = "shop-ca.crt", "shop-ca.key"
SERVER_CERT, SERVER_KEY = "server.crt", "server.key"
INFO, CADDYFILE = "info.json", "Caddyfile"


class TlsError(Exception):
    pass


def _now():
    return datetime.datetime.now(datetime.UTC)


def _write_key(path, key):
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    try:
        path.chmod(0o600)
    except OSError:
        pass  # Windows: the folder's permissions apply


def _clean_names(names):
    cleaned = []
    for name in names:
        name = name.strip().lower().rstrip(".")
        if not name or "*" in name or "/" in name:
            raise TlsError(f"{name!r} is not a usable server name.")
        if name not in cleaned:
            cleaned.append(name)
    return cleaned


def _clean_ips(ips):
    cleaned = []
    for ip in ips:
        address = ipaddress.ip_address(ip.strip())
        if not any(address in net for net in PRIVATE_NETWORKS):
            raise TlsError(f"{address} is not a private network address (192.168.x.x, 10.x.x.x…).")
        if address not in cleaned:
            cleaned.append(address)
    return cleaned


def fingerprint(cert):
    """SHA-256 fingerprint as people compare it: AB:CD:…"""
    return cert.fingerprint(hashes.SHA256()).hex(":").upper()


def make_authority(folder, *, shop_name, names):
    """A new certificate authority for this shop, limited to `names`, localhost and private
    addresses."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Alfa Calix POS"),
            x509.NameAttribute(
                NameOID.COMMON_NAME, f"{shop_name[:40]} till connection (this shop only)"
            ),
        ]
    )
    now = _now()
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=365 * CA_YEARS))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.NameConstraints(
                permitted_subtrees=[
                    *(x509.DNSName(n) for n in [*names, "localhost"]),
                    *(x509.IPAddress(net) for net in PRIVATE_NETWORKS),
                ],
                excluded_subtrees=None,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    folder.mkdir(parents=True, exist_ok=True)
    _write_key(folder / CA_KEY, key)
    (folder / CA_CERT).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return cert, key


def _load_authority(folder):
    try:
        cert = x509.load_pem_x509_certificate((folder / CA_CERT).read_bytes())
        key = serialization.load_pem_private_key((folder / CA_KEY).read_bytes(), password=None)
    except FileNotFoundError:
        return None, None
    return cert, key


def _allowed_names(ca_cert):
    constraints = ca_cert.extensions.get_extension_for_class(x509.NameConstraints).value
    return {t.value for t in constraints.permitted_subtrees if isinstance(t, x509.DNSName)}


def make_server_certificate(folder, ca_cert, ca_key, *, names, ips):
    key = ec.generate_private_key(ec.SECP256R1())
    now = _now()
    sans = [
        *(x509.DNSName(n) for n in [*names, "localhost"]),
        *(x509.IPAddress(ip) for ip in [*ips, ipaddress.ip_address("127.0.0.1")]),
    ]
    cert = (
        x509.CertificateBuilder()
        .subject_name(
            x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, (names or ["localhost"])[0])])
        )
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=SERVER_DAYS))
        .add_extension(x509.SubjectAlternativeName(sans), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )
    _write_key(folder / SERVER_KEY, key)
    (folder / SERVER_CERT).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return cert


def caddyfile(folder, *, app_port=8000, log_dir=None):
    """Caddy in front: HTTPS on 443 to the app; on plain HTTP only the /connect/ page (a till
    needs it before it trusts the shop's certificate); everything else moves to HTTPS."""
    crt = (folder / SERVER_CERT).as_posix()
    key = (folder / SERVER_KEY).as_posix()
    upstream = f"127.0.0.1:{app_port}"
    log = ""
    if log_dir is not None:
        # Errors only, kept small: 5 files of 10 MB at most.
        log = f"""
	log {{
		output file "{(Path(log_dir) / "https.log").as_posix()}" {{
			roll_size 10MiB
			roll_keep 5
		}}
		level WARN
	}}"""
    return f"""# Made by `localserver.py certificates` (step 4B.2). Do not edit: it is rewritten.
{{
	admin off
	auto_https off{log}
}}

https://:443 {{
	tls "{crt}" "{key}"
	reverse_proxy {upstream}
}}

http://:80 {{
	@connect path /connect /connect/*
	handle @connect {{
		reverse_proxy {upstream}
	}}
	handle {{
		redir https://{{host}}{{uri}} 308
	}}
}}
"""


def set_up(folder, *, shop_name, names, ips, new_authority=False, app_port=8000, log_dir=None):
    """Make (or keep) the shop's authority, then a fresh server certificate and Caddyfile.
    Returns the info written to info.json."""
    folder = Path(folder)
    names, ips = _clean_names(names), _clean_ips(ips)
    if not names and not ips:
        raise TlsError("Give at least one --name or --ip that tills will use.")
    ca_cert, ca_key = (None, None) if new_authority else _load_authority(folder)
    made_authority = ca_cert is None
    if ca_cert is not None:
        outside = sorted(set(names) - _allowed_names(ca_cert))
        if outside:
            raise TlsError(
                f"The shop's certificate authority does not cover {', '.join(outside)}. Use "
                "--new-authority (then every till must install the new certificate)."
            )
    else:
        ca_cert, ca_key = make_authority(folder, shop_name=shop_name, names=names)
    server = make_server_certificate(folder, ca_cert, ca_key, names=names, ips=ips)
    text = caddyfile(folder, app_port=app_port, log_dir=log_dir)
    (folder / CADDYFILE).write_text(text, encoding="utf-8")
    info = {
        "names": names,
        "ips": [str(ip) for ip in ips],
        "authority_fingerprint": fingerprint(ca_cert),
        "authority_expires": ca_cert.not_valid_after_utc.date().isoformat(),
        "server_expires": server.not_valid_after_utc.date().isoformat(),
        "made_authority": made_authority,
    }
    (folder / INFO).write_text(json.dumps(info, indent=2), encoding="utf-8")
    return info


def read_info(folder):
    path = Path(folder) / INFO
    if not path.is_file():
        return None
    info = json.loads(path.read_text(encoding="utf-8"))
    expires = datetime.date.fromisoformat(info["server_expires"])
    info["renew_due"] = (expires - _now().date()).days <= RENEW_WITHIN_DAYS
    return info


def authority_pem(folder):
    path = Path(folder) / CA_CERT
    return path.read_bytes() if path.is_file() else None
