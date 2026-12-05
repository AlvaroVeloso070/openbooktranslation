"""The book's title and authors in the target language (E16): show, edit, suggest, reset.

They name the exported files and go inside the EPUB and DOCX exports. Everything here is for
the project's current target language.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Response

from openbooktranslation.engines.errors import AuthRequired, EngineError, RateLimited
from openbooktranslation.pipeline.stages.metadata import export_metadata, normalize_metadata
from openbooktranslation.pipeline.stages.rebuild import export_file_stem
from openbooktranslation.server.errors import ERROR_RESPONSES, ApiError, ErrorResponse
from openbooktranslation.server.schemas import BookMetadataIn, BookMetadataOut, MetadataSuggestIn
from openbooktranslation.server.state import ProjectDep, StateDep
from openbooktranslation.storage.project import Project

router = APIRouter(tags=["metadata"], responses=ERROR_RESPONSES)


async def metadata_out(project: Project) -> BookMetadataOut:
    """The title and authors the exports use now, for the current target language."""
    language = project.load_pipeline().target_language
    metadata = await export_metadata(project, language)
    return BookMetadataOut(
        language=language,
        title=metadata.title,
        authors=list(metadata.authors),
        origin=metadata.origin,
        updated_at=metadata.updated_at,
        file_stem=export_file_stem(project, metadata),
    )


@router.get("/projects/{slug}/metadata")
async def get_metadata(project: ProjectDep) -> BookMetadataOut:
    """The title and authors in the target language: suggested by the engine, edited, or the
    original ones (``origin: null``), with the name the exports get."""
    return await metadata_out(project)


@router.put("/projects/{slug}/metadata")
async def put_metadata(project: ProjectDep, body: BookMetadataIn) -> BookMetadataOut:
    """Set the title and authors in the target language. An edit is never replaced by the
    engine's suggestion (unless a suggestion is asked for with ``replace_edit``)."""
    title, authors = normalize_metadata(body.title, body.authors)
    language = project.load_pipeline().target_language
    await project.repo.save_book_metadata(language, title, authors, origin="user", mode="replace")
    return await metadata_out(project)


@router.delete("/projects/{slug}/metadata", status_code=204)
async def delete_metadata(project: ProjectDep) -> Response:
    """Go back to the original title and authors (the next job suggests them again)."""
    await project.repo.delete_book_metadata(project.load_pipeline().target_language)
    return Response(status_code=204)


@router.post(
    "/projects/{slug}/metadata/suggest",
    responses={
        429: {"model": ErrorResponse, "description": "The engine is rate limited"},
        502: {"model": ErrorResponse, "description": "The engine gave no suggestion"},
        503: {"model": ErrorResponse, "description": "The engine needs a sign-in"},
    },
)
async def suggest_metadata(
    project: ProjectDep,
    state: StateDep,
    body: Annotated[MetadataSuggestIn | None, Body()] = None,
) -> BookMetadataOut:
    """Ask the engine for the title and authors in the target language now (one request).

    409 ``metadata_edited`` when they were edited and ``replace_edit`` is not set; 409 while
    a job runs; 502 ``suggestion_failed`` when the engine fails or suggests nothing."""
    replace_edit = body is not None and body.replace_edit
    try:
        outcome = await state.manager.suggest_metadata(project, replace_edit=replace_edit)
    except (RateLimited, AuthRequired):
        raise
    except EngineError as exc:
        raise ApiError(502, "suggestion_failed", str(exc)) from exc
    if outcome.record is None:
        raise ApiError(502, "suggestion_failed", "the engine did not suggest a title")
    return await metadata_out(project)
