"""Exports: build the translated book, list the built files, download one."""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Body, Query
from fastapi.responses import FileResponse

from openbooktranslation.pipeline.stages.rebuild import export
from openbooktranslation.server.errors import ERROR_RESPONSES, ApiError
from openbooktranslation.server.schemas import ExportFileOut, ExportIn, ExportOut
from openbooktranslation.server.state import ProjectDep

router = APIRouter(tags=["exports"], responses=ERROR_RESPONSES)

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}")
_MEDIA_TYPES = {
    ".epub": "application/epub+zip",
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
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
        if path.is_file() and _NAME.fullmatch(path.name) and path.suffix in _MEDIA_TYPES
    ]
    outs = [_file_out(slug, path) for path in files]
    return sorted(outs, key=lambda out: out.modified_at, reverse=True)


@router.post("/projects/{slug}/exports", status_code=201)
async def build_export(
    project: ProjectDep, body: Annotated[ExportIn | None, Body()] = None
) -> ExportOut:
    """Write the translated book into the project's output folder.

    Untranslated blocks keep the source text; the counts say how many.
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
    )


@router.get("/projects/{slug}/exports")
async def list_exports(project: ProjectDep) -> list[ExportFileOut]:
    """The exported files, newest first."""
    return await asyncio.to_thread(_list_exports, project.slug, project.paths.output_dir)


def _export_path(folder: Path, name: str) -> Path | None:
    if not _NAME.fullmatch(name) or Path(name).suffix not in _MEDIA_TYPES:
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
