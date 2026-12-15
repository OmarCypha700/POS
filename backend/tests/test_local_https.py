"""Step 4B.2: HTTPS on the shop's own network (spike S7, decision D-B2, doc 17 §7).

The shop's certificate authority must sign a server certificate that a client trusting
only that authority accepts, and be unable to vouch for any public website."""

import datetime
import io
import ipaddress
import ssl

import pytest
from cryptography import x509
from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APIClient

from apps.onboarding import local_tls


def _set_up(folder, **kwargs):
    args = {"shop_name": "Kofi Stores", "names": ["pos.local"], "ips": ["192.168.1.10"]}
    return local_tls.set_up(folder, **{**args, **kwargs})


def _load(folder, name):
    return x509.load_pem_x509_certificate((folder / name).read_bytes())


def test_the_server_certificate_is_trusted_through_the_shops_authority(tmp_path):
    info = _set_up(tmp_path)
    assert info["made_authority"] and info["names"] == ["pos.local"]
    ca, server = _load(tmp_path, local_tls.CA_CERT), _load(tmp_path, local_tls.SERVER_CERT)

    server.verify_directly_issued_by(ca)
    sans = server.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert set(sans.get_values_for_type(x509.DNSName)) == {"pos.local", "localhost"}
    assert {str(ip) for ip in sans.get_values_for_type(x509.IPAddress)} == {
        "192.168.1.10",
        "127.0.0.1",
    }
    days = (server.not_valid_after_utc - server.not_valid_before_utc).days
    assert days <= 825  # Apple's limit for certificates from an installed authority
    assert info["authority_fingerprint"] == local_tls.fingerprint(ca)

    # A TLS client that trusts only the shop's authority accepts the server's certificate.
    client = ssl.create_default_context(cafile=str(tmp_path / local_tls.CA_CERT))
    server_side = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_side.load_cert_chain(tmp_path / local_tls.SERVER_CERT, tmp_path / local_tls.SERVER_KEY)
    for host in ("pos.local", "192.168.1.10"):
        c_in, c_out, s_in, s_out = (ssl.MemoryBIO() for _ in range(4))
        tls_client = client.wrap_bio(c_in, c_out, server_hostname=host)
        tls_server = server_side.wrap_bio(s_in, s_out, server_side=True)
        for _ in range(10):
            done = 0
            for side, out, into in ((tls_client, c_out, s_in), (tls_server, s_out, c_in)):
                try:
                    side.do_handshake()
                    done += 1
                except ssl.SSLWantReadError:
                    pass
                into.write(out.read())
            if done == 2:
                break
        assert tls_client.getpeercert()["subject"], host


def test_the_authority_is_limited_to_the_shop(tmp_path):
    _set_up(tmp_path)
    ca = _load(tmp_path, local_tls.CA_CERT)
    ext = ca.extensions.get_extension_for_class(x509.NameConstraints)
    assert ext.critical
    names = {t.value for t in ext.value.permitted_subtrees if isinstance(t, x509.DNSName)}
    assert names == {"pos.local", "localhost"}
    networks = {t.value for t in ext.value.permitted_subtrees if isinstance(t, x509.IPAddress)}
    assert ipaddress.ip_network("192.168.0.0/16") in networks
    assert all(net.is_private for net in networks)
    basic = ca.extensions.get_extension_for_class(x509.BasicConstraints).value
    assert basic.ca and basic.path_length == 0


def test_public_addresses_and_wildcards_are_refused(tmp_path):
    with pytest.raises(local_tls.TlsError):
        _set_up(tmp_path, ips=["8.8.8.8"])
    with pytest.raises(local_tls.TlsError):
        _set_up(tmp_path, names=["*.example.com"])
    with pytest.raises(local_tls.TlsError):
        _set_up(tmp_path, names=[], ips=[])
    assert not (tmp_path / local_tls.CA_KEY).exists()


