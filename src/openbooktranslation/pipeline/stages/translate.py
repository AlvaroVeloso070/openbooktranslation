"""The translate stage: one chunk → validated translations in the database.

For each chunk:

1. ``mark_in_progress`` (blocks that were edited or translated meanwhile are left out);
2. render the system prompt (glossary filtered to the chunk), gather the continuity context
   and call ``engine.translate``;
3. check every translation against the block's stored placeholder spans;
4. on success, ``save_translations`` and ``record_usage``;
5. on :class:`InvalidOutput`, retry up to ``max_retries`` times, then split the chunk in half
   once (one attempt per half) before marking the blocks ``failed``;
6. :class:`RateLimited` and :class:`AuthRequired` propagate (the job manager pauses the job);
   any other :class:`EngineError` (including :class:`ContentRefused`) marks the blocks
   ``failed`` and the job goes on.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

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
from openbooktranslation.pipeline.prompts import filter_glossary, render_translate_system
from openbooktranslation.storage.errors import InvalidTransition
from openbooktranslation.storage.repository import BlockRecord, Repository

logger = logging.getLogger(__name__)

Emit = Callable[[EventType, dict[str, Any]], None]
"""``emit(event_type, data)``: publishes an event for the current job."""

_MAX_CLAIM_ROUNDS = 5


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
    ) -> None:
        self.repo = repo
        self.engine = engine
        self.config = config
        self.glossary = list(glossary)
        self.job_id = job_id
        self._emit = emit
        self.notes = dict(notes or {})
        """Reviewer notes per block id (a single-block retranslation); never stored."""

    # ------------------------------------------------------------ public

    async def run_chunk(self, chunk: Chunk[BlockRecord]) -> ChunkOutcome:
        outcome = ChunkOutcome()
        blocks = await self._claim(list(chunk.blocks), outcome)
        if not blocks:
            return outcome
        retries = self.config.stages.translate.max_retries
        error = await self._attempt(blocks, outcome, attempts=1 + retries)
        if error is None:
            return outcome
        if len(blocks) > 1:
            middle = len(blocks) // 2
            logger.info(
                "chunk %s..%s: invalid output after %d attempts; retrying as two halves",
                blocks[0].id,
                blocks[-1].id,
                1 + retries,
            )
            for half in (blocks[:middle], blocks[middle:]):
                half_error = await self._attempt(half, outcome, attempts=1)
                if half_error is not None:
                    await self._fail(half, half_error, outcome)
            return outcome
        await self._fail(blocks, error, outcome)
        return outcome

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
        self, blocks: list[BlockRecord], outcome: ChunkOutcome, *, attempts: int
    ) -> InvalidOutput | None:
        """Try up to ``attempts`` times. Returns ``None`` when the blocks were handled (saved
        or failed), or the last :class:`InvalidOutput` when every attempt was invalid."""
        last: InvalidOutput | None = None
        for attempt in range(1, attempts + 1):
            try:
                result = await self._call(blocks, outcome)
            except InvalidOutput as exc:
                logger.info(
                    "invalid output for %s..%s (attempt %d/%d): %s",
                    blocks[0].id,
                    blocks[-1].id,
                    attempt,
                    attempts,
                    exc.reason.value,
                )
                logger.debug("invalid output details: %s", exc.details)
                last = exc
                continue
            except (RateLimited, AuthRequired):
                raise
            except EngineError as exc:
                await self._fail(blocks, exc, outcome)
                return None
            await self._save(blocks, result, outcome)
            return None
        return last

    async def _call(self, blocks: list[BlockRecord], outcome: ChunkOutcome) -> TranslationResult:
        settings = self.config.stages.translate
        texts = [block.source for block in blocks]
        system = render_translate_system(
            source_language=self.config.source_language,
            target_language=self.config.target_language,
            style_prompt=settings.style_prompt,
            style_notes=self.config.stages.analyze.style_notes,
            glossary=filter_glossary(self.glossary, texts),
        )
        context = await build_context(
            Chunk(tuple(blocks)), self.repo, settings.context.previous_blocks
        )
        request = TranslationRequest(
            system=system,
            context=context,
            blocks=[
                BlockIn(id=block.id, text=block.source, note=self.notes.get(block.id))
                for block in blocks
            ],
            model=self.config.engine.model,
            effort=self.config.engine.effort,
        )
        outcome.calls += 1
        result = await self.engine.translate(request)
        missing = [block.id for block in blocks if block.id not in result.translations]
        if missing:
            raise InvalidOutput(InvalidOutputReason.MISSING_IDS, f"missing ids: {missing}")
        for block in blocks:
            check_spans(block.id, result.translations[block.id], block.spans)
        return result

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
