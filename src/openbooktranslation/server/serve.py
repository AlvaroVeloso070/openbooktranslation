"""``obt serve``: run the app with uvicorn on a local socket and open the browser.

The socket is bound here (not by uvicorn) so that with port ``0`` the actual port is known
before the browser opens. Binding to anything but a loopback address needs an explicit
opt-in (``--i-understand-remote-access``): the API has no authentication.

Windows: the socket is bound with ``SO_EXCLUSIVEADDRUSE`` (there ``SO_REUSEADDR`` would let a
second server share a port that is in use), and Ctrl-Break (``CTRL_BREAK_EVENT``, the only
console signal a process started in its own process group can receive) stops the server like
Ctrl-C.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import socket
import sys
import threading
import webbrowser
from collections.abc import Callable, Generator
from dataclasses import dataclass, field

import uvicorn

from openbooktranslation.server.app import create_app
from openbooktranslation.server.security import is_loopback
from openbooktranslation.server.state import ServerOptions
from openbooktranslation.settings import Settings

logger = logging.getLogger(__name__)

GRACEFUL_SHUTDOWN_SECONDS = 3
"""Open SSE streams never end by themselves; stop waiting for them after this."""


class RemoteBindRefused(Exception):
    """A non-loopback bind address without the remote-access opt-in."""

    def __init__(self, host: str) -> None:
        super().__init__(
            f"refusing to listen on {host}: the API has no authentication, so anyone who can "
            "reach this address could control the app and read your books. Use 127.0.0.1, or "
            "add --i-understand-remote-access if you really want this."
        )
        self.host = host


def check_bind_host(host: str, allow_remote: bool) -> None:
    """Raise :class:`RemoteBindRefused` for a non-loopback host without the opt-in; warn
    with it."""
    if is_loopback(host):
        return
    if not allow_remote:
        raise RemoteBindRefused(host)
    logger.warning(
        "listening on %s: other machines on the network can reach this server, which has no "
        "authentication",
        host,
    )


SO_EXCLUSIVEADDRUSE = -5
"""``socket.SO_EXCLUSIVEADDRUSE`` (``~SO_REUSEADDR`` in winsock; only defined on Windows)."""


def address_option(platform: str = sys.platform) -> tuple[int, int]:
    """The ``(level, option)`` that makes a busy port fail to bind instead of being shared.

    POSIX: ``SO_REUSEADDR`` only lets the port be reused right after a previous server (in
    ``TIME_WAIT``), never while one listens. Windows: ``SO_REUSEADDR`` would let two servers
    bind the same port; ``SO_EXCLUSIVEADDRUSE`` forbids that.
    """
    if platform == "win32":
        return socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", SO_EXCLUSIVEADDRUSE)
    return socket.SOL_SOCKET, socket.SO_REUSEADDR


def bind_socket(host: str, port: int) -> socket.socket:
    """A listening-ready TCP socket bound to ``host:port`` (port 0: any free port)."""
    family = socket.AF_INET6 if ":" in host.strip("[]") else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        sock.setsockopt(*address_option(), 1)
        sock.bind((host.strip("[]"), port))
    except BaseException:
        sock.close()
        raise
    sock.set_inheritable(True)
    return sock


def url_for(host: str, port: int) -> str:
    name = host.strip("[]")
    if name in ("0.0.0.0", "::"):  # noqa: S104 - a wildcard bind is reached via loopback
        name = "127.0.0.1"
    if ":" in name:
        name = f"[{name}]"
    return f"http://{name}:{port}/"


@dataclass(frozen=True)
class ServeConfig:
    host: str
    port: int
    open_browser: bool = True
    allow_remote: bool = False
    options: ServerOptions = field(default_factory=ServerOptions)


class _Server(uvicorn.Server):
    """A uvicorn server that runs callbacks once it accepts connections and when it starts
    shutting down."""

    def __init__(
        self,
        config: uvicorn.Config,
        on_started: Callable[[], None],
        on_stopping: Callable[[], None] = lambda: None,
    ) -> None:
        super().__init__(config)
        self._on_started = on_started
        self._on_stopping = on_stopping

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets)
        if self.started:
            self._on_started()

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        self._on_stopping()  # ends open SSE streams, so connections can close
        await super().shutdown(sockets)


@contextlib.contextmanager
def ctrl_break_as_ctrl_c() -> Generator[None]:
    """On Windows, make Ctrl-Break (``SIGBREAK``) raise ``KeyboardInterrupt`` like Ctrl-C.

    uvicorn shuts down gracefully on ``SIGBREAK`` too, then raises the signal again with the
    handler it found. Python's default for ``SIGBREAK`` ends the process at once with a failure
    status; with this handler ``obt serve`` says "Stopped." and exits with 0, as on Ctrl-C.
    No-op where there is no ``SIGBREAK`` (POSIX) or off the main thread.
    """
    sigbreak: int | None = getattr(signal, "SIGBREAK", None)
    if sigbreak is None or threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = signal.signal(sigbreak, signal.default_int_handler)
    try:
        yield
    finally:
        signal.signal(sigbreak, previous)


def run_uvicorn(server: uvicorn.Server, sock: socket.socket) -> None:
    """Run until interrupted (Ctrl-C); the app's lifespan shuts the job manager down."""
    server.run(sockets=[sock])  # pragma: no cover - exercised by the slow subprocess test


def serve(
    settings: Settings,
    config: ServeConfig,
    *,
    announce: Callable[[str], None] = print,
    open_url: Callable[[str], object] = webbrowser.open,
    runner: Callable[[uvicorn.Server, socket.socket], None] = run_uvicorn,
    on_ready: Callable[[int], None] | None = None,
) -> None:
    """Check the address, bind it, build the app and serve until interrupted or until
    ``POST /api/system/quit``. ``on_ready`` gets the port once connections are accepted."""
    check_bind_host(config.host, config.allow_remote)
    app = create_app(settings.model_copy(update={"host": config.host}), options=config.options)
    sock = bind_socket(config.host, config.port)
    port: int = sock.getsockname()[1]
    url = url_for(config.host, port)

    def started() -> None:
        if on_ready is not None:
            on_ready(port)
        announce(f"OpenBookTranslation is running at {url} (press Ctrl-C to stop)")
        if config.open_browser:
            threading.Thread(target=open_url, args=(url,), daemon=True).start()

    uvicorn_config = uvicorn.Config(
        app,
        log_config=None,  # keep the handlers set up by configure_logging
        access_log=settings.log_level == "DEBUG",
        server_header=False,
        proxy_headers=False,
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
    )
    try:
        state = app.state.obt
        stopping: asyncio.Event = state.stopping
        server = _Server(uvicorn_config, started, stopping.set)

        def quit_server() -> None:
            server.should_exit = True  # uvicorn's main loop notices it and shuts down

        state.quit = quit_server
        with ctrl_break_as_ctrl_c():
            runner(server, sock)
    finally:
        sock.close()
