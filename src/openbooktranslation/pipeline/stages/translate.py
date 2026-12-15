"""The translate stage: one chunk → validated translations in the database.

For each chunk:

1. ``mark_in_progress`` (blocks that were edited or translated meanwhile are left out);
2. render the system prompt (glossary filtered to the chunk), gather the continuity context
   and call ``engine.translate``; pairs of placeholders that wrap the same content
   (``⟦1⟧⟦2⟧x⟦/2⟧⟦/1⟧``) are sent folded into one and unfolded in the answer, and void
   placeholders that show nothing (page markers, link targets:
   :func:`~openbooktranslation.placeholders.invisible_voids`) are not sent at all but put
   back into the answer at about the same place (a small model tends to drop them);
3. check every translation against the block's stored placeholder spans;
4. on success, ``save_translations`` and ``record_usage``;
5. on :class:`InvalidOutput`, save the blocks whose answers were valid, then retry the others
   up to ``max_retries`` times, telling the model what was wrong; then split them in half
   once (one attempt per half) before marking the blocks ``failed``;
6. :class:`RateLimited` and :class:`AuthRequired` propagate (the job manager pauses the job);
   any other :class:`EngineError` (including :class:`ContentRefused`) marks the blocks
   ``failed`` and the job goes on.

:meth:`TranslateStage.draft` sends one block the same way (steps 2 and 3, with the retries of
step 5) without claiming or saving it: the review's repair (E18-3) decides whether the new
translation replaces the old one.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from openbooktranslation.embeddings.base import Embedder
from openbooktranslation.engines.base import BlockIn, Engine, TranslationRequest, TranslationResult
from openbooktranslation.engines.errors import (
    AuthRequired,
    EngineError,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.engines.output import check_spans
from openbooktranslation.pipeline.chunker import Chunk, build_context
from openbooktranslation.pipeline.config import PipelineConfig
from openbooktranslation.pipeline.events import EventType
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.pipeline.postprocess import normalize_translation
from openbooktranslation.pipeline.prompts import filter_glossary, render_translate_system
from openbooktranslation.pipeline.similar import SimilarPassages
from openbooktranslation.placeholders import (
    Lifted,
    NestedMap,
    collapse_nested,
    expand_nested,
    invisible_voids,
    lift_voids,
    restore_voids,
)
from openbooktranslation.storage.errors import InvalidTransition
from openbooktranslation.storage.repository import BlockRecord, Repository

logger = logging.getLogger(__name__)

Emit = Callable[[EventType, dict[str, Any]], None]
"""``emit(event_type, data)``: publishes an event for the current job."""

_MAX_CLAIM_ROUNDS = 5
_MAX_FEEDBACK_DETAILS = 1500


def _feedback(error: InvalidOutput) -> str:
    """The retry feedback for an invalid answer: what was wrong with it."""
    details = error.details
    if len(details) > _MAX_FEEDBACK_DETAILS:
        details = details[:_MAX_FEEDBACK_DETAILS] + "…"
    return f"{error.reason.value}: {details}"


@dataclass(frozen=True)
class Draft:
    """A translation of one block that was not saved (:meth:`TranslateStage.draft`)."""

    text: str
    engine: str
    model: str | None


@dataclass
class ChunkOutcome:
    """What happened to the blocks of one chunk."""

    done: list[str] = field(default_factory=list[str])
    failed: list[str] = field(default_factory=list[str])
    skipped: list[str] = field(default_factory=list[str])
    """Blocks that were no longer pending when the chunk started (edited meanwhile)."""
    calls: int = 0
    """Engine calls made for this chunk."""


class TranslateStage:
    """Translates chunks of one project with one engine, for one job."""

    def __init__(
        self,
        *,
        repo: Repository,
        engine: Engine,
        config: PipelineConfig,
        glossary: Sequence[GlossaryEntry],
        job_id: int,
        emit: Emit,
        notes: Mapping[str, str] | None = None,
        embedder: Embedder | None = None,
    ) -> None:
        self.repo = repo
        self.engine = engine
        self.config = config
        self.glossary = list(glossary)
        self.job_id = job_id
        self._emit = emit
        self.notes = dict(notes or {})
        """Reviewer notes per block id (a single-block retranslation); never stored."""
        limit = config.stages.translate.context.similar_blocks
        self.similar = (
            SimilarPassages(repo, embedder, limit) if embedder is not None and limit > 0 else None
        )
        """Finds similar passages for the context (E17); ``None`` when off."""

    # ------------------------------------------------------------ public

    async def run_chunk(self, chunk: Chunk[BlockRecord]) -> ChunkOutcome:
        outcome = ChunkOutcome()
        blocks = await self._claim(list(chunk.blocks), outcome)
        if not blocks:
            return outcome
        retries = self.config.stages.translate.max_retries
        error, blocks = await self._attempt(blocks, outcome, attempts=1 + retries)
        if error is None:
            return outcome
        if len(blocks) > 1:
            logger.info(
                "chunk %s..%s: invalid output after %d attempts; retrying as two halves",
                blocks[0].id,
                blocks[-1].id,
                1 + retries,
            )
            await self._halves(blocks, error, outcome)
            return outcome
        await self._fail(blocks, error, outcome)
        return outcome

    async def draft(self, block: BlockRecord) -> Draft | None:
        """Translate ``block`` again, alone, without touching its state or text: the same
        request and checks as :meth:`run_chunk` (its reviewer note included), up to
        ``1 + max_retries`` attempts. ``None`` when every answer was invalid or the engine
        failed; :class:`RateLimited` and :class:`AuthRequired` propagate. The usage is
        recorded. The review's repair (E18-3) decides whether to keep the result."""
        attempts = 1 + self.config.stages.translate.max_retries
        feedback: str | None = None
        for attempt in range(1, attempts + 1):
            try:
                result = await self._call([block], ChunkOutcome(), feedback)
            except InvalidOutput as exc:
                logger.info(
                    "retranslation of %s: invalid output (attempt %d/%d): %s",
                    block.id,
                    attempt,
                    attempts,
                    exc.reason.value,
                )
                feedback = _feedback(exc)
                continue
            except (RateLimited, AuthRequired):
                raise
            except EngineError as exc:
                logger.warning("retranslation of %s failed: %s", block.id, exc.message)
                return None
            model = result.model or self.config.engine.model
            if result.usage is not None:
                await self.repo.record_usage(self.job_id, self.engine.id, model, result.usage)
            return Draft(result.translations[block.id], self.engine.id, model)
        return None

    async def _halves(
        self, blocks: list[BlockRecord], error: InvalidOutput, outcome: ChunkOutcome
    ) -> None:
        """One attempt per half of ``blocks``. A half whose answer is still truncated is
        split again, down to single blocks (a chunk of many short blocks, such as a book's
        notes, can exceed the model's output limit); any other failure fails the half."""
        middle = len(blocks) // 2
        for half in (blocks[:middle], blocks[middle:]):
            half_error, rest = await self._attempt(
                half, outcome, attempts=1, feedback=_feedback(error)
            )
            if half_error is None:
                continue
            if half_error.reason is InvalidOutputReason.TRUNCATED and len(rest) > 1:
                logger.info(
                    "%s..%s: still truncated; retrying as two halves", rest[0].id, rest[-1].id
                )
                await self._halves(rest, half_error, outcome)
            else:
                await self._fail(rest, half_error, outcome)

    # ------------------------------------------------------------ steps

    async def _claim(self, blocks: list[BlockRecord], outcome: ChunkOutcome) -> list[BlockRecord]:
        """Mark the blocks ``in_progress``, leaving out those no longer pending or failed."""
        for _ in range(_MAX_CLAIM_ROUNDS):
            if not blocks:
                return []
            try:
                await self.repo.mark_in_progress([b.id for b in blocks], self.job_id)
            except InvalidTransition as exc:
                # Edited (or otherwise handled) since the chunk was planned: never resend.
                outcome.skipped.extend(exc.offending)
                blocks = [b for b in blocks if b.id not in exc.offending]
                continue
            return blocks
        raise RuntimeError("could not claim the blocks of a chunk")  # pragma: no cover - race

    async def _attempt(
        self,
        blocks: list[BlockRecord],
        outcome: ChunkOutcome,
        *,
        attempts: int,
        feedback: str | None = None,
    ) -> tuple[InvalidOutput | None, list[BlockRecord]]:
        """Try up to ``attempts`` times.

        After an invalid answer, the blocks that were translated correctly are saved and only
        the others are tried again, with the rejection details as feedback. Returns
        ``(None, [])`` when every block was handled (saved or failed), or the last
        :class:`InvalidOutput` and the blocks still untranslated.
        """
        last: InvalidOutput | None = None
        for attempt in range(1, attempts + 1):
            try:
                result = await self._call(blocks, outcome, feedback)
            except InvalidOutput as exc:
                logger.info(
                    "invalid output for %s..%s (attempt %d/%d): %s%s",
                    blocks[0].id,
                    blocks[-1].id,
                    attempt,
                    attempts,
                    exc.reason.value,
                    f" ({len(exc.valid)} block(s) kept)" if exc.valid else "",
                )
                logger.debug("invalid output details: %s", exc.details)
                last = exc
                feedback = _feedback(exc)
                if exc.valid:
                    good = [block for block in blocks if block.id in exc.valid]
                    await self._save(good, TranslationResult(translations=exc.valid), outcome)
                    blocks = [block for block in blocks if block.id not in exc.valid]
                    if not blocks:  # pragma: no cover - a partial answer always misses one
                        return None, []
                continue
            except (RateLimited, AuthRequired):
                raise
            except EngineError as exc:
                await self._fail(blocks, exc, outcome)
                return None, []
            await self._save(blocks, result, outcome)
            return None, []
        return last, blocks

    async def _call(
        self, blocks: list[BlockRecord], outcome: ChunkOutcome, feedback: str | None = None
    ) -> TranslationResult:
        """One engine call. The blocks are sent with their redundant nested placeholders
        folded (:func:`collapse_nested`) and the answers are unfolded and checked against
        each block's spans; raises :class:`InvalidOutput` (with the valid blocks in
        ``valid``) when some answers are missing or broken."""
        settings = self.config.stages.translate
        texts = [block.source for block in blocks]
        context = await build_context(
            Chunk(tuple(blocks)), self.repo, settings.context.previous_blocks
        )
        similar: list[tuple[str, str]] = []
        if self.similar is not None:
            similar = [pair for pair in await self.similar.pairs(blocks) if pair not in context]
        system = render_translate_system(
            source_language=self.config.source_language,
            target_language=self.config.target_language,
            style_prompt=settings.style_prompt,
            style_notes=self.config.stages.analyze.style_notes,
            glossary=filter_glossary(self.glossary, texts),
            similar_passages=bool(similar),
            dialogue=self.config.stages.analyze.dialogue,
            source_dialogue=self.config.stages.analyze.source_dialogue,
        )
        context = similar + context
        # Placeholders that show nothing (page markers, link targets) are not sent: a model
        # tends to drop them, and the block would fail. They are put back in the answer.
        lifted: dict[str, Lifted] = {}
        folded: dict[str, tuple[str, NestedMap]] = {}
        for block in blocks:
            text, lifted[block.id] = lift_voids(block.source, invisible_voids(block.spans))
            folded[block.id] = collapse_nested(text)
        request = TranslationRequest(
            system=system,
            context=[
                (collapse_nested(source)[0], collapse_nested(translation)[0])
                for source, translation in context
            ],
            blocks=[
                BlockIn(id=block.id, text=folded[block.id][0], note=self.notes.get(block.id))
                for block in blocks
            ],
            model=self.config.engine.model,
            effort=self.config.engine.effort,
            feedback=feedback,
        )
        outcome.calls += 1
        try:
            result = await self.engine.translate(request)
        except InvalidOutput as exc:
            if not exc.valid:
                raise
            good, _ = self._checked(blocks, exc.valid, folded, lifted)
            raise InvalidOutput(exc.reason, exc.details, valid=good) from exc
        good, problems = self._checked(blocks, result.translations, folded, lifted)
        if problems:
            missing = any(block.id not in result.translations for block in blocks)
            reason = InvalidOutputReason.PLACEHOLDERS
            if missing:
                reason = InvalidOutputReason.MISSING_IDS
            raise InvalidOutput(reason, " | ".join(problems[:3]), valid=good)
        return result.model_copy(update={"translations": good})

    def _checked(
        self,
        blocks: Sequence[BlockRecord],
        translations: Mapping[str, str],
        folded: Mapping[str, tuple[str, NestedMap]],
        lifted: Mapping[str, Lifted],
    ) -> tuple[dict[str, str], list[str]]:
        """The answers that keep their block's spans (unfolded, with the lifted placeholders
        back, and the mechanical slips fixed by :func:`~openbooktranslation.pipeline.postprocess.
        normalize_translation`), and the problems of the others."""
        good: dict[str, str] = {}
        problems: list[str] = []
        for block in blocks:
            text = translations.get(block.id)
            if text is None:
                problems.append(f"missing id: {block.id}")
                continue
            text = restore_voids(expand_nested(text, folded[block.id][1]), lifted[block.id])
            text = normalize_translation(
                block.source,
                text,
                dialogue=self.config.stages.analyze.dialogue,
                target_language=self.config.target_language,
            )
            try:
                check_spans(block.id, text, block.spans)
            except InvalidOutput as exc:
                problems.append(exc.details)
                continue
            good[block.id] = text
        return good, problems

    async def _save(
        self, blocks: list[BlockRecord], result: TranslationResult, outcome: ChunkOutcome
    ) -> None:
        texts = {block.id: result.translations[block.id] for block in blocks}
        model = result.model or self.config.engine.model
        saved = await self.repo.save_translations(texts, self.engine.id, model, self.job_id)
        if result.usage is not None:
            await self.repo.record_usage(self.job_id, self.engine.id, model, result.usage)
        outcome.done.extend(saved)
        outcome.skipped.extend(block_id for block_id in texts if block_id not in saved)
        self._emit(
            "chunk.completed",
            {
                "block_ids": saved,
                "tokens": sum(block.tokens for block in blocks),
                "usage": None if result.usage is None else result.usage.model_dump(),
                "model": model,
            },
        )

    async def _fail(
        self, blocks: list[BlockRecord], error: EngineError, outcome: ChunkOutcome
    ) -> None:
        message = error.message
        failed = await self.repo.mark_failed([block.id for block in blocks], message)
        outcome.failed.extend(failed)
        logger.warning(
            "%d block(s) failed (%s..%s): %s", len(failed), blocks[0].id, blocks[-1].id, message
        )
        self._emit(
            "chunk.failed",
            {"block_ids": failed, "error": message, "kind": type(error).__name__},
        )
