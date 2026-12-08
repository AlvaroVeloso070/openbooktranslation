"""The review stage: deterministic QA checks, then an optional LLM review pass (E07).

**QA** (:func:`run_qa`): every translated block (``done`` or ``edited``) in scope goes through
:func:`openbooktranslation.qa.run_checks`, then, with an embedder, through the ``meaning``
check (E17; skipped with a log line when embedding fails); the block's stored findings are
replaced.

**LLM pass** (:class:`LLMReviewer`, ``stages.review.llm_pass``): the ``done`` blocks with
findings (or all of them, with ``llm_scope: all``) are sent in chunks with their source,
translation and findings; the engine answers ``{"translations": [{id, text, false_alarms}]}``
(the translate contract, plus the findings it judged wrong). A correction is applied only when:

- its id belongs to the chunk and its text differs from the current translation;
- it passes placeholder validation against the block's spans;
- the block is still ``done`` with the text that was sent (``edited`` blocks are never sent,
  nor changed).

Each applied correction is recorded as a revision; the revised blocks are checked again.

A false alarm (``{check, reason}``) marks the block's finding of that check as fine, recorded
with the reason, engine, model and job (:meth:`Repository.review_dismissals`). Only checks the
block was sent a finding of count. For a block the reviewer also corrected, the alarm applies
after the new text is checked, and only if the finding is still there.
Invalid output discards the chunk's corrections; other engine errors skip the chunk;
:class:`RateLimited` and :class:`AuthRequired` propagate (the job pauses). On resume, blocks
already revised by the same job are not sent again.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, field_validator

from openbooktranslation.embeddings.base import Embedder
from openbooktranslation.embeddings.cache import project_embedder
from openbooktranslation.embeddings.errors import EmbeddingError
from openbooktranslation.engines.base import Engine
from openbooktranslation.engines.errors import AuthRequired, EngineError, InvalidOutput, RateLimited
from openbooktranslation.pipeline.chunker import Chunk, make_chunks
from openbooktranslation.pipeline.config import AUTO_LANGUAGE, PipelineConfig
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.pipeline.prompts import filter_glossary, render_review_system
from openbooktranslation.pipeline.stages.translate import Emit
from openbooktranslation.placeholders import validate
from openbooktranslation.qa import Finding, QAContext, QAInput, run_checks
from openbooktranslation.qa.meaning import check_meaning
from openbooktranslation.storage.repository import (
    BlockRecord,
    FindingRecord,
    ProjectInfo,
    Repository,
    TranslationStatus,
)

logger = logging.getLogger(__name__)


MAX_REASON_CHARS = 500


class FalseAlarm(BaseModel):
    """A finding the reviewer judged wrong for the block's translation."""

    check: str
    reason: str = ""

    @field_validator("reason")
    @classmethod
    def _trim(cls, value: str) -> str:
        return value.strip()[:MAX_REASON_CHARS]


class ReviewedBlock(BaseModel):
    id: str
    text: str
    false_alarms: list[FalseAlarm] = Field(default_factory=list[FalseAlarm])


class ReviewResult(BaseModel):
    """The JSON the engine must answer with (the translate output contract)."""

    translations: list[ReviewedBlock]


@dataclass(frozen=True)
class QASummary:
    checked: int
    """Blocks checked."""
    findings: int
    """Findings stored for them, without the ones the user dismissed."""
    flagged: int
    """Blocks with at least one (not dismissed) finding."""


@dataclass
class ReviewOutcome:
    """What the review stage did."""

    qa: QASummary | None = None
    sent: int = 0
    """Blocks sent to the LLM review pass."""
    revised: list[str] = field(default_factory=list[str])
    confirmed: list[str] = field(default_factory=list[str])
    """Blocks with findings the reviewer marked as false alarms."""
    discarded: list[str] = field(default_factory=list[str])
    """Blocks whose correction was rejected (invalid output or placeholders)."""
    failed_chunks: int = 0
    """Chunks skipped after an engine error."""
    stopped: bool = False
    """A pause or cancel request ended the LLM pass early."""


def qa_context(
    config: PipelineConfig,
    info: ProjectInfo,
    glossary: Sequence[GlossaryEntry],
    *,
    embedder: Embedder | None = None,
) -> QAContext:
    """The QA settings of a project: ``auto`` source falls back to the language given at
    import, then to the book's metadata. ``embedder`` enables the ``meaning`` check."""
    source: str | None = config.source_language
    if source == AUTO_LANGUAGE:
        source = info.source_language or info.book_language
    return QAContext(
        target_language=config.target_language,
        source_language=source,
        glossary=list(glossary),
        length_ratio=config.stages.review.length_ratio,
        min_detect_chars=config.stages.review.min_detect_chars,
        meaning=config.stages.review.meaning,
        embedder=embedder,
    )


