"""The authenticator-code check and the vault encryption (cc.core)."""

import pytest

from cc.core import crypto, totp

# RFC 6238 appendix B, HMAC-SHA1: the secret is the ASCII text "12345678901234567890".
RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


@pytest.mark.parametrize(
    "at, expected",
    [
        (59, "94287082"),
        (1111111109, "07081804"),
        (1111111111, "14050471"),
        (1234567890, "89005924"),
        (2000000000, "69279037"),
        (20000000000, "65353130"),
    ],
)
def test_codes_match_the_rfc_test_values(at, expected):
    assert totp.code_at(RFC_SECRET, totp.step_of(at), digits=8) == expected
    assert totp.code_at(RFC_SECRET, totp.step_of(at)) == expected[-6:]


def test_a_code_works_one_step_either_side_and_only_once():
    secret, at = totp.new_secret(), 1_800_000_000
    now = totp.step_of(at)
    for step in (now - 1, now, now + 1):
        assert totp.matching_step(secret, totp.code_at(secret, step), at=at) == step
    for step in (now - 2, now + 2):
        assert totp.matching_step(secret, totp.code_at(secret, step), at=at) is None
    code = totp.code_at(secret, now)
    assert totp.matching_step(secret, code, after_step=now, at=at) is None  # already used
    assert totp.matching_step(secret, code, after_step=now - 1, at=at) == now


@pytest.mark.parametrize("bad", ["", "12345", "1234567", "abcdef", None])
def test_malformed_codes_are_refused(bad):
    assert totp.matching_step(totp.new_secret(), bad) is None


def test_set_up_details_are_what_authenticator_apps_read():
    secret = totp.new_secret()
    assert len(secret) == 32  # 160 bits
    uri = totp.setup_uri(secret, "ama")
    assert uri.startswith("otpauth://totp/Alfa%20Calix%20Control%20Centre%3Aama?")
    assert f"secret={secret}" in uri and "period=30" in uri and "digits=6" in uri
    assert totp.grouped(secret).replace(" ", "") == secret


def test_sealed_values_open_only_for_the_same_purpose_and_unchanged():
    key_id, sealed = crypto.seal("s3cret", "installation:1:db")
    assert key_id == "k1" and "s3cret" not in sealed
    assert crypto.open_sealed(key_id, sealed, "installation:1:db") == "s3cret"
    with pytest.raises(crypto.VaultError):
        crypto.open_sealed(key_id, sealed, "installation:2:db")  # copied to another record
    tampered = sealed[:-4] + ("AAAA" if sealed[-4:] != "AAAA" else "BBBB")
    with pytest.raises(crypto.VaultError):
        crypto.open_sealed(key_id, tampered, "installation:1:db")
    assert crypto.seal("s3cret", "p")[1] != crypto.seal("s3cret", "p")[1]  # fresh nonce


def test_a_new_key_seals_new_values_and_old_ones_still_open(vault_key):
    old = crypto.seal("before", "p")
    with open(vault_key, "a", encoding="ascii") as f:
        f.write(crypto.new_key_line("k2") + "\n")
    new = crypto.seal("after", "p")
    assert new[0] == "k2" and crypto.open_sealed(*old, "p") == "before"
    vault_key.write_text(crypto.new_key_line("k2") + "\n", encoding="ascii")
    with pytest.raises(crypto.VaultError, match="no longer in the key file"):
        crypto.open_sealed(*old, "p")


@pytest.mark.parametrize(
    "text, problem",
    [
        ("", "no keys"),
        ("k1:short\n", "Line 1"),
        ("Bad Id:" + "A" * 44 + "\n", "Line 1"),
        (crypto.new_key_line("k1") + "\n" + crypto.new_key_line("k1"), "appears twice"),
    ],
)
def test_a_wrong_key_file_is_refused(text, problem):
    with pytest.raises(crypto.VaultError, match=problem):
        crypto.parse_keys(text)


def test_a_missing_key_file_is_a_clear_error(settings, tmp_path):
    settings.VAULT_KEY_FILE = str(tmp_path / "absent.key")
    with pytest.raises(crypto.VaultError, match="can't be read"):
        crypto.seal("x", "p")
    settings.VAULT_KEY_FILE = ""
    with pytest.raises(crypto.VaultError, match="not set"):
        crypto.seal("x", "p")
