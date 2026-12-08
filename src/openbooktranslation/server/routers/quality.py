"""Quality stages (E07): the analyze stage, the QA checks and their findings."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Query

from openbooktranslation.embeddings.factory import create_embedder
from openbooktranslation.engines.errors import AuthRequired, EngineError, RateLimited
from openbooktranslation.pipeline.stages.review import qa_context, run_qa
from openbooktranslation.qa import CheckName, Severity
from openbooktranslation.server.errors import ERROR_RESPONSES, ApiError, ErrorResponse
from openbooktranslation.server.schemas import (
    AnalyzeOut,
    BlockOut,
    FindingOut,
    FindingPage,
    QAOut,
)
from openbooktranslation.server.state import ProjectDep, StateDep
from openbooktranslation.storage.project import Project
from openbooktranslation.storage.repository import BlockRecord

router = APIRouter(tags=["quality"], responses=ERROR_RESPONSES)

MAX_PAGE = 500


async def blocks_out(project: Project, blocks: Sequence[BlockRecord]) -> list[BlockOut]:
    """``BlockOut`` items with each block's findings and latest revision."""
    ids = [block.id for block in blocks]
    findings = await project.repo.findings_for(ids)
    revisions = await project.repo.revisions_for(ids)
    return [
        BlockOut.of(
            block,
            findings.get(block.id, []),
            next(iter(revisions.get(block.id, [])), None),
        )
        for block in blocks
    ]


async def block_out(project: Project, block_id: str) -> BlockOut:
    return (await blocks_out(project, [await project.repo.get_block(block_id)]))[0]


async def recheck(project: Project, block_ids: Sequence[str]) -> None:
    """Run the QA checks again on blocks whose translation just changed (manual edit,
    retranslation), when the project has the review stage on. Their stale findings are
    already gone either way."""
    config = project.load_pipeline()
    if not config.stages.review.enabled:
        return
    info = await project.repo.project_info()
    # A request must not wait for a model download: without the model, the meaning check is
    # skipped here (the next QA run of a job does it).
    embedder = create_embedder(config, download=False)
    context = qa_context(config, info, project.load_glossary(), embedder=embedder)
    await run_qa(project.repo, context, block_ids=block_ids)


@router.post(
    "/projects/{slug}/analyze",
    responses={
        429: {"model": ErrorResponse, "description": "The engine is rate limited"},
        502: {"model": ErrorResponse, "description": "The engine's analysis failed"},
        503: {"model": ErrorResponse, "description": "The engine needs a sign-in"},
    },
)
async def analyze_project(project: ProjectDep, state: StateDep) -> AnalyzeOut:
    """Run the analyze stage now: one engine request over the headings and the opening of
    each chapter. New terms are added to the glossary (``source: analyze``) and the style
    notes are saved in ``pipeline.yaml``. 409 while a job runs."""
    try:
        outcome = await state.manager.analyze(project)
    except (RateLimited, AuthRequired):
        raise
    except EngineError as exc:
        raise ApiError(502, "analysis_failed", str(exc)) from exc
    return AnalyzeOut(
        added=list(outcome.added),
        proposed=outcome.proposed,
        style_notes=outcome.style_notes,
        sampled_blocks=outcome.sampled_blocks,
        sampled_tokens=outcome.sampled_tokens,
        batches=outcome.batches,
    )


@router.post("/projects/{slug}/qa")
async def run_project_qa(project: ProjectDep, state: StateDep) -> QAOut:
    """Run the QA checks over every translated block now, without engine calls: the
    deterministic checks, plus the ``meaning`` check when the book has an embedding provider
    (E17; an in-process model that is missing is downloaded first). 409 while a job runs."""
    summary = await state.manager.run_qa(project)
    return QAOut(
        checked=summary.checked,
        findings=summary.findings,
        flagged=summary.flagged,
        summary=await project.repo.finding_summary(),
    )


@router.get("/projects/{slug}/findings")
async def list_findings(
    project: ProjectDep,
    document: int | None = None,
    check: CheckName | None = None,
    severity: Severity | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 100,
    include_dismissed: bool = False,
) -> FindingPage:
    """QA findings in reading order, optionally for one document, check or severity.
    Findings the user dismissed are left out (items and summary) unless
    ``include_dismissed``."""
    items, total = await project.repo.findings(
        document_idx=document,
        check=check,
        severity=severity,
        offset=offset,
        limit=limit,
        include_dismissed=include_dismissed,
    )
    return FindingPage(
        items=[FindingOut.of(item) for item in items],
        total=total,
        offset=offset,
        limit=limit,
        summary=await project.repo.finding_summary(document, include_dismissed=include_dismissed),
    )


DISMISSAL_PATH = "/projects/{slug}/blocks/{block_id}/dismissals/{check}"


@router.put(DISMISSAL_PATH)
async def dismiss_finding(project: ProjectDep, block_id: str, check: CheckName) -> BlockOut:
    """Mark the block's ``check`` finding as fine. It stays dismissed while the translation
    is unchanged (re-running QA keeps it); editing or retranslating the block makes it lapse.
    Dismissed findings keep ``dismissed: true`` on the block and are left out of finding
    counts and filters. 404 ``finding_not_found`` when the block has no such finding."""
    if not await project.repo.dismiss_finding(block_id, check):
        raise ApiError(
            404, "finding_not_found", f"block {block_id} has no {check} finding to dismiss"
        )
    return await block_out(project, block_id)


@router.delete(DISMISSAL_PATH)
async def undismiss_finding(project: ProjectDep, block_id: str, check: CheckName) -> BlockOut:
    """Undo a dismissal (nothing happens when there is none)."""
    await project.repo.undismiss_finding(block_id, check)
    return await block_out(project, block_id)
