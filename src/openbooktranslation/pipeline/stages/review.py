"""The review stage: deterministic QA checks, then an optional LLM review pass (E07, E18-3).

**QA** (:func:`run_qa`): every translated block (``done`` or ``edited``) in scope goes through
:func:`openbooktranslation.qa.run_checks`, then, with an embedder, through the ``meaning``
check (E17; skipped with a log line when embedding fails); the block's stored findings are
replaced.

**LLM pass** (:class:`LLMReviewer`, ``stages.review.llm_pass``): the ``done`` blocks with
findings (or all of them, with ``llm_scope: all``) are sent in chunks with their source,
translation and findings, which the prompt calls hints. The reviewer reads each block as a
critic and answers only for the blocks with a real error or a finding to dismiss::

    {"blocks": [{"id", "edits": [{quote, fix, category, severity, reason}],
                 "false_alarms": [{check, reason}]}]}

An edit replaces ``quote``, a span copied from the current translation, with ``fix``
(:mod:`openbooktranslation.pipeline.edits`). Edits apply one at a time, and each is refused on
its own when its quote is not found exactly once, when it changes nothing, or when the result
breaks the block's placeholders (once any invisible void placeholder it dropped, such as a page
marker, is put back), brings back a word of the original the translation did not have (glossary
renderings excepted) or makes a deterministic check fire that did not (not ``meaning``). So a
reviewer cannot reword a paragraph: it can only point at errors, and every change comes with
its category, severity and reason, recorded with the revision. Refusals are logged and counted
(:attr:`ReviewOutcome.edits_rejected`). An answer in the old shape (a rewritten ``text``) is
not applied. A block changes only while it is still ``done`` with the text that was sent
(``edited`` blocks are never sent, nor changed).

**Repair**: a block the reviewer reported with an ``omission`` or ``untranslated`` error none of
whose edits of those categories could be applied (an edit with an empty quote asks for this) is
translated again, alone, through the translate stage with the reasons as a reviewer note (the
injected ``repair`` callable, :class:`~.translate.TranslateStage.draft`). The block stays
``done`` with its text meanwhile: the new translation replaces it, as a revision, only when it
adds no deterministic finding the old text did not have, and a failed or rejected retranslation
leaves the block as it was (counted in ``repair_failed``, reported ``unresolved``). Without a
``repair`` callable, such blocks are only reported ``unresolved``.

The revised blocks are checked again.

**Follow-up round**: a block can come back with its finding unanswered: no edit fixed it (the
check still fires on the new text) and it was not listed as a false alarm. Once the first round
is over, the blocks that still have a finding of a check they were sent get one second look, in
smaller chunks and with a prompt that asks for each finding to be fixed or listed. Blocks still
flagged after it are reported as ``unresolved``.

A false alarm (``{check, reason}``) marks the block's finding of that check as fine, recorded
with the reason, engine, model and job (:meth:`Repository.review_dismissals`). Only checks the
block was sent a finding of count. For a block whose text the edits changed, the alarm applies
after the new text is checked, and only if the finding is still there.
Invalid output splits the chunk in halves, reviewed one after the other, down to single blocks
whose invalid output is discarded (a long chunk can hit the model's length limit); other
engine errors skip the chunk;
:class:`RateLimited` and :class:`AuthRequired` propagate (the job pauses), also from a repair.
On resume, blocks already revised by the same job are not sent again.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, cast

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from openbooktranslation.embeddings.base import Embedder
from openbooktranslation.embeddings.cache import project_embedder
from openbooktranslation.embeddings.errors import EmbeddingError
from openbooktranslation.engines.base import MAX_NOTE_CHARS, Engine
from openbooktranslation.engines.errors import AuthRequired, EngineError, InvalidOutput, RateLimited
from openbooktranslation.pipeline.chunker import Chunk, make_chunks
from openbooktranslation.pipeline.config import AUTO_LANGUAGE, PipelineConfig
from openbooktranslation.pipeline.edits import (
    REPAIR_CATEGORIES,
    EditGuard,
    SpanEdit,
    apply_edits,
    parse_edits,
    words,
)
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.pipeline.prompts import filter_glossary, render_review_system
from openbooktranslation.pipeline.stages.translate import Draft, Emit
from openbooktranslation.qa import Finding, QAContext, QAInput, run_checks
from openbooktranslation.qa.meaning import check_meaning
from openbooktranslation.storage.repository import (
    BlockRecord,
    FindingRecord,
    ProjectInfo,
    Repository,
    RevisionNote,
    TranslationStatus,
)

logger = logging.getLogger(__name__)


MAX_REASON_CHARS = 500

Repair = Callable[[BlockRecord, str], Awaitable[Draft | None]]
"""``repair(block, note)``: the block translated again, alone, with ``note`` as the reviewer's
guidance, without saving it; ``None`` when that failed. :class:`RateLimited` and
:class:`AuthRequired` propagate."""


def _lenient_list[M: BaseModel](model: type[M], value: object, what: str) -> object:
    """The items of a raw list that validate as ``model``, the others dropped (and logged);
    a list none of whose items validates is returned as is (and fails validation)."""
    if not isinstance(value, list):
        return value
    items = cast("list[object]", value)
    kept: list[M] = []
    for item in items:
        try:
            kept.append(model.model_validate(item))
        except ValidationError:
            continue
    dropped = len(items) - len(kept)
    if dropped and not kept:
        return cast(object, value)  # nothing usable: fail with the precise validation error
    if dropped:
        logger.info("LLM review: dropped %d invalid %s of %d", dropped, what, len(items))
    return kept


class FalseAlarm(BaseModel):
    """A finding the reviewer judged wrong for the block's translation."""

    model_config = ConfigDict(json_schema_extra={"required": ["check", "reason"]})

    check: str
    reason: str = ""

    @field_validator("reason")
    @classmethod
    def _trim(cls, value: str) -> str:
        return value.strip()[:MAX_REASON_CHARS]


