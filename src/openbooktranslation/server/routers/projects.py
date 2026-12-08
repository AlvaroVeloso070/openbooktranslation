"""Projects: list, import (upload), details, delete, documents and the source file."""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path
from typing import Annotated, BinaryIO

from fastapi import APIRouter, Form, UploadFile
from fastapi.responses import FileResponse, Response

from openbooktranslation.formats import pdf as pdf_format
from openbooktranslation.pipeline.config import AUTO_LANGUAGE, is_language_tag, valid_output_formats
from openbooktranslation.pipeline.jobs import JobManager
from openbooktranslation.server.errors import ERROR_RESPONSES, ApiError, ErrorResponse, FieldError
from openbooktranslation.server.routers.exports import cover_url
from openbooktranslation.server.routers.metadata import metadata_out
from openbooktranslation.server.schemas import (
    AnalysisRunOut,
    DocumentOut,
    EngineRef,
    JobOut,
    ProjectOut,
    ProjectSummaryOut,
)
from openbooktranslation.server.state import ProjectDep, StateDep
from openbooktranslation.storage.bookinfo import (
    CoverImage,
    book_info,
    count_chapters,
    project_cover,
)
from openbooktranslation.storage.errors import ProjectLockedError
from openbooktranslation.storage.filenames import safe_upload_name
from openbooktranslation.storage.project import DEFAULT_PRESET, Project
from openbooktranslation.storage.repository import DocumentInfo, ProjectInfo, StatusCounts

router = APIRouter(tags=["projects"], responses=ERROR_RESPONSES)

BOOK_SUFFIXES = {
    ".epub": "epub",
    ".txt": "txt",
    ".md": "md",
    ".markdown": "md",
    ".docx": "docx",
    ".pdf": "pdf",
}
MEDIA_TYPES = {
    "epub": "application/epub+zip",
    "md": "text/markdown; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
_ZIP_MAGIC = b"PK\x03\x04"
_PDF_MAGIC = b"%PDF-"
# Formats that are clearly not plain text, even when they hold no NUL byte early on.
_BINARY_MAGIC = (b"%PDF", _ZIP_MAGIC, b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"\xd0\xcf\x11\xe0")
_HEAD_BYTES = 8192
_COPY_CHUNK = 1024 * 1024
PDF_EXTRA_MESSAGE = (
    "OBT_PDF_READER=docling needs openbooktranslation[pdf] "
    "(e.g. uv tool install 'openbooktranslation[pdf]'); unset it to use the built-in reader"
)


async def project_summary(project: Project, info: ProjectInfo) -> ProjectSummaryOut:
    progress = await project.repo.progress()
    documents = await project.repo.documents()
    return await _summary(project, info, progress.overall, documents)


def _library(project: Project, documents: list[DocumentInfo]) -> tuple[CoverImage | None, int]:
    book = book_info(project.paths)
    return project_cover(project.paths, book), count_chapters(documents, book.linear)


async def _summary(
    project: Project, info: ProjectInfo, progress: StatusCounts, documents: list[DocumentInfo]
) -> ProjectSummaryOut:
    cover, chapters = await asyncio.to_thread(_library, project, documents)
    translated = await project.repo.book_metadata(info.target_language)
    return ProjectSummaryOut(
        slug=info.slug,
        title=info.title,
        authors=info.authors,
        source_format=info.source_format,
        original_filename=info.original_filename,
        source_language=info.source_language,
        target_language=info.target_language,
        created_at=info.created_at,
        updated_at=info.updated_at,
        progress=progress,
        latest_job=await _latest_job(project),
        cover_url=cover_url(info.slug, cover),
        cover=None if cover is None else cover.source,
        chapters=chapters,
        translated_title=None if translated is None else translated.title,
        translated_authors=None if translated is None else translated.authors,
    )


async def _latest_job(project: Project) -> JobOut | None:
    job = await project.repo.latest_job()
    return None if job is None else JobOut.of(job)


async def project_details(project: Project, manager: JobManager) -> ProjectOut:
    repo = project.repo
    analysis = manager.analysis(project)
    info = await repo.project_info()
    progress = await repo.progress()
    counts = {doc.idx: doc.counts for doc in progress.documents}
    config = project.load_pipeline()
    documents = await repo.documents()
    summary = await _summary(project, info, progress.overall, documents)
    return ProjectOut(
        **summary.model_dump(),
        book_language=info.book_language,
        engine=EngineRef(id=config.engine.id, model=config.engine.model),
        output_formats=list(valid_output_formats(info.source_format)),
        documents=[
            DocumentOut(
                idx=doc.idx,
                href=doc.href,
                title=doc.title,
                blocks=doc.blocks,
                progress=counts.get(doc.idx, StatusCounts()),
                tokens=doc.tokens,
                tokens_done=doc.tokens_done,
            )
            for doc in documents
        ],
        tokens=sum(doc.tokens for doc in documents),
        tokens_done=sum(doc.tokens_done for doc in documents),
        usage=await repo.usage_summary(),
        analyzed_at=info.analyzed_at,
        analysis=None if analysis is None else AnalysisRunOut.of(analysis),
        findings=await repo.finding_summary(),
        metadata=await metadata_out(project),
        durations=await repo.stage_durations(),
    )


@router.get("/projects")
async def list_projects(state: StateDep) -> list[ProjectSummaryOut]:
    """Every project with its progress and latest job, most recently updated first."""
    result: list[ProjectSummaryOut] = []
    for summary in await state.store.list_projects():
        project = await state.store.open_project(summary.info.slug)
        await state.manager.ensure_recovered(project)
        result.append(await project_summary(project, summary.info))
    return result


@router.post(
    "/projects",
    status_code=201,
    responses={
        413: {"model": ErrorResponse, "description": "File too large"},
        415: {"model": ErrorResponse, "description": "Not a supported book file"},
    },
)
async def import_project(
    state: StateDep,
    file: UploadFile,
    target_language: Annotated[str | None, Form()] = None,
    preset: Annotated[str | None, Form()] = None,
    source_language: Annotated[str | None, Form()] = None,
    title: Annotated[str | None, Form()] = None,
) -> ProjectOut:
    """Import a book (``.epub``, ``.txt``, ``.md``, ``.docx``, ``.pdf``) as a new project.

    ``target_language`` and ``preset`` default to the settings' ``default_target_language``
    and ``default_preset`` (then ``fast``); the settings' ``default_engine``,
    ``default_model`` and ``pipeline_defaults`` are applied over the preset.

    The engine is then asked for the title and authors in the target language (a few
    seconds; ``translated_title`` and ``translated_authors``). The import never fails for
    it: when the engine cannot answer, they stay ``null`` and the first job asks again.

    PDF books are converted to EPUB during the request, by the built-in reader or by docling
    (the optional ``pdf`` extra); docling can take minutes for a long book. 415
    ``missing_extra`` when ``OBT_PDF_READER=docling`` forces docling without the extra.
    """
    settings = state.settings
    fields: list[FieldError] = []
    target_language = target_language or settings.default_target_language
    if target_language is None:
        fields.append(
            FieldError(
                path="target_language",
                message="a target language is needed (there is no default_target_language)",
                type="missing",
            )
        )
    elif not is_language_tag(target_language):
        fields.append(_language_error("target_language", target_language))
    source = None if source_language in (None, "", AUTO_LANGUAGE) else source_language
    if source is not None and not is_language_tag(source):
        fields.append(_language_error("source_language", source))
    if fields or target_language is None:
        raise ApiError(422, "validation_error", fields[0].message, fields=fields)
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in BOOK_SUFFIXES:
        raise ApiError(
            415,
            "unsupported_media_type",
            "only .epub, .txt, .md, .docx and .pdf books can be imported",
        )
    if BOOK_SUFFIXES[suffix] == "pdf" and not pdf_format.pdf_support_available():
        raise ApiError(415, "missing_extra", PDF_EXTRA_MESSAGE)

    uploads = settings.data_dir / "tmp"
    limit = state.options.max_upload_bytes or settings.max_upload_mb * 1024 * 1024
    folder = await asyncio.to_thread(_make_upload_dir, uploads)
    try:
        path = folder / safe_upload_name(file.filename or "", suffix)
        await asyncio.to_thread(_save_upload, file.file, path, BOOK_SUFFIXES[suffix], limit)
        project = await state.store.create_project(
            path,
            target_language,
            preset or settings.default_preset or DEFAULT_PRESET,
            title=title.strip() if title and title.strip() else None,
            source_language=source,
            defaults=settings.project_defaults(),
        )
    finally:
        await asyncio.to_thread(shutil.rmtree, folder, True)
    await state.manager.suggest_metadata_on_import(project)
    return await project_details(project, state.manager)


def _language_error(field: str, value: str) -> FieldError:
    return FieldError(path=field, message=f"not a language tag: {value!r}", type="value_error")


def _make_upload_dir(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="upload-", dir=root))


