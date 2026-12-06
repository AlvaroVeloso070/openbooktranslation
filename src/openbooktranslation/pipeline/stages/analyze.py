"""The analyze stage: a glossary and style notes from a sample of the book (E07).

1. :func:`sample_blocks` picks, deterministically, the headings and the opening blocks of each
   chapter (``stages.analyze.sample_tokens`` per chapter, ``max_total_tokens`` overall).
2. One ``engine.complete_json`` call returns :class:`AnalysisResult`:
   ``{terms: [{term, translation, note, kind}], style_notes}``.
3. New terms are merged into ``glossary.yaml`` (marked ``source: analyze``); existing entries
   are never changed. The style notes replace ``stages.analyze.style_notes`` in
   ``pipeline.yaml``; the translate prompt includes them.
4. ``project.analyzed_at`` is recorded, so a job with analyze enabled does not run it again.

Engine errors propagate; the caller decides (the API answers with an error, a job goes on
without the analysis, except for rate limits and sign-in problems, which pause it).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from openbooktranslation.engines.base import Engine
from openbooktranslation.model import Block, Book
from openbooktranslation.pipeline.config import MAX_STYLE_NOTES_CHARS, PipelineConfig
from openbooktranslation.pipeline.glossary import GlossaryEntry, TermKind, merge_glossary
from openbooktranslation.pipeline.prompts import render_analyze_system
from openbooktranslation.placeholders import strip_placeholders
from openbooktranslation.storage.project import Project

logger = logging.getLogger(__name__)

MAX_TERMS = 150
"""At most this many terms are asked for (and kept) per analysis."""


class AnalyzedTerm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    term: str = Field(min_length=1, max_length=200)
    translation: str = Field(max_length=200)
    note: str = Field(default="", max_length=1000)
    kind: TermKind


class AnalysisResult(BaseModel):
    """The JSON the engine must answer with.

    Lenient, so that one slip of a model does not waste a whole analysis: a missing field
    means "none", and terms that do not validate (a wrong ``kind``, an empty term, ...) are
    dropped one by one. ``terms`` that is not a list, or whose terms are all invalid, is still
    an error. The JSON schema sent
    to engines with structured output still requires both fields.
    """

    model_config = ConfigDict(json_schema_extra={"required": ["terms", "style_notes"]})

    terms: list[AnalyzedTerm] = Field(default_factory=list[AnalyzedTerm])
    style_notes: str = ""

    @field_validator("terms", mode="before")
    @classmethod
    def _drop_invalid_terms(cls, value: object) -> object:
        if not isinstance(value, list):
            return value
        kept: list[AnalyzedTerm] = []
        for item in cast(list[object], value):
            try:
                kept.append(AnalyzedTerm.model_validate(item))
            except ValidationError:
                continue
        dropped = len(cast(list[object], value)) - len(kept)
        if dropped and not kept:
            return cast(object, value)  # nothing usable: fail with the precise validation error
        if dropped:
            logger.info("analysis: dropped %d invalid term(s) of %d", dropped, dropped + len(kept))
        return kept


@dataclass(frozen=True)
class AnalysisOutcome:
    """What an analysis changed."""

    added: list[GlossaryEntry] = field(default_factory=list[GlossaryEntry])
    """Glossary entries that were new (``source: analyze``)."""
    proposed: int = 0
    """Terms the engine proposed (including those already in the glossary)."""
    style_notes: str = ""
    """The style notes now in ``pipeline.yaml``."""
    sampled_blocks: int = 0
    sampled_tokens: int = 0


def sample_blocks[B: Block](
    documents: Sequence[Sequence[B]], *, sample_tokens: int, max_total_tokens: int
) -> list[B]:
    """The blocks the analysis reads, in reading order.

    From each document: every heading, plus the blocks from its start while they fit the
    per-document budget (``sample_tokens``, lowered so that all documents together stay
    within ``max_total_tokens``; the first block is always taken). Pure and deterministic.
    """
    non_empty = [blocks for blocks in documents if blocks]
    if not non_empty:
        return []
    budget = max(1, min(sample_tokens, max_total_tokens // len(non_empty)))
    picked: list[B] = []
    for blocks in non_empty:
        used = 0
        opening = True
        for index, block in enumerate(blocks):
            if opening and (index == 0 or used + block.tokens <= budget):
                picked.append(block)
                used += block.tokens
                continue
            opening = False
            if block.kind == "heading":
                picked.append(block)
    return picked


def _plain(text: str) -> str:
    return " ".join(strip_placeholders(text).split())


def render_analyze_user(book: Book, samples: Sequence[Block], known_terms: Sequence[str]) -> str:
    """The user message: the known glossary terms and the samples, grouped by chapter."""
    titles = {document.href: document.title for document in book.documents}
    chapters: list[tuple[str, list[str]]] = []
    current: str | None = None
    for block in samples:
        if block.document_href != current:
            current = block.document_href
            chapters.append((titles.get(current) or "", []))
        chapters[-1][1].append(_plain(block.source))
    payload = {
        "known_terms": list(known_terms),
        "chapters": [{"title": title, "text": texts} for title, texts in chapters],
    }
    return json.dumps(payload, ensure_ascii=False, indent=1)


def to_entries(result: AnalysisResult) -> list[GlossaryEntry]:
    """The proposed terms as glossary entries (``source: analyze``), at most :data:`MAX_TERMS`."""
    return [
        GlossaryEntry(
            term=term.term,
            translation=term.translation,
            note=term.note,
            kind=term.kind,
            source="analyze",
        )
        for term in result.terms[:MAX_TERMS]
    ]


async def run_analysis(
    project: Project,
    engine: Engine,
    config: PipelineConfig,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> AnalysisOutcome:
    """Analyze ``project`` with ``engine`` and store the glossary and style notes."""
    settings = config.stages.analyze
    book = await project.repo.book()
    samples = sample_blocks(
        [document.blocks for document in book.documents],
        sample_tokens=settings.sample_tokens,
        max_total_tokens=settings.max_total_tokens,
    )
    glossary = project.load_glossary()
    if not samples:
        await project.repo.set_analyzed_at(clock())
        return AnalysisOutcome(style_notes=settings.style_notes)
    system = render_analyze_system(
        source_language=config.source_language,
        target_language=config.target_language,
        style_prompt=config.stages.translate.style_prompt,
        max_terms=MAX_TERMS,
    )
    user = render_analyze_user(book, samples, [entry.term for entry in glossary])
    tokens = sum(block.tokens for block in samples)
    logger.info("analyzing %s: %d block(s), ~%d tokens", project.slug, len(samples), tokens)
    result = await engine.complete_json(
        system, user, AnalysisResult, model=config.engine.model, effort=config.engine.effort
    )

    # Re-read both files: the user may have edited them while the engine was working.
    merged, added = merge_glossary(project.load_glossary(), to_entries(result))
    if added:
        project.save_glossary(merged)
    notes = result.style_notes.strip()[:MAX_STYLE_NOTES_CHARS]
    current = project.load_pipeline()
    if notes and notes != current.stages.analyze.style_notes:
        analyze = current.stages.analyze.model_copy(update={"style_notes": notes})
        stages = current.stages.model_copy(update={"analyze": analyze})
        await project.save_pipeline(current.model_copy(update={"stages": stages}))
    await project.repo.set_analyzed_at(clock())
    logger.info("analysis of %s: %d new glossary entries", project.slug, len(added))
    return AnalysisOutcome(
        added=added,
        proposed=len(result.terms),
        style_notes=notes or current.stages.analyze.style_notes,
        sampled_blocks=len(samples),
        sampled_tokens=tokens,
    )