class ReviewedBlock(BaseModel):
    """The reviewer's answer for one block: its edits and the findings it judged wrong.

    Lenient: an invalid edit or false alarm is dropped on its own (:func:`parse_edits`). A
    rewritten ``text`` (the answer contract before E18-3) is ignored."""

    model_config = ConfigDict(json_schema_extra={"required": ["id", "edits", "false_alarms"]})

    id: str
    edits: list[SpanEdit] = Field(default_factory=list[SpanEdit])
    false_alarms: list[FalseAlarm] = Field(default_factory=list[FalseAlarm])

    @model_validator(mode="before")
    @classmethod
    def _old_shape(cls, data: object) -> object:
        if isinstance(data, dict):
            raw = cast("dict[str, object]", data)
            if "text" in raw and not raw.get("edits"):
                logger.info(
                    "LLM review of %s: a rewritten text instead of edits; not applied",
                    raw.get("id"),
                )
        return cast(object, data)

    @field_validator("edits", mode="before")
    @classmethod
    def _drop_invalid_edits(cls, value: object) -> object:
        return parse_edits(value)

    @field_validator("false_alarms", mode="before")
    @classmethod
    def _drop_invalid_alarms(cls, value: object) -> object:
        if value is None:
            return []
        kept = _lenient_list(FalseAlarm, value, "false alarm(s)")
        return [] if kept is value and isinstance(value, list) else kept


class ReviewResult(BaseModel):
    """The JSON the engine must answer with: ``{"blocks": [...]}`` (``translations``, the key
    of the old contract, is accepted too). Blocks without a usable id are dropped one by one;
    an answer none of whose blocks is usable is invalid."""

    model_config = ConfigDict(validate_by_name=True, validate_by_alias=True)

    blocks: list[ReviewedBlock] = Field(validation_alias=AliasChoices("blocks", "translations"))

    @field_validator("blocks", mode="before")
    @classmethod
    def _drop_invalid_blocks(cls, value: object) -> object:
        return _lenient_list(ReviewedBlock, value, "block(s)")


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
    """Blocks corrected, by edits or a repair (each once, even when both rounds did)."""
    confirmed: list[str] = field(default_factory=list[str])
    """Blocks with findings the reviewer marked as false alarms."""
    discarded: list[str] = field(default_factory=list[str])
    """Blocks whose answer was unusable (invalid output, even alone)."""
    failed_chunks: int = 0
    """Chunks skipped after an engine error."""
    stopped: bool = False
    """A pause or cancel request ended the LLM pass early."""
    followup_sent: int = 0
    """Blocks sent again in the follow-up round."""
    unresolved: list[str] = field(default_factory=list[str])
    """Blocks of the follow-up round still flagged by a check they were sent (neither fixed
    nor marked as a false alarm), and blocks reported with an omission or untranslated text
    that could not be repaired."""
    edits_applied: int = 0
    """Edits applied."""
    edits_rejected: dict[str, int] = field(default_factory=dict[str, int])
    """Edits refused, by reason (:data:`~openbooktranslation.pipeline.edits.RejectReason`;
    the requests to translate a block again, edits with an empty quote, are not counted)."""
    repaired: list[str] = field(default_factory=list[str])
    """Blocks translated again for an omission or untranslated text, and kept."""
    repair_failed: list[str] = field(default_factory=list[str])
    """Blocks whose retranslation failed or added a finding (left as they were)."""


