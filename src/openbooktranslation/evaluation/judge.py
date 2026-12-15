"""An LLM judge that reports MQM errors for source/translation block pairs.

Blocks are packed into chunks by a character budget (never split, never reordered); each chunk
is one ``complete_json`` call. Calls run with bounded concurrency. A chunk whose answer is
invalid (:class:`~openbooktranslation.engines.errors.InvalidOutput`) is retried once, then
recorded as *unjudged* in the result, so a report can say how much of the book was not judged.
Any other engine error (auth, rate limit, ...) is raised: the run is not usable then.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Sequence

from pydantic import BaseModel, ConfigDict, Field

from openbooktranslation.engines.base import Effort, Engine
from openbooktranslation.engines.errors import InvalidOutput
from openbooktranslation.evaluation.mqm import WEIGHTS, Category, JudgedError, Severity
from openbooktranslation.placeholders import strip_placeholders

log = logging.getLogger(__name__)

DEFAULT_CHUNK_CHARS = 12_000
"""Source plus translation characters per call."""
DEFAULT_CONCURRENCY = 4
INVALID_RETRIES = 1


class JudgeBlock(BaseModel):
    """One block to judge. Texts are shown to the judge with placeholders stripped."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(min_length=1)
    source: str
    translation: str

    @property
    def size(self) -> int:
        return len(self.source) + len(self.translation)


class JudgeAnswer(BaseModel):
    """The JSON the judge answers with."""

    errors: list[JudgedError] = Field(default_factory=list[JudgedError])


class UnjudgedChunk(BaseModel):
    """A chunk the judge never answered validly."""

    model_config = ConfigDict(frozen=True)

    block_ids: tuple[str, ...]
    reason: str


class JudgeResult(BaseModel):
    """What the judge found in a set of blocks."""

    model_config = ConfigDict(frozen=True)

    errors: tuple[JudgedError, ...] = ()
    chunks: int = 0
    unjudged: tuple[UnjudgedChunk, ...] = ()
    discarded: int = 0
    """Errors dropped because they named a block that was not in their chunk."""

    @property
    def unjudged_blocks(self) -> int:
        return sum(len(chunk.block_ids) for chunk in self.unjudged)


class SavedJudgement(BaseModel):
    """A judge result with what is needed to score it later (``judgements/<run>.json``)."""

    model_config = ConfigDict(frozen=True)

    sample: str
    repeat: int
    judge_engine: str
    judge_model: str | None
    words: int
    """Source words of the whole book, the denominator of the rates."""
    judged_blocks: int
    result: JudgeResult


def render_system(source_language: str, target_language: str) -> str:
    categories = "\n".join(f"- {category.value}" for category in Category)
    weights = ", ".join(f"{severity.value} = {points}" for severity, points in WEIGHTS.items())
    return f"""\
You are a meticulous professional translation reviewer applying a simplified MQM \
(Multidimensional Quality Metrics) evaluation.

You receive blocks of a book translated from {source_language} into {target_language}. Each \
block has an id, the source text and the translation. Compare every translation with its \
source and report the errors you find.

Categories:
{categories}

Severity ({weights} points):
- critical: the meaning is reversed or lost in a way that misleads the reader, or the text is \
unusable.
- major: a clear error of meaning, a missing or invented clause, text left untranslated, a \
wrong name or term that confuses the reader, or a convention that makes the passage hard to \
follow (for example a thought rendered as speech).
- minor: a small slip: awkward or calqued wording, a wrong register or form of address, a \
punctuation or typography convention broken, an inconsistent rendering.

Rules:
- Report only real errors. Do not report stylistic preferences, acceptable alternatives or \
legitimate choices of the translator.
- Quote the exact offending span of the TRANSLATION in "quote", copied character for character.
- A systematic error repeated in many blocks is reported once per block where it occurs.
- Never report the same problem twice in one block.
- Placeholders such as ⟦1⟧ are not shown to you; ignore markup.
- "block_id" must be one of the ids you were given.
- When a block has no error, report nothing for it. If no block has errors, answer \
{{"errors": []}}.

Answer with JSON only, in the form:
{{"errors": [{{"block_id": "<id>", "category": "<category>", "severity": \
"minor|major|critical", "quote": "<exact span>", "explanation": "<one short sentence>"}}]}}"""


