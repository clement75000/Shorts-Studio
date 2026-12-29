"""Rules that apply to every test."""

import socket

import keyring
import keyring.backend
import keyring.errors
import pytest

from shorts_studio import azure_voice


class MemoryKeyring(keyring.backend.KeyringBackend):
    """A pretend Windows Credential Manager."""

    priority = 1

    def __init__(self):
        super().__init__()
        self.keys = {}

    def get_password(self, service, username):
        return self.keys.get((service, username))

    def set_password(self, service, username, password):
        self.keys[service, username] = password

    def delete_password(self, service, username):
        if self.keys.pop((service, username), None) is None:
            raise keyring.errors.PasswordDeleteError


@pytest.fixture(autouse=True)
def protect_azure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keeps tests away from the owner's real key, and from Azure.

    Azure's package does not use Python's sockets, so `block_internet` cannot stop it.
    """
    real = keyring.get_keyring()
    keyring.set_keyring(MemoryKeyring())

    def refuse(*_args):
        pytest.fail("A test tried to call Azure")

    monkeypatch.setattr(azure_voice, "ask_azure", refuse)
    yield
    keyring.set_keyring(real)


LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}


@pytest.fixture(autouse=True)
def block_internet(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any test that tries to reach the internet from Python.

    Tests must use the fake modules, never Claude, a voice service or YouTube.
    This does not cover other programs that a test starts, such as `claude`.
    """
    real_connect = socket.socket.connect
    real_getaddrinfo = socket.getaddrinfo

    def check(host: object) -> None:
        if isinstance(host, bytes):
            host = host.decode()
        if host is not None and host not in LOCAL_HOSTS:
            pytest.fail(f"A test tried to reach the internet: {host}")

    def connect(self: socket.socket, address):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            check(address[0])
        return real_connect(self, address)

    def getaddrinfo(host, *args, **kwargs):
        check(host)
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