def qa_context(
    config: PipelineConfig,
    info: ProjectInfo | None,
    glossary: Sequence[GlossaryEntry],
    *,
    embedder: Embedder | None = None,
) -> QAContext:
    """The QA settings of a project: ``auto`` source falls back to the language given at
    import, then to the book's metadata (unknown without ``info``). ``embedder`` enables the
    ``meaning`` check."""
    source: str | None = config.source_language
    if source == AUTO_LANGUAGE:
        source = None if info is None else info.source_language or info.book_language
    return QAContext(
        target_language=config.target_language,
        source_language=source,
        glossary=list(glossary),
        length_ratio=config.stages.review.length_ratio,
        min_detect_chars=config.stages.review.min_detect_chars,
        dialogue=config.stages.analyze.dialogue,
        source_dialogue=config.stages.analyze.source_dialogue,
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


_REPAIR_FALLBACK = {
    "omission": "part of the original is missing from the translation",
    "untranslated": "part of the translation is still in the original language",
}


def repair_note(edits: Sequence[SpanEdit]) -> str:
    """The reviewer note of a repair: translate the whole block again, with the reasons the
    reviewer gave (capped at :data:`MAX_NOTE_CHARS`)."""
    lines = dict.fromkeys(
        f"- {edit.category}: {edit.reason or _REPAIR_FALLBACK.get(edit.category, '')}"
        for edit in edits
    )
    note = (
        "A reviewer found that the current translation of this block leaves part of the"
        " original out or untranslated. Translate the whole block again, completely: leave"
        " nothing out and nothing in the original language. The reviewer's notes:\n"
        + "\n".join(lines)
    )
    return note[:MAX_NOTE_CHARS]


def _note(edit: SpanEdit) -> RevisionNote:
    return RevisionNote(category=edit.category, severity=edit.severity, reason=edit.reason)


class LLMReviewer:
    """The LLM review pass over one project, for one job.

    ``engine`` reviews; ``repair`` (optional) translates a block again, possibly with another
    engine (see the module docstring)."""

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
        repair: Repair | None = None,
    ) -> None:
        self.repo = repo
        self.engine = engine
        self.config = config
        self.glossary = list(glossary)
        self.job_id = job_id
        self._emit = emit
        self._should_stop = should_stop
        self.context = context if context is not None else qa_context(config, None, glossary)
        """The QA settings the edits are checked with (no new finding)."""
        self._repair = repair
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
        self.unrepaired: list[str] = []
        """Blocks reported with an omission or untranslated text that could not be repaired."""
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
        """The blocks of the follow-up round still flagged by a check they were sent, then the
        blocks that could not be repaired."""
        flagged = await self._still_flagged(self.followed_up)
        return list(dict.fromkeys([*flagged, *self.unrepaired]))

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
            source_dialogue=self.config.stages.analyze.source_dialogue,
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
        notes: dict[str, list[RevisionNote]] = {}
        alarms: dict[str, dict[str, str]] = {}
        repairs: dict[str, list[SpanEdit]] = {}
        seen: set[str] = set()
        for item in result.blocks:
            block = by_id.get(item.id)
            if block is None or block.translation is None or item.id in seen:
                continue
            seen.add(item.id)
            sent = {f.check for f in findings.get(item.id, []) if not f.dismissed}
            reasons = {a.check: a.reason for a in item.false_alarms if a.check in sent}
            text, applied = await self._apply(block, item.edits, outcome)
            wanted = [edit for edit in item.edits if edit.category in REPAIR_CATEGORIES]
            if wanted and not any(edit.category in REPAIR_CATEGORIES for edit in applied):
                repairs[item.id] = wanted
            if text == block.translation:
                if reasons:
                    alarms[item.id] = reasons
                continue
            changes[item.id] = (block.translation, text)
            notes[item.id] = [_note(edit) for edit in applied]
            if reasons:
                self.pending_alarms[item.id] = (text, reasons)
        if alarms:
            current = {key: (by_id[key].translation or "", value) for key, value in alarms.items()}
            await self.confirm(current, outcome)
        if changes:
            await self._revise(changes, notes, outcome, self.engine.id, self.config.engine.model)
        for block_id, edits in repairs.items():
            if outcome.stopped or self._should_stop():
                outcome.stopped = True
                return
            await self._repair_block(block_id, edits, outcome)

    def _guard(self, block: BlockRecord) -> EditGuard:
        renderings = filter_glossary(self.glossary, [block.source])
        return EditGuard(
            source=block.source,
            spans=block.spans,
            context=self.context,
            dialogue=self.config.stages.analyze.dialogue,
            allowed_words=frozenset(w for entry in renderings for w in words(entry.translation)),
            block_id=block.id,
        )

    async def _apply(
        self, block: BlockRecord, edits: Sequence[SpanEdit], outcome: ReviewOutcome
    ) -> tuple[str, list[SpanEdit]]:
        """The block's text with the edits that pass the guards applied (as it would be
        saved), and those edits; counts and logs the others."""
        translation = block.translation or ""
        if not edits:
            return translation, []
        guard = self._guard(block)
        # The guards run the QA checks (language detection is CPU-bound).
        result = await asyncio.to_thread(apply_edits, translation, edits, guard)
        outcome.edits_applied += len(result.applied)
        for edit, reason in result.rejected:
            if reason == "no_quote" and edit.category in REPAIR_CATEGORIES:
                continue  # a request to translate the block again
            outcome.edits_rejected[reason] = outcome.edits_rejected.get(reason, 0) + 1
            logger.info(
                "LLM review of %s: %s edit refused (%s): %r → %r",
                block.id,
                edit.category,
                reason,
                edit.quote[:80],
                edit.fix[:80],
            )
        if not result.applied:
            return translation, []
        return guard.finish(result.text), result.applied

    async def _revise(
        self,
        changes: dict[str, tuple[str, str]],
        notes: Mapping[str, Sequence[RevisionNote]],
        outcome: ReviewOutcome,
        engine: str,
        model: str | None,
    ) -> list[str]:
        """Apply ``changes`` (``id → (old, new)``) as revisions by ``engine`` and ``model``."""
        revised = await self.repo.revise_translations(changes, engine, model, self.job_id, notes)
        outcome.revised.extend(block_id for block_id in revised if block_id not in outcome.revised)
        self.round_revised.extend(revised)
        for block_id in changes:
            if block_id not in revised:
                self.pending_alarms.pop(block_id, None)
        if revised:
            self._emit("chunk.revised", {"block_ids": revised})
        return revised

    async def _repair_block(
        self, block_id: str, edits: Sequence[SpanEdit], outcome: ReviewOutcome
    ) -> None:
        """Translate a block reported with an omission or untranslated text again; keep the
        result only when it adds no deterministic finding (the block stays ``done`` with its
        text until then)."""
        if self._repair is None:
            logger.info(
                "LLM review of %s: %s reported; no retranslation", block_id, edits[0].category
            )
            self._unrepaired(block_id)
            return
        block = await self.repo.get_block(block_id)
        old = block.translation
        if block.status is not TranslationStatus.DONE or old is None:
            return  # edited (or otherwise handled) meanwhile: never touched
        try:
            draft = await self._repair(block, repair_note(edits))
        except (RateLimited, AuthRequired):
            raise
        except EngineError as exc:
            logger.warning("LLM review of %s: the retranslation failed: %s", block_id, exc)
            draft = None
        problem = await self._repair_problem(block, old, draft)
        if problem is None and draft is not None:
            changes = {block_id: (old, draft.text)}
            notes = {block_id: [_note(edit) for edit in edits]}
            self.pending_alarms.pop(block_id, None)
            revised = await self._revise(changes, notes, outcome, draft.engine, draft.model)
            if revised:
                logger.info("LLM review of %s: translated again (%s)", block_id, edits[0].category)
                outcome.repaired.append(block_id)
                if block_id in self.unrepaired:
                    self.unrepaired.remove(block_id)
                return
            problem = "the block changed meanwhile"
        logger.info("LLM review of %s: not repaired: %s", block_id, problem)
        outcome.repair_failed.append(block_id)
        self._unrepaired(block_id)

    async def _repair_problem(
        self, block: BlockRecord, old: str, draft: Draft | None
    ) -> str | None:
        """Why a retranslation cannot replace ``old`` (``None``: it can)."""
        if draft is None:
            return "the retranslation failed"
        if draft.text == old:
            return "the retranslation is the same text"
        guard = self._guard(block)
        new = draft.text
        added = await asyncio.to_thread(lambda: guard.checks(new) - guard.checks(old))
        if added:
            return f"the retranslation adds findings ({', '.join(sorted(added))})"
        return None

    def _unrepaired(self, block_id: str) -> None:
        if block_id not in self.unrepaired:
            self.unrepaired.append(block_id)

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
    then a follow-up round for the findings left unanswered.

    ``engine`` reviews; ``repair`` translates a block again (see the module docstring)."""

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
        repair: Repair | None = None,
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
            repair=repair,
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
        logger.info(
            "LLM review: %d edit(s) applied, refused %s; %d block(s) translated again, %d not",
            outcome.edits_applied,
            outcome.edits_rejected or "none",
            len(outcome.repaired),
            len(outcome.repair_failed),
        )
        return outcome

    async def _recheck(self, outcome: ReviewOutcome) -> None:
        """Check the blocks the last round corrected, then apply their pending false alarms."""
        revised, self._reviewer.round_revised = self._reviewer.round_revised, []
        if revised:
            await run_qa(self.repo, self.context, block_ids=revised)
            await self._reviewer.confirm_pending(outcome)
