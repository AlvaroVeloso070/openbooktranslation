"""Local security: keep other websites (and other machines) away from the local server.

:class:`LocalSecurityMiddleware` is a pure ASGI middleware (it does not buffer responses, so
SSE streams pass through untouched). For every HTTP request it:

1. **Host check** (DNS-rebinding defence): rejects a ``Host`` header other than
   ``127.0.0.1:<port>``, ``localhost:<port>`` or ``[::1]:<port>``, where ``<port>`` is the
   port the server actually listens on. A server bound to another address (remote access)
   also accepts that address, and one bound to a wildcard address accepts any host.
2. **Origin check** (CSRF defence): rejects state-changing methods (``POST``, ``PUT``,
   ``PATCH``, ``DELETE``) whose ``Origin`` (or, without one, ``Referer``) is not the app's own
   origin. Requests with neither header (``curl``, scripts) are allowed: browsers always send
   ``Origin`` on cross-site writes.
3. **Body size limit**: requests whose body is larger than the limit get a 413, whether they
   declare a ``Content-Length`` or stream the body.
4. **Security headers** on every response: CSP, ``X-Content-Type-Options: nosniff``,
   ``X-Frame-Options``, ``Referrer-Policy``, ``Cross-Origin-Resource-Policy``. A PDF
   (``application/pdf``, the PDF exports opened in a new tab) gets :data:`PDF_CSP` instead of
   the app's CSP: browsers show PDFs with built-in viewers (Firefox's pdf.js, Chrome's plugin
   frame) that a document's ``default-src``/``object-src`` restrictions can break, and a PDF
   has no HTML to protect. It still may not be framed by other sites.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

from fastapi import Depends, Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from openbooktranslation.server.errors import ApiError

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
WILDCARD_HOSTS = frozenset({"0.0.0.0", "::", ""})  # noqa: S104 - names, not a bind
STATE_CHANGING = frozenset({"POST", "PUT", "PATCH", "DELETE"})

_INLINE_SCRIPT = re.compile(
    r"<script(?![^>]*\bsrc\s*=)[^>]*>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL
)


def is_loopback(host: str) -> bool:
    return host.strip("[]").lower() in LOOPBACK_HOSTS


def inline_script_hashes(index_html: Path | None) -> list[str]:
    """CSP ``'sha256-...'`` sources for the inline scripts of the built UI's ``index.html``
    (the React app has one, which applies the saved theme before the first paint), so
    ``script-src`` needs no ``'unsafe-inline'``."""
    if index_html is None or not index_html.is_file():
        return []
    html = index_html.read_text(encoding="utf-8")
    hashes: list[str] = []
    for match in _INLINE_SCRIPT.finditer(html):
        digest = hashlib.sha256(match.group(1).encode("utf-8")).digest()
        hashes.append(f"'sha256-{base64.b64encode(digest).decode('ascii')}'")
    return hashes


def content_security_policy(script_hashes: Iterable[str] = ()) -> str:
    """The CSP sent with every response.

    Book content is rendered by foliate-js in ``blob:`` frames, which inherit this policy, so
    scripts inside a book never run. foliate-js turns a book's stylesheets, images and fonts
    into ``blob:`` URLs, so those sources allow ``blob:`` (stylesheets carry no script).
    """
    scripts = " ".join(["'self'", *script_hashes])
    directives = [
        "default-src 'self'",
        f"script-src {scripts}",
        "style-src 'self' 'unsafe-inline' blob:",
        "img-src 'self' data: blob:",
        "font-src 'self' data: blob:",
        "media-src 'self' blob:",
        "connect-src 'self'",
        "frame-src 'self' blob:",
        "worker-src 'self' blob:",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'self'",
    ]
    return "; ".join(directives)


PDF_CSP = "frame-ancestors 'self'"
"""The CSP of PDF responses: only who may frame them (see the module docstring)."""


def _is_pdf(headers: Iterable[tuple[bytes, bytes]]) -> bool:
    return any(
        name.lower() == b"content-type"
        and value.split(b";", 1)[0].strip().lower() == b"application/pdf"
        for name, value in headers
    )


class LocalSecurityMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        bind_host: str = "127.0.0.1",
        max_body_bytes: int | Callable[[], int] | None = None,
        csp: str | None = None,
    ) -> None:
        self.app = app
        host = bind_host.strip("[]").lower()
        self.any_host = host in WILDCARD_HOSTS
        self.hosts: set[str] = set(LOOPBACK_HOSTS)
        if host:
            self.hosts.add(host)
        self.max_body_bytes = max_body_bytes
        self.headers: list[tuple[bytes, bytes]] = [
            (b"content-security-policy", (csp or content_security_policy()).encode("latin-1")),
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"SAMEORIGIN"),
            (b"referrer-policy", b"same-origin"),
            (b"cross-origin-resource-policy", b"same-origin"),
        ]
        self.pdf_headers: list[tuple[bytes, bytes]] = [
            (name, PDF_CSP.encode("latin-1") if name == b"content-security-policy" else value)
            for name, value in self.headers
        ]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = _headers(scope)
        port = _server_port(scope)
        host = headers.get("host", "")
        if not self._host_allowed(host, port):
            await self._reject(send, 400, "invalid_host", "invalid Host header")
            return
        method: str = scope["method"]
        if method in STATE_CHANGING and not self._origin_allowed(headers, host):
            message = "cross-origin request refused"
            await self._reject(send, 403, "forbidden_origin", message)
            return
        state = _RequestState()
        limit = self._limit()
        if limit is not None:
            declared = headers.get("content-length", "")
            if declared.isdigit() and int(declared) > limit:
                await self._reject(send, 413, "too_large", self._too_large_message(limit))
                return
            receive = self._limited(receive, state, limit)
        try:
            await self.app(scope, receive, self._wrap_send(send, state))
        except BodyTooLarge as exc:
            if not state.started:
                await self._reject(send, 413, "too_large", str(exc))

    # ------------------------------------------------------------ checks

    def _host_allowed(self, host: str, port: int | None) -> bool:
        if self.any_host:
            return True
        name, host_port = _split_host(host)
        if name is None or name not in self.hosts:
            return False
        # Browsers leave out the default port.
        return port is None or (host_port or 80) == port

    def _origin_allowed(self, headers: dict[str, str], host: str) -> bool:
        origin = headers.get("origin")
        if origin is None:
            referer = headers.get("referer")
            if referer is None:
                return True
            parts = urlsplit(referer)
            origin = f"{parts.scheme}://{parts.netloc}"
        return same_origin(origin, host)

    def _limit(self) -> int | None:
        """The body size limit now (a callable limit follows settings changed at runtime)."""
        limit = self.max_body_bytes
        return limit() if callable(limit) else limit

    @staticmethod
    def _too_large_message(limit: int) -> str:
        return f"request body too large (limit: {limit // (1024 * 1024) or limit} " + (
            "MB)" if limit >= 1024 * 1024 else "bytes)"
        )

    # ------------------------------------------------------------ plumbing

    def _limited(self, receive: Receive, state: _RequestState, limit: int) -> Receive:
        async def wrapped() -> Message:
            message = await receive()
            if message["type"] == "http.request":
                state.received += len(message.get("body", b""))
                if state.received > limit:
                    state.too_large = True
                    state.limit = limit
                    raise BodyTooLarge(self._too_large_message(limit))
            return message

        return wrapped

    def _wrap_send(self, send: Send, state: _RequestState) -> Send:
        async def wrapped(message: Message) -> None:
            if state.too_large:
                # The app turned the aborted read into some error (FastAPI: a 400 "error
                # parsing the body"); answer 413 instead, once.
                if not state.started:
                    state.started = True
                    await self._reject(send, 413, "too_large", self._too_large_message(state.limit))
                return
            if message["type"] == "http.response.start":
                state.started = True
                headers: list[tuple[bytes, bytes]] = message.get("headers", [])
                existing = {name.lower() for name, _ in headers}
                security = self.pdf_headers if _is_pdf(headers) else self.headers
                extra = [(n, v) for n, v in security if n not in existing]
                message = {**message, "headers": [*headers, *extra]}
            await send(message)

        return wrapped

    async def _reject(self, send: Send, status: int, code: str, message: str) -> None:
        body = json.dumps({"error": {"code": code, "message": message}}).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
            *self.headers,
        ]
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})


class _RequestState:
    __slots__ = ("limit", "received", "started", "too_large")

    def __init__(self) -> None:
        self.received = 0
        self.started = False
        self.too_large = False
        self.limit = 0


class BodyTooLarge(Exception):
    """Raised while reading a request body that exceeds the limit (mapped to 413)."""


def same_origin(origin: str, host: str) -> bool:
    """Whether ``origin`` (an ``Origin`` header) is the app's own origin for ``host``."""
    parts = urlsplit(origin)
    return parts.scheme in ("http", "https") and parts.netloc.lower() == host.lower()


