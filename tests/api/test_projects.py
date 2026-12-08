"""Projects: upload, list, details, delete, documents, source; blocks: pagination and filters."""

from __future__ import annotations

import asyncio
import zipfile
from pathlib import Path

import httpx
import pytest

from openbooktranslation.model import estimate_tokens
from openbooktranslation.server import ServerOptions, create_app
from openbooktranslation.server.routers.projects import check_magic
from openbooktranslation.settings import Settings
from openbooktranslation.storage.lock import ProjectLock
from openbooktranslation.storage.repository import TranslationStatus
from tests.helpers.books import build_epub

from .conftest import SAMPLE_MD, Api, client_for, wait_until_idle


async def upload(
    client: httpx.AsyncClient,
    path: Path,
    *,
    filename: str | None = None,
    content_type: str = "application/octet-stream",
    **form: str,
) -> httpx.Response:
    data = {"target_language": "pt-BR", **form}
    files = {"file": (filename or path.name, path.read_bytes(), content_type)}
    return await client.post("/api/projects", data=data, files=files)


# ---------------------------------------------------------------- upload


async def test_uploading_an_epub_creates_a_project(api: Api, tmp_path: Path) -> None:
    epub = build_epub("public-domain-short", tmp_path / "Three Fables.epub")

    response = await upload(api.client, epub, content_type="application/epub+zip")

    assert response.status_code == 201
    body = response.json()
    assert body["slug"] == "three-fables-of-aesop"
    assert body["source_format"] == "epub"
    assert body["original_filename"] == "Three Fables.epub"
    assert body["target_language"] == "pt-BR"
    assert body["output_formats"] == ["epub", "bilingual-epub", "pdf"]
    assert body["progress"]["pending"] == body["progress"]["total"] == 25
    assert len(body["documents"]) == 6
    assert body["latest_job"] is None
    assert body["usage"]["calls"] == 0
    assert body["durations"] == {
        "analyze_ms": 0,
        "translate_ms": 0,
        "review_ms": 0,
        "current_stage": None,
        "current_started_at": None,
    }
    # The project exists on disk; the uploaded temp file is gone.
    project = await api.store.open_project(body["slug"])
    assert project.paths.source.name == "source.epub"
    assert list((api.settings.data_dir / "tmp").iterdir()) == []


async def test_upload_options_are_applied(api: Api, tmp_path: Path) -> None:
    source = tmp_path / "notes.md"
    source.write_text(SAMPLE_MD, encoding="utf-8")

    response = await upload(
        api.client,
        source,
        preset="quality",
        source_language="en",
        title="My Notes",
    )

    assert response.status_code == 201
    body = response.json()
    assert (body["slug"], body["title"]) == ("my-notes", "My Notes")
    assert body["source_language"] == "en"
    assert body["output_formats"] == ["md", "pdf"]
    pipeline = (await api.client.get("/api/projects/my-notes/pipeline")).json()
    assert pipeline["engine"]["effort"] == "high"  # the quality preset
    assert pipeline["output"]["format"] == "md"


async def test_an_upload_name_cannot_escape_the_upload_folder(api: Api, tmp_path: Path) -> None:
    source = tmp_path / "book.txt"
    source.write_text("Hello there.\n\nSecond paragraph.\n", encoding="utf-8")

    response = await upload(api.client, source, filename="../../etc/evil name?.txt")

    assert response.status_code == 201
    assert response.json()["original_filename"] == "evil name_.txt"


@pytest.mark.parametrize(
    ("filename", "stored"),
    [
        ("CON.txt", "_CON.txt"),
        ("nul.backup.txt", "_nul.backup.txt"),
        ("console.txt", "console.txt"),
    ],
)
async def test_an_upload_never_gets_a_windows_device_name(
    api: Api, tmp_path: Path, filename: str, stored: str
) -> None:
    source = tmp_path / "book.txt"
    source.write_text("Hello there.\n", encoding="utf-8")

    response = await upload(api.client, source, filename=filename)

    assert response.status_code == 201
    assert response.json()["original_filename"] == stored


