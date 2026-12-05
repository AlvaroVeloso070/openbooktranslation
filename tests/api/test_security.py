"""Local security: host checks (DNS rebinding), origin checks (CSRF), headers, body limits."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from openbooktranslation.server import ServerOptions, create_app
from openbooktranslation.server.security import (
    PDF_CSP,
    LocalSecurityMiddleware,
    content_security_policy,
    inline_script_hashes,
    is_loopback,
)
from openbooktranslation.settings import Settings

from .conftest import ORIGIN, Api, client_for


@pytest.mark.parametrize(
    "host", ["evil.example:8000", "127.0.0.1:9999", "localhost.evil.example:8000", "[::2]:8000"]
)
async def test_a_foreign_host_header_is_rejected(api: Api, host: str) -> None:
    response = await api.client.get("/api/health", headers={"Host": host})

    assert response.status_code == 400
    assert response.json() == {"error": {"code": "invalid_host", "message": "invalid Host header"}}
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost:8000", "[::1]:8000"])
async def test_loopback_host_headers_are_accepted(api: Api, host: str) -> None:
    response = await api.client.get("/api/health", headers={"Host": host})
    assert response.status_code == 200


@pytest.mark.parametrize("host", ["", "[::1", "127.0.0.1:port", "localhost:"])
async def test_malformed_host_headers_are_rejected(api: Api, host: str) -> None:
    response = await api.client.get("/api/health", headers={"Host": host})
    assert response.status_code == 400


async def test_a_host_without_port_means_port_80(settings: Settings) -> None:
    app = create_app(settings, options=ServerOptions(static_dir=None))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        assert (await client.get("/api/health")).status_code == 200


async def test_a_cross_origin_post_is_refused(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.post(
        f"/api/projects/{project.slug}/jobs", headers={"Origin": "https://evil.example"}
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden_origin"
    assert await project.repo.jobs() == []


@pytest.mark.parametrize(
    ("headers", "allowed"),
    [
        ({"Origin": ORIGIN}, True),
        ({"Origin": "http://localhost:8000"}, False),  # another origin than the page's
        ({"Origin": "null"}, False),
        ({"Referer": f"{ORIGIN}/projects/x"}, True),
        ({"Referer": "https://evil.example/page"}, False),
        ({}, True),  # curl and scripts send neither
    ],
)
async def test_state_changing_requests_need_the_own_origin(
    api: Api, tmp_path: Path, headers: dict[str, str], allowed: bool
) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.put(
        f"/api/projects/{project.slug}/glossary",
        json={"entries": [{"term": "Alpha", "translation": "Alfa"}]},
        headers=headers,
    )

    assert (response.status_code == 200) is allowed
    if not allowed:
        assert response.status_code == 403


async def test_a_same_origin_post_is_accepted(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.post(
        f"/api/projects/{project.slug}/jobs", headers={"Origin": ORIGIN}
    )

    assert response.status_code == 201


async def test_cross_origin_reads_are_not_blocked_by_the_origin_check(api: Api) -> None:
    # Reads are protected by the Host check and the browser's same-origin policy (no CORS).
    response = await api.client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


async def test_security_headers_are_on_every_response(api: Api) -> None:
    for path in ("/api/health", "/api/projects/nope", "/"):
        response = await api.client.get(path)
        csp = response.headers["content-security-policy"]
        assert "default-src 'self'" in csp
        assert "object-src 'none'" in csp
        assert "'unsafe-inline'" not in csp.split("script-src", 1)[1].split(";", 1)[0]
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "SAMEORIGIN"


@pytest.mark.parametrize(
    ("content_type", "pdf"),
    [
        (b"application/pdf", True),
        (b"Application/PDF; name=x", True),
        (b"application/pdfx", False),
        (b"text/html; charset=utf-8", False),
    ],
)
async def test_pdf_responses_get_a_csp_their_viewer_can_live_with(
    content_type: bytes, pdf: bool
) -> None:
    """Browsers show a PDF opened in a tab with a built-in viewer (pdf.js in Firefox, a plugin
    frame in Chrome) that the app's ``default-src``/``object-src`` can break; a PDF keeps only
    ``frame-ancestors`` (and ``X-Frame-Options``), so other sites still cannot frame it."""

    async def app(scope: Any, receive: Any, send: Any) -> None:
        headers = [(b"content-type", content_type)]
        await send({"type": "http.response.start", "status": 200, "headers": headers})
        await send({"type": "http.response.body", "body": b"%PDF-1.7"})

    secured = LocalSecurityMiddleware(app)
    transport = httpx.ASGITransport(app=secured)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        response = await client.get("/file")

    csp = response.headers["content-security-policy"]
    assert (csp == PDF_CSP) is pdf
    assert ("default-src 'self'" in csp) is not pdf
    assert "frame-ancestors 'self'" in csp
    assert response.headers["x-frame-options"] == "SAMEORIGIN"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_inline_scripts_of_the_ui_are_allowed_by_hash(tmp_path: Path) -> None:
    index = tmp_path / "index.html"
    index.write_text(
        '<html><script type="module" src="/_app/x.js"></script>'
        "<script>\n  boot();\n</script></html>",
        encoding="utf-8",
    )

    hashes = inline_script_hashes(index)

    # sha256 of "\n  boot();\n", base64
    assert hashes == ["'sha256-HWJmK22GE8bxWlhwDDLrv+tra1MCoS4w8uHujufVXjs='"]
    assert hashes[0] in content_security_policy(hashes)
    assert inline_script_hashes(tmp_path / "missing.html") == []
    assert inline_script_hashes(None) == []


def test_the_csp_lets_the_book_preview_load_blob_resources_but_no_blob_scripts() -> None:
    # foliate-js (Preview screen) loads a book's stylesheets, images and fonts as blob: URLs
    # and renders its pages in blob: frames; a book's scripts must stay blocked.
    directives = dict(
        directive.split(" ", 1) for directive in content_security_policy().split("; ")
    )

    for name in ("style-src", "img-src", "font-src", "frame-src"):
        assert "blob:" in directives[name].split(), name
    assert "blob:" not in directives["script-src"]
    assert "'unsafe-inline'" not in directives["script-src"]
    assert directives["object-src"] == "'none'"


def test_loopback_names() -> None:
    assert is_loopback("127.0.0.1")
    assert is_loopback("localhost")
    assert is_loopback("[::1]")
    assert not is_loopback("0.0.0.0")  # noqa: S104 - a name under test
    assert not is_loopback("192.168.1.10")


@pytest.fixture
async def remote_client(data_dir: Path) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings(data_dir=data_dir, host="192.168.1.10")
    app = create_app(settings, options=ServerOptions(static_dir=None))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://192.168.1.10:8000") as c:
        yield c


async def test_a_server_bound_to_another_address_accepts_that_host(
    remote_client: httpx.AsyncClient,
) -> None:
    assert (await remote_client.get("/api/health")).status_code == 200
    response = await remote_client.get("/api/health", headers={"Host": "evil.example:8000"})
    assert response.status_code == 400


async def test_a_wildcard_bind_accepts_any_host(data_dir: Path) -> None:
    settings = Settings(data_dir=data_dir, host="0.0.0.0")  # noqa: S104 - tested on purpose
    app = create_app(settings, options=ServerOptions(static_dir=None))
    async with client_for(app) as client:
        response = await client.get("/api/health", headers={"Host": "my-laptop.local:8000"})
    assert response.status_code == 200


# ---------------------------------------------------------------- body size limit


@pytest.fixture
async def small_limit(settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings, options=ServerOptions(static_dir=None, max_upload_bytes=1024))
    async with client_for(app) as client:
        yield client


async def test_a_declared_oversized_body_gets_413(small_limit: httpx.AsyncClient) -> None:
    body = b"x" * (2 * 1024 * 1024)
    response = await small_limit.put(
        "/api/projects/nope/glossary",
        content=body,
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "too_large"


async def test_a_streamed_oversized_body_gets_413(small_limit: httpx.AsyncClient) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield (
            b'--zzz\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n'
            b"Content-Type: text/plain\r\n\r\n"
        )
        for _ in range(3):
            yield b"x" * (1024 * 1024)

    # No Content-Length: the limit is enforced while the body is read.
    response = await small_limit.post(
        "/api/projects",
        content=chunks(),
        headers={"Content-Type": "multipart/form-data; boundary=zzz"},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "too_large"