def render_user(blocks: Sequence[JudgeBlock]) -> str:
    payload = {
        "blocks": [
            {
                "id": block.id,
                "source": strip_placeholders(block.source),
                "translation": strip_placeholders(block.translation),
            }
            for block in blocks
        ]
    }
    return json.dumps(payload, ensure_ascii=False)


def chunk_blocks(blocks: Sequence[JudgeBlock], max_chars: int) -> list[list[JudgeBlock]]:
    """Pack ``blocks`` in order into chunks of at most ``max_chars`` characters; a block larger
    than the budget gets a chunk of its own."""
    if max_chars < 1:
        raise ValueError(f"max_chars must be >= 1, got {max_chars}")
    chunks: list[list[JudgeBlock]] = []
    current: list[JudgeBlock] = []
    used = 0
    for block in blocks:
        if current and used + block.size > max_chars:
            chunks.append(current)
            current, used = [], 0
        current.append(block)
        used += block.size
    if current:
        chunks.append(current)
    return chunks


async def judge_blocks(
    engine: Engine,
    blocks: Sequence[JudgeBlock],
    *,
    source_language: str,
    target_language: str,
    model: str | None = None,
    effort: Effort | None = None,
    concurrency: int = DEFAULT_CONCURRENCY,
    max_chars: int = DEFAULT_CHUNK_CHARS,
    progress: Callable[[int, int], None] | None = None,
) -> JudgeResult:
    """Judge ``blocks`` and return the errors in reading order (``progress(done, total)`` is
    called after each chunk)."""
    if concurrency < 1:
        raise ValueError(f"concurrency must be >= 1, got {concurrency}")
    chunks = chunk_blocks(blocks, max_chars)
    system = render_system(source_language, target_language)
    semaphore = asyncio.Semaphore(concurrency)
    done = 0

    async def judge_chunk(chunk: list[JudgeBlock]) -> tuple[list[JudgedError], int, str | None]:
        nonlocal done
        ids = {block.id for block in chunk}
        user = render_user(chunk)
        reason: str | None = None
        answer: JudgeAnswer | None = None
        async with semaphore:
            for attempt in range(1 + INVALID_RETRIES):
                try:
                    answer = await engine.complete_json(
                        system, user, JudgeAnswer, model=model, effort=effort
                    )
                    break
                except InvalidOutput as error:
                    reason = str(error)
                    log.warning("judge: invalid answer (attempt %d): %s", attempt + 1, reason)
        done += 1
        if progress:
            progress(done, len(chunks))
        if answer is None:
            return [], 0, reason or "invalid output"
        kept = [error for error in answer.errors if error.block_id in ids]
        return kept, len(answer.errors) - len(kept), None

    outcomes = await asyncio.gather(*(judge_chunk(chunk) for chunk in chunks))
    errors: list[JudgedError] = []
    unjudged: list[UnjudgedChunk] = []
    discarded = 0
    for chunk, (found, dropped, reason) in zip(chunks, outcomes, strict=True):
        errors += found
        discarded += dropped
        if reason is not None:
            unjudged.append(UnjudgedChunk(block_ids=tuple(b.id for b in chunk), reason=reason))
    return JudgeResult(
        errors=tuple(errors), chunks=len(chunks), unjudged=tuple(unjudged), discarded=discarded
    )


__all__ = [
    "Category",
    "JudgeAnswer",
    "JudgeBlock",
    "JudgeResult",
    "SavedJudgement",
    "Severity",
    "UnjudgedChunk",
    "chunk_blocks",
    "judge_blocks",
    "render_system",
    "render_user",
]
