"""Blocks: paginated listing, manual edits and single-block retranslation."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Body, Query

from openbooktranslation.placeholders import validate
from openbooktranslation.qa import CheckName
from openbooktranslation.server.errors import ERROR_RESPONSES, ApiError, ErrorResponse
from openbooktranslation.server.routers.quality import block_out, blocks_out, recheck
from openbooktranslation.server.schemas import (
    BlockEditIn,
    BlockOut,
    BlockPage,
    JobOut,
    RetranslateIn,
    RetranslateOut,
)
from openbooktranslation.server.state import ProjectDep, StateDep
from openbooktranslation.storage.repository import TranslationStatus

router = APIRouter(tags=["blocks"], responses=ERROR_RESPONSES)

MAX_PAGE = 500


@router.get("/projects/{slug}/documents/{idx}/blocks")
async def list_blocks(
    project: ProjectDep,
    idx: int,
    status: TranslationStatus | None = None,
    check: CheckName | Literal["any"] | None = None,
    revised: bool | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 100,
    include_dismissed: bool = False,
) -> BlockPage:
    """The blocks of one document in reading order, optionally filtered by status, by QA
    finding (``check``: one check, or ``any``; findings the user dismissed do not count
    unless ``include_dismissed``) and by whether the LLM review revised them."""
    progress = await project.repo.progress()
    counts = next((doc.counts for doc in progress.documents if doc.idx == idx), None)
    if counts is None:
        raise ApiError(404, "document_not_found", f"no document {idx} in {project.slug}")
    repo = project.repo
    if check is None and revised is None:
        total = counts.total if status is None else counts.count(status)
    else:
        total = await repo.count_blocks(
            idx, status, check=check, revised=revised, include_dismissed=include_dismissed
        )
    blocks = await repo.blocks(
        idx,
        status,
        offset,
        limit,
        check=check,
        revised=revised,
        include_dismissed=include_dismissed,
    )
    items = await blocks_out(project, blocks)
    return BlockPage(items=items, total=total, offset=offset, limit=limit)


@router.get("/projects/{slug}/blocks/{block_id}")
async def get_block(project: ProjectDep, block_id: str) -> BlockOut:
    """One block with its translation state, QA findings and latest revision."""
    return await block_out(project, block_id)


@router.patch("/projects/{slug}/blocks/{block_id}")
async def edit_block(project: ProjectDep, block_id: str, body: BlockEditIn) -> BlockOut:
    """Save a manual translation (status ``edited``; the pipeline never overwrites it).

    The text must keep the source's placeholders (422 ``invalid_placeholders`` lists the
    problems otherwise).
    """
    block = await project.repo.get_block(block_id)
    problems = validate(body.text, block.spans)
    if problems:
        message = "; ".join(problem.message for problem in problems)
        raise ApiError(422, "invalid_placeholders", message, problems=problems)
    await project.repo.edit_translation(block_id, body.text)
    await recheck(project, [block_id])
    return await block_out(project, block_id)


@router.post(
    "/projects/{slug}/blocks/{block_id}/retranslate",
    responses={
        429: {"model": ErrorResponse, "description": "The engine is rate limited"},
        502: {"model": ErrorResponse, "description": "The engine failed to translate it"},
        503: {"model": ErrorResponse, "description": "The engine needs a sign-in"},
        504: {"model": ErrorResponse, "description": "Timed out"},
    },
)
async def retranslate_block(
    project: ProjectDep,
    block_id: str,
    state: StateDep,
    body: Annotated[RetranslateIn | None, Body()] = None,
) -> RetranslateOut:
    """Translate one block again, now, and return the result (one-chunk job, with a timeout).

    409 while a job runs, and for an ``edited`` block unless ``force`` is true. ``note``
    tells the engine what was wrong (it is not stored); ``model`` picks another model of the
    project's engine for this retranslation only.
    """
    request = body or RetranslateIn()
    note = request.note.strip() if request.note else ""
    outcome = await state.manager.retranslate(
        project,
        [block_id],
        force=request.force,
        timeout=state.options.retranslate_timeout,
        notes={block_id: note} if note else None,
        model=request.model,
    )
    if outcome.failed:
        message = outcome.error or "the engine could not translate the block"
        raise ApiError(502, "translation_failed", message)
    await recheck(project, [block_id])
    return RetranslateOut(block=await block_out(project, block_id), job=JobOut.of(outcome.job))
