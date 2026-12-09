import pytest
from django.test import Client

from cc.core import crypto, signing, totp
from cc.staff import services


@pytest.fixture(autouse=True)
def vault_key(tmp_path, settings):
    path = tmp_path / "vault.key"
    path.write_text(crypto.new_key_line("k1") + "\n", encoding="ascii")
    settings.VAULT_KEY_FILE = str(path)
    return path


@pytest.fixture(autouse=True)
def licence_key(tmp_path, settings):
    path = tmp_path / "licence.key"
    path.write_text(signing.new_key_line("cc-test-1") + "\n", encoding="ascii")
    settings.LICENCE_KEY_FILE = str(path)
    return path


class Clock:
    """Stands in for time.time() in the code check, so tests can move on to the next code."""

    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now

    def next_code(self):
        self.now += totp.STEP_SECONDS


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(totp, "_now", c)
    return c


class Staff:
    def __init__(self, user, secret, password, clock):
        self.user, self.secret, self.password, self.clock = user, secret, password, clock

    @property
    def username(self):
        return self.user.get_username()

    def code(self):
        """The code the phone shows now. Each call moves the clock on, as a person would wait
        for the next code, so every code is new."""
        self.clock.next_code()
        return totp.code_at(self.secret, totp.step_of())

    def client(self):
        client = Client()
        resp = client.post(
            "/sign-in/",
            {"username": self.username, "password": self.password, "code": self.code()},
        )
        assert resp.status_code == 302, resp.content
        return client


@pytest.fixture
def make_staff(db, clock):
    count = iter(range(1, 1000))

    def _make(role="operations", confirm=True):
        n = next(count)
        password = f"long enough pass phrase {n}"
        user, secret = services.create_staff(
            f"staff{n}", f"staff{n}@example.test", password, role, by="test"
        )
        staff = Staff(user, secret, password, clock)
        if confirm:
            assert services.confirm_code(user, staff.code(), by="test")
        return staff

    return _make