def test_renewing_keeps_the_authority_unless_a_new_name_needs_one(tmp_path):
    first = _set_up(tmp_path)
    again = _set_up(tmp_path, ips=["192.168.1.20"])
    # Tills that installed the authority keep trusting the server after a new address.
    assert not again["made_authority"]
    assert again["authority_fingerprint"] == first["authority_fingerprint"]

    with pytest.raises(local_tls.TlsError, match="new-authority"):
        _set_up(tmp_path, names=["till-server.lan"])
    fresh = _set_up(tmp_path, names=["till-server.lan"], new_authority=True)
    assert fresh["made_authority"]
    assert fresh["authority_fingerprint"] != first["authority_fingerprint"]


def test_renewal_is_flagged_a_month_before_expiry(tmp_path, monkeypatch):
    _set_up(tmp_path)
    assert local_tls.read_info(tmp_path)["renew_due"] is False
    later = datetime.datetime.now(datetime.UTC) + datetime.timedelta(
        days=local_tls.SERVER_DAYS - 10
    )
    monkeypatch.setattr(local_tls, "_now", lambda: later)
    assert local_tls.read_info(tmp_path)["renew_due"] is True


def test_the_caddyfile_serves_https_and_only_the_connect_page_over_http(tmp_path):
    _set_up(tmp_path, app_port=8123)
    text = (tmp_path / local_tls.CADDYFILE).read_text(encoding="utf-8")
    assert "admin off" in text and "auto_https off" in text
    assert "https://:443" in text and "reverse_proxy 127.0.0.1:8123" in text
    assert "@connect path /connect /connect/*" in text
    assert "redir https://{host}{uri} 308" in text
    assert (tmp_path / local_tls.SERVER_KEY).as_posix() in text


@pytest.mark.django_db
def test_the_certificates_command(tmp_path):
    out = io.StringIO()
    with override_settings(LOCAL_TLS_DIR=tmp_path):
        call_command("certificates_local", name=["pos.local"], ip=["192.168.1.10"], stdout=out)
    assert (tmp_path / local_tls.INFO).is_file()
    assert local_tls.read_info(tmp_path)["authority_fingerprint"] in out.getvalue()


@pytest.mark.django_db
def test_the_connect_page_exists_only_on_a_local_server_with_https(tmp_path):
    client = APIClient()
    assert client.get("/connect/").status_code == 404  # cloud
    with override_settings(
        DEPLOYMENT_MODE="local",
        LOCAL_TLS_DIR=tmp_path,
        ALLOWED_HOSTS=["testserver", "192.168.1.10"],
    ):
        assert client.get("/connect/").status_code == 404  # no certificates yet
        info = _set_up(tmp_path)
        page = client.get("/connect/", HTTP_HOST="192.168.1.10")
        assert page.status_code == 200
        html = page.content.decode()
        assert info["authority_fingerprint"] in html
        assert "<svg" in html  # the QR code
        cert = client.get("/connect/shop-ca.crt", HTTP_HOST="192.168.1.10")
        assert cert.status_code == 200
        assert cert["Content-Type"] == "application/x-x509-ca-cert"
        assert (
            b"".join(cert.streaming_content if cert.streaming else [cert.content])
            == (tmp_path / local_tls.CA_CERT).read_bytes()
        )
        assert local_tls.CA_KEY not in html


@pytest.mark.django_db
def test_the_installation_endpoint_tells_the_sign_in_page_whether_to_offer_sign_up():
    client = APIClient()
    cloud = client.get("/api/v1/auth/installation").json()
    assert cloud["signup_open"] is True
    with override_settings(DEPLOYMENT_MODE="local", SIGNUP_OPEN=False, SIGNUP_FIRST_BUSINESS=False):
        local = client.get("/api/v1/auth/installation").json()
    assert (local["deployment_mode"], local["signup_open"]) == ("local", False)
    assert local["business_types"], "Settings offers them on a local server too"
