"""Rules that apply to every test."""

import socket

import pytest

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