async def test_an_oversized_upload_gets_413(settings: Settings, tmp_path: Path) -> None:
    epub = build_epub("public-domain-short", tmp_path / "fables.epub")
    app = create_app(settings, options=ServerOptions(static_dir=None, max_upload_bytes=1024))
    async with client_for(app) as client:
        response = await upload(client, epub)

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "too_large"
    assert not (settings.data_dir / "projects").exists()


async def test_a_file_just_above_the_limit_is_refused_while_copying(
    settings: Settings, tmp_path: Path
) -> None:
    # Within the request slack (multipart framing), so only the copy notices.
    source = tmp_path / "long.txt"
    source.write_text("word " * 5000, encoding="utf-8")
    app = create_app(settings, options=ServerOptions(static_dir=None, max_upload_bytes=10_000))
    async with client_for(app) as client:
        response = await upload(client, source)

    assert response.status_code == 413


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("cover.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64),
        ("book.odt", b"PK\x03\x04 an OpenDocument file"),
        ("fake.docx", b"just some text, not a zip"),
        ("fake.epub", b"just some text, not a zip"),
        ("binary.txt", b"abc\x00def"),
        ("disguised.md", b"%PDF-1.7 pretending to be markdown"),
        ("noextension", b"Hello"),
    ],
)
async def test_a_non_book_upload_gets_415(
    api: Api, tmp_path: Path, filename: str, content: bytes
) -> None:
    path = tmp_path / "upload.bin"
    path.write_bytes(content)

    response = await upload(api.client, path, filename=filename)

    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"
    assert not (api.settings.data_dir / "projects").exists()


async def test_a_broken_epub_is_a_422(api: Api, tmp_path: Path) -> None:
    path = tmp_path / "broken.epub"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("hello.txt", "not an epub")

    response = await upload(api.client, path)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_book"


@pytest.mark.parametrize(
    ("form", "field"),
    [
        ({"target_language": "not a language"}, "target_language"),
        ({"source_language": "??"}, "source_language"),
    ],
)
async def test_bad_languages_are_field_errors(
    api: Api, tmp_path: Path, form: dict[str, str], field: str
) -> None:
    source = tmp_path / "book.txt"
    source.write_text("Hello.\n", encoding="utf-8")

    response = await upload(api.client, source, **form)

    assert response.status_code == 422
    assert [f["path"] for f in response.json()["error"]["fields"]] == [field]


async def test_an_unknown_preset_is_a_422(api: Api, tmp_path: Path) -> None:
    source = tmp_path / "book.txt"
    source.write_text("Hello.\n", encoding="utf-8")

    response = await upload(api.client, source, preset="turbo")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unknown_preset"


async def test_a_missing_file_field_is_a_422(api: Api) -> None:
    response = await api.client.post("/api/projects", data={"target_language": "pt-BR"})

    assert response.status_code == 422
    body = response.json()["error"]
    assert body["code"] == "validation_error"
    assert [f["path"] for f in body["fields"]] == ["file"]


def test_magic_checks() -> None:
    assert check_magic(b"PK\x03\x04rest", "epub")
    assert not check_magic(b"PK\x05\x06", "epub")
    assert check_magic("Olá, mundo".encode(), "txt")
    assert check_magic("Olá".encode("latin-1"), "md")  # the reader falls back to latin-1
    assert not check_magic(b"PK\x03\x04", "txt")


# ---------------------------------------------------------------- list / details / delete


