"""Let ``socket.socketpair()`` through pytest-socket's ``--disable-socket`` guard.

asyncio's event loops create a socket pair to wake themselves up. POSIX has ``AF_UNIX`` pairs,
which ``--allow-unix-socket`` permits. Windows has none, so Python emulates the pair with two
loopback TCP sockets, which the guard refuses: every async test would fail there. The wrapper
lifts the guard for the duration of that one call only; any other socket is still refused.
"""

from __future__ import annotations

import functools
import socket
from collections.abc import Callable
from typing import Any

import pytest_socket

SocketPair = Callable[..., tuple[socket.socket, socket.socket]]


def allow_socketpair(socketpair: SocketPair) -> SocketPair:
    """``socketpair``, run with the real ``socket.socket`` class and ``connect`` method."""
    true_socket: type[socket.socket] = pytest_socket._true_socket  # type: ignore[attr-defined]
    true_connect: Any = pytest_socket._true_connect  # type: ignore[attr-defined]

    @functools.wraps(socketpair)
    def unguarded(*args: Any, **kwargs: Any) -> tuple[socket.socket, socket.socket]:
        guarded_class = socket.socket
        guarded_connect = true_socket.connect
        socket.socket = true_socket  # type: ignore[misc]
        true_socket.connect = true_connect  # type: ignore[method-assign]
        try:
            return socketpair(*args, **kwargs)
        finally:
            socket.socket = guarded_class  # type: ignore[misc]
            true_socket.connect = guarded_connect  # type: ignore[method-assign]

    return unguarded