async def _meaning_findings(
    repo: Repository, context: QAContext, items: Sequence[QAInput]
) -> list[Finding]:
    """The ``meaning`` findings, or none when the check is off or embedding fails."""
    if context.embedder is None or not context.meaning.enabled or not items:
        return []
    embedder = project_embedder(context.embedder, repo)
    try:
        return await check_meaning(items, embedder, context.meaning)
    except EmbeddingError as exc:
        logger.warning("the meaning check was skipped: %s", exc)
        return []


async def run_qa(
    repo: Repository,
    context: QAContext,
    *,
    scope: Iterable[int] | None = None,
    block_ids: Iterable[str] | None = None,
) -> QASummary:
    """Check every translated block in ``scope`` (and/or ``block_ids``); store the findings."""
    blocks = await repo.translated_blocks(scope, block_ids)
    items = [QAInput(b.id, b.source, b.translation or "", b.spans) for b in blocks]
    # Language detection is CPU-bound: keep it off the event loop.
    findings = await asyncio.to_thread(run_checks, items, context)
    findings += await _meaning_findings(repo, context, items)
    ids = [b.id for b in blocks]
    await repo.replace_findings(ids, findings)
    # Dismissals survive a re-run (while the text is unchanged): leave those findings out.
    stored = await repo.findings_for(ids)
    active = [f for records in stored.values() for f in records if not f.dismissed]
    flagged = len({finding.block_id for finding in active})
    logger.info("QA: %d block(s) checked, %d finding(s)", len(blocks), len(active))
    return QASummary(checked=len(blocks), findings=len(active), flagged=flagged)


def render_review_user(
    blocks: Sequence[BlockRecord], findings: dict[str, list[FindingRecord]]
) -> str:
    payload = {
        "blocks": [
            {
                "id": block.id,
                "source": block.source,
                "translation": block.translation or "",
                "findings": [
                    {"check": f.check, "message": f.message}
                    for f in findings.get(block.id, [])
                    if not f.dismissed
                ],
            }
            for block in blocks
        ]
    }
    return json.dumps(payload, ensure_ascii=False)


