"""The default test run must be offline: opening an internet socket fails."""

from __future__ import annotations

import socket
import sys

import pytest
from pytest_socket import SocketBlockedError

from tests.helpers.socketpair import allow_socketpair

# pytest-socket warns before raising; the warning is expected here.
pytestmark = pytest.mark.filterwarnings("ignore:A test tried to use socket:UserWarning")


def test_opening_an_inet_socket_raises() -> None:
    with pytest.raises(SocketBlockedError):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)


def test_connecting_raises() -> None:
    with pytest.raises(SocketBlockedError):
        socket.create_connection(("127.0.0.1", 9), timeout=0.1)


def test_unix_sockets_are_allowed() -> None:
    if sys.platform == "win32":
        pytest.skip("Windows has no AF_UNIX socket pairs")
    # asyncio event loops and some local IPC rely on AF_UNIX socket pairs.
    left, right = socket.socketpair(socket.AF_UNIX)
    left.close()
    right.close()


def test_the_default_socket_pair_works_on_every_platform() -> None:
    # What asyncio's event loops call (on Windows: loopback TCP, see conftest.py).
    left, right = socket.socketpair()
    with left, right:
        left.sendall(b"x")
        assert right.recv(1) == b"x"


def test_allow_socketpair_lifts_the_guard_for_that_call_only() -> None:
    # The emulation Windows uses (two loopback TCP sockets), exercised on any OS.
    fallback = getattr(socket, "_fallback_socketpair", None)
    if fallback is None:  # pragma: no cover - Python < 3.12.5
        pytest.skip("this Python has no socket._fallback_socketpair")
    with pytest.raises(SocketBlockedError):
        fallback()

    left, right = allow_socketpair(fallback)()
    with left, right:
        right.sendall(b"y")
        assert left.recv(1) == b"y"

    with pytest.raises(SocketBlockedError):  # guarded again afterwards
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)
