"""Checks that the internet block in conftest.py really works."""

import socket

import pytest


def test_looking_up_a_website_is_blocked() -> None:
    with pytest.raises(pytest.fail.Exception, match="example.com"):
        socket.create_connection(("example.com", 443), timeout=1)


def test_connecting_to_an_outside_address_is_blocked() -> None:
    # 192.0.2.1 is reserved for documentation and belongs to nobody.
    with socket.socket() as client, pytest.raises(pytest.fail.Exception, match="192.0.2.1"):
        client.connect(("192.0.2.1", 443))


def test_this_computer_can_still_be_reached() -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        with socket.create_connection(server.getsockname(), timeout=5):
            pass