class LLMReviewer:
    """The LLM review pass over one project, for one job."""

    def __init__(
        self,
        *,
        repo: Repository,
        engine: Engine,
        config: PipelineConfig,
        glossary: Sequence[GlossaryEntry],
        job_id: int | None,
        emit: Emit,
        should_stop: Callable[[], bool] = lambda: False,
    ) -> None:
        self.repo = repo
        self.engine = engine
        self.config = config
        self.glossary = list(glossary)
        self.job_id = job_id
        self._emit = emit
        self._should_stop = should_stop
        self.pending_alarms: dict[str, tuple[str, dict[str, str]]] = {}
        """False alarms of corrected blocks (``id → (new text, {check: reason})``): applied
        once their new text is checked."""

    async def candidates(self, scope: Iterable[int] | None) -> list[BlockRecord]:
        """The ``done`` blocks to send: those with findings the user did not dismiss (or
        all, per ``llm_scope``), minus the ones this job already revised."""
        blocks = [
            block
            for block in await self.repo.translated_blocks(scope)
            if block.status is TranslationStatus.DONE
        ]
        if self.config.stages.review.llm_scope == "findings":
            stored = await self.repo.findings_for([block.id for block in blocks])
            flagged = {
                block_id
                for block_id, records in stored.items()
                if any(not record.dismissed for record in records)
            }
            blocks = [block for block in blocks if block.id in flagged]
        if self.job_id is not None:
            done = await self.repo.revised_in_job(self.job_id)
            blocks = [block for block in blocks if block.id not in done]
        return blocks

    async def run(self, scope: Iterable[int] | None, outcome: ReviewOutcome) -> None:
        blocks = await self.candidates(scope)
        # The request carries the source and the translation: about twice the source tokens.
        budget = max(1, self.config.stages.translate.chunk_tokens // 2)
        chunks = make_chunks(blocks, budget)
        logger.info("LLM review: %d block(s) in %d chunk(s)", len(blocks), len(chunks))
        done = 0
        self._progress(done, len(blocks), 0, outcome)
        for chunk in chunks:
            if self._should_stop():
                outcome.stopped = True
                return
            await self._review(chunk, outcome)
            done += len(chunk.blocks)
            self._progress(done, len(blocks), len(chunk.blocks), outcome)

    def _progress(self, done: int, total: int, blocks: int, outcome: ReviewOutcome) -> None:
        """``review.progress``: sent after every chunk, whatever came of it."""
        self._emit(
            "review.progress",
            {"done": done, "total": total, "blocks": blocks, "corrected": len(outcome.revised)},
        )

    async def _review(self, chunk: Chunk[BlockRecord], outcome: ReviewOutcome) -> None:
        blocks = list(chunk.blocks)
        findings = await self.repo.findings_for(chunk.ids)
        system = render_review_system(
            source_language=self.config.source_language,
            target_language=self.config.target_language,
            style_prompt=self.config.stages.translate.style_prompt,
            style_notes=self.config.stages.analyze.style_notes,
            glossary=filter_glossary(self.glossary, [block.source for block in blocks]),
        )
        outcome.sent += len(blocks)
        try:
            result = await self.engine.complete_json(
                system,
                render_review_user(blocks, findings),
                ReviewResult,
                model=self.config.engine.model,
                effort=self.config.engine.effort,
            )
        except InvalidOutput as exc:
            logger.info(
                "LLM review of %s..%s: invalid output (%s)", chunk.ids[0], chunk.ids[-1], exc
            )
            outcome.discarded.extend(chunk.ids)
            return
        except (RateLimited, AuthRequired):
            raise
        except EngineError as exc:
            logger.warning("LLM review of %s..%s failed: %s", chunk.ids[0], chunk.ids[-1], exc)
            outcome.failed_chunks += 1
            return

        by_id = {block.id: block for block in blocks}
        changes: dict[str, tuple[str, str]] = {}
        alarms: dict[str, dict[str, str]] = {}
        seen: set[str] = set()
        for item in result.translations:
            block = by_id.get(item.id)
            if block is None or block.translation is None or item.id in seen:
                continue
            seen.add(item.id)
            sent = {f.check for f in findings.get(item.id, []) if not f.dismissed}
            reasons = {a.check: a.reason for a in item.false_alarms if a.check in sent}
            if item.text == block.translation:
                if reasons:
                    alarms[item.id] = reasons
                continue
            if validate(item.text, block.spans):
                logger.info("LLM review of %s: correction breaks placeholders", item.id)
                outcome.discarded.append(item.id)
                continue
            changes[item.id] = (block.translation, item.text)
            if reasons:
                self.pending_alarms[item.id] = (item.text, reasons)
        if alarms:
            current = {key: (by_id[key].translation or "", value) for key, value in alarms.items()}
            await self.confirm(current, outcome)
        if not changes:
            return
        model = self.config.engine.model
        revised = await self.repo.revise_translations(changes, self.engine.id, model, self.job_id)
        outcome.revised.extend(revised)
        for block_id in changes:
            if block_id not in revised:
                self.pending_alarms.pop(block_id, None)
        if revised:
            self._emit("chunk.revised", {"block_ids": revised})

    async def confirm(
        self, alarms: Mapping[str, tuple[str, Mapping[str, str]]], outcome: ReviewOutcome
    ) -> None:
        """Record false alarms: ``block id → (the text judged, {check: reason})``."""
        confirmed = await self.repo.review_dismissals(
            alarms, self.engine.id, self.config.engine.model, self.job_id
        )
        outcome.confirmed.extend(confirmed)

    async def confirm_pending(self, outcome: ReviewOutcome) -> None:
        """Apply the false alarms of corrected blocks (their new text was checked again)."""
        pending, self.pending_alarms = self.pending_alarms, {}
        if pending:
            await self.confirm(pending, outcome)


class ReviewPass:
    """QA checks, then the LLM pass when ``stages.review.llm_pass`` is on."""

    def __init__(
        self,
        *,
        repo: Repository,
        engine: Engine,
        config: PipelineConfig,
        glossary: Sequence[GlossaryEntry],
        context: QAContext,
        job_id: int | None,
        emit: Emit,
        should_stop: Callable[[], bool] = lambda: False,
    ) -> None:
        self.repo = repo
        self.config = config
        self.context = context
        self._reviewer = LLMReviewer(
            repo=repo,
            engine=engine,
            config=config,
            glossary=glossary,
            job_id=job_id,
            emit=emit,
            should_stop=should_stop,
        )

    async def run(self, scope: Iterable[int] | None = None) -> ReviewOutcome:
        scope_list = None if scope is None else list(scope)
        outcome = ReviewOutcome(qa=await run_qa(self.repo, self.context, scope=scope_list))
        if self.config.stages.review.llm_pass:
            try:
                await self._reviewer.run(scope_list, outcome)
            finally:
                if outcome.revised:
                    # Check the corrected blocks again (also when a pause interrupted the pass).
                    await run_qa(self.repo, self.context, block_ids=outcome.revised)
                    await self._reviewer.confirm_pending(outcome)
        return outcome
