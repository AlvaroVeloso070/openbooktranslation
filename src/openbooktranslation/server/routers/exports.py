"""Exports: build the translated book, list the built files, download one; the cover image
used by EPUB (E11) and PDF (E16) exports and shown in the library (E12)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Body, Header, Query, Response, UploadFile
from fastapi.responses import FileResponse

from openbooktranslation.formats.epub.cover import CoverError, image_size
from openbooktranslation.pipeline.stages.rebuild import export, remove_cover, set_cover
from openbooktranslation.server.errors import ERROR_RESPONSES, ApiError, ErrorResponse
from openbooktranslation.server.schemas import CoverOut, ExportFileOut, ExportIn, ExportOut
from openbooktranslation.server.state import ProjectDep
from openbooktranslation.storage.bookinfo import CoverImage, project_cover
from openbooktranslation.storage.filenames import is_safe_export_name
from openbooktranslation.storage.project import Project

router = APIRouter(tags=["exports"], responses=ERROR_RESPONSES)

_MEDIA_TYPES = {
    ".epub": "application/epub+zip",
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
}


def _file_out(slug: str, path: Path) -> ExportFileOut:
    stat = path.stat()
    return ExportFileOut(
        name=path.name,
        size=stat.st_size,
        modified_at=datetime.fromtimestamp(stat.st_mtime, UTC),
        url=f"/api/projects/{slug}/exports/{quote(path.name)}",
    )


def _list_exports(slug: str, folder: Path) -> list[ExportFileOut]:
    if not folder.is_dir():
        return []
    files = [
        path
        for path in folder.iterdir()
        if path.is_file() and is_safe_export_name(path.name) and path.suffix in _MEDIA_TYPES
    ]
    outs = [_file_out(slug, path) for path in files]
    return sorted(outs, key=lambda out: out.modified_at, reverse=True)


@router.post(
    "/projects/{slug}/exports",
    status_code=201,
    responses={
        500: {"model": ErrorResponse, "description": "The PDF could not be rendered (pdf_failed)"}
    },
)
async def build_export(
    project: ProjectDep, body: Annotated[ExportIn | None, Body()] = None
) -> ExportOut:
    """Write the translated book into the project's output folder.

    Untranslated blocks keep the source text; the counts say how many. A PDF that Typst
    cannot render gives a 500 ``pdf_failed``.
    """
    report = await export(project, None if body is None else body.format)
    file = await asyncio.to_thread(_file_out, project.slug, report.path)
    return ExportOut(
        **file.model_dump(),
        format=report.format,
        total=report.total,
        translated=report.translated,
        untranslated=report.untranslated,
        failed=report.failed,
        edited=report.edited,
        invalid=report.invalid,
        pages=report.pages,
        cover=report.cover,
        warnings=report.warnings,
    )


@router.get("/projects/{slug}/exports")
async def list_exports(project: ProjectDep) -> list[ExportFileOut]:
    """The exported files, newest first."""
    return await asyncio.to_thread(_list_exports, project.slug, project.paths.output_dir)


def _export_path(folder: Path, name: str) -> Path | None:
    if not is_safe_export_name(name) or Path(name).suffix not in _MEDIA_TYPES:
        return None
    root = folder.resolve()
    path = (root / name).resolve()
    if path.parent != root or not path.is_file():
        return None
    return path


@router.get(
    "/projects/{slug}/exports/{name}",
    response_class=FileResponse,
    responses={200: {"content": {media: {} for media in _MEDIA_TYPES.values()}}},
)
async def download_export(
    project: ProjectDep,
    name: str,
    download: Annotated[bool, Query(description="Send as an attachment.")] = False,
) -> FileResponse:
    """An exported file, inline (for the preview) or as a download."""
    path = await asyncio.to_thread(_export_path, project.paths.output_dir, name)
    if path is None:
        raise ApiError(404, "export_not_found", f"no export named {name!r}")
    return FileResponse(
        path,
        media_type=_MEDIA_TYPES[path.suffix],
        filename=path.name,
        content_disposition_type="attachment" if download else "inline",
    )


# ---------------------------------------------------------------- cover (E11)

MAX_COVER_BYTES = 20 * 1024 * 1024
_COVER_MEDIA_TYPES = ("image/jpeg", "image/png")


def cover_url(slug: str, cover: CoverImage | None) -> str | None:
    """URL of a cover; it carries a hash of the image, so browsers reload a new one."""
    return None if cover is None else f"/api/projects/{slug}/cover?v={cover.version}"


def _cover_out(project: Project) -> CoverOut:
    cover = project_cover(project.paths)
    size = image_size(cover.path.read_bytes()) if cover is not None else None
    url = cover_url(project.slug, cover)
    if cover is None or url is None or size is None:  # pragma: no cover - just written
        raise ApiError(404, "cover_not_found", "the project has no cover")
    return CoverOut(url=url, media_type=cover.media_type, width=size[0], height=size[1])


def _store_cover(project: Project, file: UploadFile) -> CoverOut:
    data = file.file.read(MAX_COVER_BYTES + 1)
    if len(data) > MAX_COVER_BYTES:
        raise ApiError(413, "too_large", "the cover image is too large (limit: 20 MB)")
    try:
        set_cover(project, data)
    except CoverError as exc:
        raise ApiError(415, "unsupported_media_type", f"not a usable cover image: {exc}") from exc
    return _cover_out(project)


@router.put(
    "/projects/{slug}/cover",
    responses={
        413: {"model": ErrorResponse, "description": "Image too large"},
        415: {"model": ErrorResponse, "description": "Not a usable image"},
    },
)
async def put_cover(project: ProjectDep, file: UploadFile) -> CoverOut:
    """Set the cover of the EPUB and PDF exports (JPEG, PNG, WebP or GIF, at most 20 MB).

    The image is normalized for e-readers (baseline RGB JPEG without EXIF, at most
    1600x2560) unless it is already a clean JPEG or PNG. It replaces the book's own cover in
    the next exports.
    """
    return await asyncio.to_thread(_store_cover, project, file)


def _etag_matches(header: str | None, etag: str) -> bool:
    if header is None:
        return False
    candidates = {part.strip().removeprefix("W/") for part in header.split(",")}
    return "*" in candidates or etag in candidates


@router.get(
    "/projects/{slug}/cover",
    response_class=FileResponse,
    responses={
        200: {"content": {media: {} for media in _COVER_MEDIA_TYPES}},
        304: {"description": "The cover matches ``If-None-Match``"},
    },
)
async def get_cover(
    project: ProjectDep,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    """The project's cover: the one chosen for the EPUB exports, else the book's own (found
    in the EPUB, or in the EPUB made from a PDF). 404 ``cover_not_found`` when there is
    none. Served with an ``ETag`` and ``Cache-Control: no-cache`` (revalidate each time)."""
    cover = await asyncio.to_thread(project_cover, project.paths)
    if cover is None:
        raise ApiError(404, "cover_not_found", "the project has no cover")
    etag = f'"{cover.version}"'
    headers = {"ETag": etag, "Cache-Control": "no-cache"}
    if _etag_matches(if_none_match, etag):
        return Response(status_code=304, headers=headers)
    return FileResponse(cover.path, media_type=cover.media_type, headers=headers)


@router.delete("/projects/{slug}/cover", status_code=204)
async def delete_cover(project: ProjectDep) -> Response:
    """Forget the chosen cover; exports use the book's own cover again."""
    await asyncio.to_thread(remove_cover, project)
    return Response(status_code=204)
