"""The default test run must be offline: opening an internet socket fails."""

from __future__ import annotations

import socket

import pytest
from pytest_socket import SocketBlockedError

# pytest-socket warns before raising; the warning is expected here.
pytestmark = pytest.mark.filterwarnings("ignore:A test tried to use socket:UserWarning")


def test_opening_an_inet_socket_raises() -> None:
    with pytest.raises(SocketBlockedError):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)


def test_connecting_raises() -> None:
    with pytest.raises(SocketBlockedError):
        socket.create_connection(("127.0.0.1", 9), timeout=0.1)


def test_unix_sockets_are_allowed() -> None:
    # asyncio event loops and some local IPC rely on AF_UNIX socket pairs.
    left, right = socket.socketpair(socket.AF_UNIX)
    left.close()
    right.close()