async def test_the_list_includes_progress_and_the_latest_job(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    await api.client.post(f"/api/projects/{project.slug}/jobs")
    await wait_until_idle(api, project)

    response = await api.client.get("/api/projects")

    assert response.status_code == 200
    [item] = response.json()
    assert item["slug"] == project.slug
    assert item["progress"] == {
        "pending": 0,
        "in_progress": 0,
        "done": 7,
        "failed": 0,
        "edited": 0,
        "total": 7,
    }
    assert item["latest_job"]["status"] == "completed"
    assert item["latest_job"]["engine"] == "fake"


async def test_an_empty_library(api: Api) -> None:
    assert (await api.client.get("/api/projects")).json() == []


async def test_project_details(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.get(f"/api/projects/{project.slug}")

    assert response.status_code == 200
    body = response.json()
    assert body["engine"] == {"id": "fake", "model": "claude-opus-5-5"}
    assert [(d["idx"], d["blocks"], d["progress"]["pending"]) for d in body["documents"]] == [
        (0, 4, 4),
        (1, 3, 3),
    ]
    documents = (await api.client.get(f"/api/projects/{project.slug}/documents")).json()
    assert documents == body["documents"]


async def test_documents_carry_their_token_estimate(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    blocks = (await project.repo.book()).documents
    expected = [sum(estimate_tokens(b.source) for b in doc.blocks) for doc in blocks]
    first = [b.id for b in blocks[0].blocks]
    job = await project.repo.create_job({"engine": "fake"})
    await project.repo.mark_in_progress([first[0], first[1], first[3]], job.id)
    await project.repo.save_translations({first[0]: "um", first[1]: "dois"}, "fake", "m", job.id)
    await project.repo.edit_translation(first[2], "três")
    await project.repo.mark_failed([first[3]], "boom")

    body = (await api.client.get(f"/api/projects/{project.slug}")).json()

    assert [d["tokens"] for d in body["documents"]] == expected
    done = sum(estimate_tokens(b.source) for b in blocks[0].blocks[:3])  # done + edited
    assert [d["tokens_done"] for d in body["documents"]] == [done, 0]
    assert (body["tokens"], body["tokens_done"]) == (sum(expected), done)


async def test_reading_a_project_recovers_it_from_a_crash(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    job = await project.repo.create_job({"engine": "fake"})
    await project.repo.mark_in_progress(["0000-00001"], job.id)

    body = (await api.client.get(f"/api/projects/{project.slug}")).json()

    assert body["latest_job"]["status"] == "interrupted"
    assert body["progress"]["in_progress"] == 0


async def test_a_project_locked_by_another_process_is_not_recovered(
    api: Api, tmp_path: Path
) -> None:
    project = await api.import_md(tmp_path)
    job = await project.repo.create_job({"engine": "fake"})
    await project.repo.mark_in_progress(["0000-00001"], job.id)

    with ProjectLock(project.paths.lock):  # e.g. `obt translate` running this job
        body = (await api.client.get(f"/api/projects/{project.slug}")).json()
        started = await api.client.post(f"/api/projects/{project.slug}/jobs")
        deleted = await api.client.delete(f"/api/projects/{project.slug}")

    assert body["latest_job"]["status"] == "running"
    assert body["progress"]["in_progress"] == 1
    assert started.status_code == 409
    assert started.json()["error"]["code"] == "project_locked"
    assert deleted.status_code == 409


async def test_delete_then_404(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    deleted = await api.client.delete(f"/api/projects/{project.slug}")
    after = await api.client.get(f"/api/projects/{project.slug}")

    assert deleted.status_code == 204
    assert deleted.content == b""
    assert after.status_code == 404
    assert after.json()["error"] == {
        "code": "project_not_found",
        "message": f"project not found: {project.slug}",
    }
    assert (await api.client.delete(f"/api/projects/{project.slug}")).status_code == 404


async def test_a_project_with_a_running_job_cannot_be_deleted(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    release = asyncio.Event()

    async def hold(_call: int, _req: object) -> None:
        await release.wait()

    api.engine.hook = hold
    await api.client.post(f"/api/projects/{project.slug}/jobs")

    response = await api.client.delete(f"/api/projects/{project.slug}")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "project_locked"
    release.set()
    await wait_until_idle(api, project)


async def test_an_invalid_slug_is_a_400(api: Api) -> None:
    response = await api.client.get("/api/projects/Not_A_Slug")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_slug"


async def test_the_source_file_is_served(api: Api, tmp_path: Path) -> None:
    epub = build_epub("public-domain-short", tmp_path / "Three Fables.epub")
    slug = (await upload(api.client, epub)).json()["slug"]

    response = await api.client.get(f"/api/projects/{slug}/source")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/epub+zip"
    assert response.content == epub.read_bytes()
    assert "inline" in response.headers["content-disposition"]


# ---------------------------------------------------------------- blocks


async def test_blocks_are_paginated(api: Api, tmp_path: Path) -> None:
    project = await api.import_epub(tmp_path)
    documents = (await api.client.get(f"/api/projects/{project.slug}/documents")).json()
    idx = max(documents, key=lambda d: d["blocks"])["idx"]
    total = max(d["blocks"] for d in documents)

    first = (
        await api.client.get(
            f"/api/projects/{project.slug}/documents/{idx}/blocks", params={"limit": 2}
        )
    ).json()
    rest = (
        await api.client.get(
            f"/api/projects/{project.slug}/documents/{idx}/blocks",
            params={"offset": 2, "limit": 100},
        )
    ).json()

    assert (first["total"], first["offset"], first["limit"]) == (total, 0, 2)
    assert len(first["items"]) == 2
    assert len(rest["items"]) == total - 2
    seqs = [b["seq"] for b in first["items"] + rest["items"]]
    assert seqs == sorted(seqs)
    assert len(set(seqs)) == total


async def test_blocks_can_be_filtered_by_status(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    await project.repo.edit_translation("0000-00002", "Beta parágrafo.")
    url = f"/api/projects/{project.slug}/documents/0/blocks"

    edited = (await api.client.get(url, params={"status": "edited"})).json()
    pending = (await api.client.get(url, params={"status": "pending"})).json()

    assert [b["id"] for b in edited["items"]] == ["0000-00002"]
    assert edited["total"] == 1
    assert pending["total"] == 3
    assert all(b["status"] == "pending" for b in pending["items"])


async def test_the_block_shape_includes_spans(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    page = (await api.client.get(f"/api/projects/{project.slug}/documents/0/blocks")).json()
    block = next(b for b in page["items"] if b["id"] == "0000-00001")

    assert block["source"] == "Alpha ⟦1⟧bold⟦/1⟧ word."
    assert block["spans"] == [
        {"n": 1, "tag": "em", "attrs": {"markup": "*"}, "void": False, "nsmap": {}, "raw": None}
    ]
    assert block["status"] == TranslationStatus.PENDING
    assert block["translation"] is None
    assert block["error"] is None
    assert {"kind", "locator", "attempts", "engine", "model", "updated_at"} <= set(block)
    single = (await api.client.get(f"/api/projects/{project.slug}/blocks/0000-00001")).json()
    assert single == block


@pytest.mark.parametrize(
    ("params", "path"),
    [({"limit": 0}, "limit"), ({"limit": 501}, "limit"), ({"offset": -1}, "offset")],
)
async def test_bad_pagination_is_a_422(
    api: Api, tmp_path: Path, params: dict[str, int], path: str
) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.get(
        f"/api/projects/{project.slug}/documents/0/blocks", params=params
    )

    assert response.status_code == 422
    assert [f["path"] for f in response.json()["error"]["fields"]] == [path]


async def test_unknown_documents_and_blocks_are_404(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    document = await api.client.get(f"/api/projects/{project.slug}/documents/9/blocks")
    block = await api.client.get(f"/api/projects/{project.slug}/blocks/9999-00000")

    assert document.json()["error"]["code"] == "document_not_found"
    assert block.json()["error"]["code"] == "block_not_found"
    assert (document.status_code, block.status_code) == (404, 404)