def check_magic(head: bytes, kind: str) -> bool:
    """Whether the first bytes of a file fit the format its extension claims."""
    if kind in ("epub", "docx"):
        return head.startswith(_ZIP_MAGIC)
    if kind == "pdf":
        return head.lstrip().startswith(_PDF_MAGIC)
    return b"\x00" not in head and not head.startswith(_BINARY_MAGIC)


def _save_upload(source: BinaryIO, path: Path, kind: str, limit: int) -> None:
    source.seek(0)
    head = source.read(_HEAD_BYTES)
    if not check_magic(head, kind):
        raise ApiError(415, "unsupported_media_type", f"the file does not look like a .{kind} book")
    size = 0
    with path.open("wb") as out:
        chunk = head
        while chunk:
            size += len(chunk)
            if size > limit:
                raise ApiError(413, "too_large", "the book file is too large")
            out.write(chunk)
            chunk = source.read(_COPY_CHUNK)


@router.get("/projects/{slug}")
async def get_project(project: ProjectDep, state: StateDep) -> ProjectOut:
    """Project details: metadata, progress per document, latest job, token usage, and the
    analysis started with ``POST .../analyze`` (``analysis``)."""
    return await project_details(project, state.manager)


@router.delete("/projects/{slug}", status_code=204)
async def delete_project(slug: str, state: StateDep) -> Response:
    """Delete a project and all its files. 409 while a job or an analysis runs on it."""
    project = await state.store.open_project(slug)
    _check_idle(state.manager, project)
    await state.store.delete_project(slug)
    return Response(status_code=204)


def _check_idle(manager: JobManager, project: Project) -> None:
    if manager.is_busy(project):
        raise ProjectLockedError(project.slug)


@router.get("/projects/{slug}/documents")
async def list_documents(project: ProjectDep, state: StateDep) -> list[DocumentOut]:
    """The book's documents (chapters) with per-document progress."""
    return (await project_details(project, state.manager)).documents


@router.get(
    "/projects/{slug}/source",
    response_class=FileResponse,
    responses={200: {"content": {media: {} for media in MEDIA_TYPES.values()}}},
)
async def get_source(project: ProjectDep) -> FileResponse:
    """The original book file (for the preview)."""
    info = await project.repo.project_info()
    path = await asyncio.to_thread(lambda: project.paths.source)
    return FileResponse(
        path,
        media_type=MEDIA_TYPES.get(info.source_format, "application/octet-stream"),
        filename=info.original_filename,
        content_disposition_type="inline",
    )
