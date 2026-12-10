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
- when the reviewer lists every finding the block was sent as a false alarm, the new text
  must clear one of them (re-checked at once with the deterministic checks, so not
  ``meaning``): otherwise it is an unasked rewording, which is not applied, and the false
  alarms stand for the text as it was (a block sent without findings, with
  ``llm_scope: all``, may still be corrected);
- it passes placeholder validation against the block's spans, once any invisible void
  placeholder it dropped (:func:`~openbooktranslation.placeholders.invisible_voids`, such as
  a page marker) is put back;
- the block is still ``done`` with the text that was sent (``edited`` blocks are never sent,
  nor changed).

Each applied correction is recorded as a revision; the revised blocks are checked again.

**Follow-up round**: a block can come back with its finding unanswered: its text unchanged and
the finding not listed as a false alarm, or corrected and the same check still firing on the
new text. Once the first round is over, the blocks that still have a finding of a check they
were sent get one second look, in smaller chunks and with a prompt that asks for each finding
to be fixed or listed. Blocks still flagged after it are reported as ``unresolved``.

A false alarm (``{check, reason}``) marks the block's finding of that check as fine, recorded
with the reason, engine, model and job (:meth:`Repository.review_dismissals`). Only checks the
block was sent a finding of count. For a block the reviewer also corrected, the alarm applies
after the new text is checked, and only if the finding is still there.
Invalid output splits the chunk in halves, reviewed one after the other, down to single blocks
whose invalid output is discarded (a long chunk can hit the model's length limit); other
engine errors skip the chunk;
:class:`RateLimited` and :class:`AuthRequired` propagate (the job pauses). On resume, blocks
already revised by the same job are not sent again.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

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
from openbooktranslation.placeholders import restore_missing_voids, validate
from openbooktranslation.qa import CHECKS, Finding, QAContext, QAInput, run_checks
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
    """Blocks corrected (each once, even when both rounds corrected it)."""
    confirmed: list[str] = field(default_factory=list[str])
    """Blocks with findings the reviewer marked as false alarms."""
    discarded: list[str] = field(default_factory=list[str])
    """Blocks whose correction was rejected (invalid output or placeholders)."""
    failed_chunks: int = 0
    """Chunks skipped after an engine error."""
    stopped: bool = False
    """A pause or cancel request ended the LLM pass early."""
    followup_sent: int = 0
    """Blocks sent again in the follow-up round."""
    unresolved: list[str] = field(default_factory=list[str])
    """Blocks of the follow-up round still flagged by a check they were sent (neither fixed
    nor marked as a false alarm)."""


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
        dialogue=config.stages.analyze.dialogue,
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
    items = [
        QAInput(b.id, b.source, b.translation or "", b.spans, (b.document_idx, b.seq))
        for b in blocks
    ]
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
        context: QAContext | None = None,
    ) -> None:
        self.repo = repo
        self.engine = engine
        self.config = config
        self.glossary = list(glossary)
        self.job_id = job_id
        self._emit = emit
        self._should_stop = should_stop
        self.context = context
        """The QA settings, to tell whether a correction that comes with false alarms for
        every finding fixes one of them after all (:meth:`_resolves`)."""
        self.pending_alarms: dict[str, tuple[str, dict[str, str]]] = {}
        """False alarms of corrected blocks (``id → (new text, {check: reason})``): applied
        once their new text is checked."""
        self.sent_checks: dict[str, set[str]] = {}
        """The checks each block was sent findings of in the first round."""
        self.skipped: set[str] = set()
        """Blocks whose answer was unusable (discarded, or their chunk failed)."""
        self.round_revised: list[str] = []
        """Blocks corrected in the current round, to be checked again."""
        self.followed_up: list[str] = []
        """Blocks sent in the follow-up round."""
        self._done = 0
        self._total = 0

    @property
    def scope(self) -> Literal["findings", "all"]:
        """The blocks the pass sends: ``stages.review.llm_scope``, or the engine's choice
        (``capabilities.review_scope``) for ``auto``."""
        scope = self.config.stages.review.llm_scope
        return self.engine.capabilities.review_scope if scope == "auto" else scope

    async def candidates(self, scope: Iterable[int] | None) -> list[BlockRecord]:
        """The ``done`` blocks to send: those with findings the user did not dismiss (or
        all, per :attr:`scope`), minus the ones this job already revised."""
        blocks = [
            block
            for block in await self.repo.translated_blocks(scope)
            if block.status is TranslationStatus.DONE
        ]
        if self.scope == "findings":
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
        """The first round."""
        blocks = await self.candidates(scope)
        # The request carries the source and the translation: about twice the source tokens.
        budget = max(1, self.config.stages.translate.chunk_tokens // 2)
        chunks = make_chunks(blocks, budget)
        logger.info("LLM review: %d block(s) in %d chunk(s)", len(blocks), len(chunks))
        await self._run_chunks(chunks, outcome, followup=False)

    async def followup_candidates(self) -> list[BlockRecord]:
        """The blocks of the first round still ``done`` and still flagged (not dismissed) by
        a check they were sent a finding of."""
        ids = [block_id for block_id in self.sent_checks if block_id not in self.skipped]
        flagged = await self._still_flagged(ids)
        blocks = await self.repo.translated_blocks(None, flagged)
        return [block for block in blocks if block.status is TranslationStatus.DONE]

    async def followup(self, outcome: ReviewOutcome) -> None:
        """The follow-up round: one more look at the blocks whose findings are unanswered,
        in smaller chunks (a small model follows the instructions better)."""
        blocks = await self.followup_candidates()
        if not blocks:
            return
        budget = max(1, self.config.stages.translate.chunk_tokens // 4)
        chunks = make_chunks(blocks, budget)
        logger.info(
            "LLM review, follow-up: %d block(s) with unanswered findings in %d chunk(s)",
            len(blocks),
            len(chunks),
        )
        self.followed_up = [block.id for block in blocks]
        await self._run_chunks(chunks, outcome, followup=True)

    async def unresolved(self) -> list[str]:
        """The blocks of the follow-up round still flagged by a check they were sent."""
        return await self._still_flagged(self.followed_up)

    async def _still_flagged(self, ids: Sequence[str]) -> list[str]:
        stored = await self.repo.findings_for(ids)
        return [
            block_id
            for block_id in ids
            if any(
                not record.dismissed and record.check in self.sent_checks.get(block_id, ())
                for record in stored.get(block_id, [])
            )
        ]

    async def _run_chunks(
        self, chunks: Sequence[Chunk[BlockRecord]], outcome: ReviewOutcome, *, followup: bool
    ) -> None:
        # The follow-up round extends the total, so the progress never goes back.
        self._total += sum(len(chunk.blocks) for chunk in chunks)
        self._progress(0, outcome)
        # Up to engine.concurrency chunks at a time, started in order.
        limit = asyncio.Semaphore(self.config.engine.concurrency)

        async def review(chunk: Chunk[BlockRecord]) -> None:
            async with limit:
                if outcome.stopped or self._should_stop():
                    outcome.stopped = True
                    return
                if followup:
                    outcome.followup_sent += len(chunk.blocks)
                else:
                    outcome.sent += len(chunk.blocks)
                await self._review(chunk, outcome, followup=followup)
                self._done += len(chunk.blocks)
                self._progress(len(chunk.blocks), outcome)

        tasks = [asyncio.create_task(review(chunk)) for chunk in chunks]
        try:
            await asyncio.gather(*tasks)
        except BaseException:
            # A pause (rate limit, sign-in) or a cancel: stop the other chunks, then report it.
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

    def _progress(self, blocks: int, outcome: ReviewOutcome) -> None:
        """``review.progress``: sent after every chunk, whatever came of it."""
        self._emit(
            "review.progress",
            {
                "done": self._done,
                "total": self._total,
                "blocks": blocks,
                "corrected": len(outcome.revised),
            },
        )

    async def _review(
        self, chunk: Chunk[BlockRecord], outcome: ReviewOutcome, *, followup: bool
    ) -> None:
        blocks = list(chunk.blocks)
        findings = await self.repo.findings_for(chunk.ids)
        if not followup:
            for block in blocks:
                self.sent_checks[block.id] = {
                    f.check for f in findings.get(block.id, []) if not f.dismissed
                }
        system = render_review_system(
            source_language=self.config.source_language,
            target_language=self.config.target_language,
            style_prompt=self.config.stages.translate.style_prompt,
            style_notes=self.config.stages.analyze.style_notes,
            glossary=filter_glossary(self.glossary, [block.source for block in blocks]),
            followup=followup,
            dialogue=self.config.stages.analyze.dialogue,
        )
        try:
            result = await self.engine.complete_json(
                system,
                render_review_user(blocks, findings),
                ReviewResult,
                model=self.config.engine.model,
                effort=self.config.engine.effort,
            )
        except InvalidOutput as exc:
            if len(blocks) > 1:
                middle = len(blocks) // 2
                logger.info(
                    "LLM review of %s..%s: invalid output (%s); retrying as two halves",
                    chunk.ids[0],
                    chunk.ids[-1],
                    exc,
                )
                for half in (blocks[:middle], blocks[middle:]):
                    await self._review(Chunk(tuple(half)), outcome, followup=followup)
                return
            logger.info(
                "LLM review of %s..%s: invalid output (%s)", chunk.ids[0], chunk.ids[-1], exc
            )
            outcome.discarded.extend(chunk.ids)
            self.skipped.update(chunk.ids)
            return
        except (RateLimited, AuthRequired):
            raise
        except EngineError as exc:
            logger.warning("LLM review of %s..%s failed: %s", chunk.ids[0], chunk.ids[-1], exc)
            outcome.failed_chunks += 1
            self.skipped.update(chunk.ids)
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
            text = restore_missing_voids(item.text, block.source, block.spans)
            if text != block.translation and validate(text, block.spans):
                logger.info("LLM review of %s: correction breaks placeholders", item.id)
                outcome.discarded.append(item.id)
                self.skipped.add(item.id)
                continue
            if (
                text != block.translation
                and sent
                and set(reasons) >= sent
                and not await self._resolves(block, text, sent)
            ):
                # Every finding judged a false alarm, and the new text fixes none of them: an
                # unasked rewording, which makes a small model's translation worse as often
                # as better. The false alarms stand for the text as it was.
                logger.info("LLM review of %s: rewording without a finding kept out", item.id)
                text = block.translation
            if text == block.translation:
                if reasons:
                    alarms[item.id] = reasons
                continue
            changes[item.id] = (block.translation, text)
            if reasons:
                self.pending_alarms[item.id] = (text, reasons)
        if alarms:
            current = {key: (by_id[key].translation or "", value) for key, value in alarms.items()}
            await self.confirm(current, outcome)
        if not changes:
            return
        model = self.config.engine.model
        revised = await self.repo.revise_translations(changes, self.engine.id, model, self.job_id)
        outcome.revised.extend(block_id for block_id in revised if block_id not in outcome.revised)
        self.round_revised.extend(revised)
        for block_id in changes:
            if block_id not in revised:
                self.pending_alarms.pop(block_id, None)
        if revised:
            self._emit("chunk.revised", {"block_ids": revised})

    async def _resolves(self, block: BlockRecord, text: str, checks: set[str]) -> bool:
        """Whether ``text`` clears one of ``checks`` that the deterministic QA checks can tell
        on their own (not ``meaning``, which needs the neighbouring blocks and embeddings).
        Without a QA context nothing can be told: ``False``."""
        if self.context is None:
            return False
        decidable = checks & set(CHECKS)
        if not decidable:
            return False
        item = QAInput(block.id, block.source, text, block.spans)
        findings = await asyncio.to_thread(run_checks, [item], self.context)
        return bool(decidable - {finding.check for finding in findings})

    async def confirm(
        self, alarms: Mapping[str, tuple[str, Mapping[str, str]]], outcome: ReviewOutcome
    ) -> None:
        """Record false alarms: ``block id → (the text judged, {check: reason})``."""
        confirmed = await self.repo.review_dismissals(
            alarms, self.engine.id, self.config.engine.model, self.job_id
        )
        outcome.confirmed.extend(
            block_id for block_id in confirmed if block_id not in outcome.confirmed
        )

    async def confirm_pending(self, outcome: ReviewOutcome) -> None:
        """Apply the false alarms of corrected blocks (their new text was checked again)."""
        pending, self.pending_alarms = self.pending_alarms, {}
        if pending:
            await self.confirm(pending, outcome)


class ReviewPass:
    """QA checks, then the LLM pass when ``stages.review.llm_pass`` is on: a first round,
    then a follow-up round for the findings left unanswered."""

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
            context=context,
        )

    async def run(self, scope: Iterable[int] | None = None) -> ReviewOutcome:
        scope_list = None if scope is None else list(scope)
        outcome = ReviewOutcome(qa=await run_qa(self.repo, self.context, scope=scope_list))
        if not self.config.stages.review.llm_pass:
            return outcome
        reviewer = self._reviewer
        try:
            await reviewer.run(scope_list, outcome)
        finally:
            # Check the corrected blocks again (also when a pause interrupted the pass).
            await self._recheck(outcome)
        if outcome.stopped:
            return outcome
        try:
            await reviewer.followup(outcome)
        finally:
            await self._recheck(outcome)
        outcome.unresolved = await reviewer.unresolved()
        if outcome.followup_sent:
            logger.info(
                "LLM review, follow-up: %d block(s) sent, %d still flagged",
                outcome.followup_sent,
                len(outcome.unresolved),
            )
        return outcome

    async def _recheck(self, outcome: ReviewOutcome) -> None:
        """Check the blocks the last round corrected, then apply their pending false alarms."""
        revised, self._reviewer.round_revised = self._reviewer.round_revised, []
        if revised:
            await run_qa(self.repo, self.context, block_ids=revised)
            await self._reviewer.confirm_pending(outcome)