FORBIDDEN_ORIGIN_MESSAGE = (
    "this action must come from the app itself (an Origin header equal to the app's origin)"
)


def require_app_origin(request: Request) -> None:
    """FastAPI dependency for the routes that run installers or open terminals (ADR 0012
    decision 2): the request must carry an ``Origin`` equal to the app's own origin.

    Stricter than :class:`LocalSecurityMiddleware`, which lets requests without ``Origin``
    (scripts, ``curl``) through: these routes refuse them with 403 ``forbidden_origin``.
    """
    origin = request.headers.get("origin")
    host = request.headers.get("host", "")
    if origin is None or not host or not same_origin(origin, host):
        raise ApiError(403, "forbidden_origin", FORBIDDEN_ORIGIN_MESSAGE)


AppOriginDep = Depends(require_app_origin)
"""Use as ``dependencies=[AppOriginDep]`` on a route."""


def _headers(scope: Scope) -> dict[str, str]:
    raw: list[tuple[bytes, bytes]] = scope.get("headers", [])
    return {name.decode("latin-1").lower(): value.decode("latin-1") for name, value in raw}


def _server_port(scope: Scope) -> int | None:
    server: Any = scope.get("server")
    if not isinstance(server, list | tuple):
        return None
    parts = cast("Sequence[object]", server)
    port = parts[1] if len(parts) == 2 else None
    return port if isinstance(port, int) else None


def _split_host(host: str) -> tuple[str | None, int | None]:
    """``("127.0.0.1", 8000)`` from ``127.0.0.1:8000``; IPv6 hosts come in brackets."""
    host = host.strip().lower()
    if not host:
        return None, None
    if host.startswith("["):
        end = host.find("]")
        if end < 0:
            return None, None
        name, rest = host[1:end], host[end + 1 :]
    else:
        name, _, port_text = host.partition(":")
        rest = f":{port_text}" if port_text else ""
    if not rest:
        return name, None
    if not rest.startswith(":") or not rest[1:].isdigit():
        return None, None
    return name, int(rest[1:])
