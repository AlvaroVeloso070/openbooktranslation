"""The analyze stage: a glossary and style notes from a sample of the book (E07).

1. The book is read as sections (:func:`reading_sections`): navigation blocks (table of
   contents labels and entries, :func:`is_navigation`) are left out, and each document is
   split where a run of headings starts, so a book kept in one file still has its chapters.
   When the whole text fits within ``stages.analyze.max_total_tokens``, all of it is read,
   and so it is with ``stages.analyze.coverage: full`` (E18), whatever its size.
   Otherwise :func:`sample_blocks` picks, deterministically, the headings and the opening
   blocks of each section (``stages.analyze.sample_tokens`` per section, ``max_total_tokens``
   overall). With ``sampling: diverse`` and an embedder, :func:`~openbooktranslation.
   pipeline.sampling.diverse_sample` spends half of each section's budget on varied passages
   instead (E17); it falls back to the openings when embedding fails.
2. :func:`batch_samples` splits the sample into batches of about ``stages.analyze.batch_tokens``
   (default: the engine's ``analysis_batch_tokens``; ``None``: one batch, except that a
   ``full`` coverage of a book over ``max_total_tokens`` uses :data:`FULL_BATCH_TOKENS`).
   Small local models find many more terms in several short prompts than in one long one.
3. One ``engine.complete_json`` call per batch returns :class:`AnalysisResult`:
   ``{terms: [{term, translation, note, kind}], style_notes, dialogue}``. Up to
   ``engine.concurrency`` calls run at a time and each one's ``known_terms`` holds the user's
   glossary; with a concurrency of 1 the batches run in order and include the terms found by
   the earlier ones. The results are merged in reading order whatever order the calls finish
   in (the first occurrence of a term wins), at most :data:`MAX_TOTAL_TERMS` terms are kept
   (``term`` entries are cut first). A batch whose answer is invalid is skipped when another
   batch succeeds; the style notes and the dialogue style are the first ones given.
   A target language with one firm dialogue convention
   (:data:`~openbooktranslation.pipeline.config.CONVENTIONAL_DIALOGUE`: quotation marks in
   English, dashes in Portuguese) gets it whatever the engine says: a small model tends to
   copy the original's.
4. New terms are merged into ``glossary.yaml`` (marked ``source: analyze``), their renderings
   reduced to base forms (:func:`~openbooktranslation.pipeline.glossary.bare_rendering`: no
   added article or title); existing entries are never changed. The style notes replace
   ``stages.analyze.style_notes`` in ``pipeline.yaml``, and a dialogue style replaces
   ``stages.analyze.dialogue``; the translate and review prompts include them.
5. ``stages.analyze.source_dialogue``, how the original marks speech, is computed from every
   block of the book (:func:`source_dialogue_style`), not only the sample.
6. The proposals are vetted against the whole book's text before the merge
   (:func:`~openbooktranslation.pipeline.vetting.vet_entries`): terms that do not occur, third-
   language phrases, common nouns written with a capital and kinship words tagged as names
   are dropped or corrected.
7. ``project.analyzed_at`` is recorded, so a job with analyze enabled does not run it again.

Engine errors propagate, and nothing is saved; the caller decides (the API answers with an
error, a job goes on without the analysis, except for rate limits and sign-in problems, which
pause it).
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from openbooktranslation.embeddings.base import Embedder
from openbooktranslation.embeddings.cache import project_embedder
from openbooktranslation.embeddings.errors import EmbeddingError
from openbooktranslation.engines.base import Engine
from openbooktranslation.engines.errors import InvalidOutput
from openbooktranslation.model import Block, Book
from openbooktranslation.pipeline.config import (
    AUTO_LANGUAGE,
    MAX_STYLE_NOTES_CHARS,
    DialogueStyle,
    PipelineConfig,
    conventional_dialogue,
)
from openbooktranslation.pipeline.glossary import (
    GlossaryEntry,
    TermKind,
    bare_rendering,
    merge_glossary,
)
from openbooktranslation.pipeline.prompts import render_analyze_system
from openbooktranslation.pipeline.sampling import diverse_sample
from openbooktranslation.pipeline.vetting import vet_entries
from openbooktranslation.placeholders import strip_placeholders, tokenize
from openbooktranslation.qa.dialogue import dialogue_opening
from openbooktranslation.storage.project import Project

logger = logging.getLogger(__name__)

MAX_TERMS = 150
"""At most this many terms are asked for (and kept) per engine call."""

MAX_TOTAL_TERMS = 400
"""At most this many proposals are kept over every batch of an analysis."""

FULL_BATCH_TOKENS = 20_000
"""The batch size of a ``coverage: full`` analysis when neither the settings nor the engine
give one and the book does not fit ``max_total_tokens``."""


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
    dialogue: DialogueStyle | None = None
    """How the translation punctuates dialogue; anything else than the two styles is "none"."""

    @field_validator("dialogue", mode="before")
    @classmethod
    def _lenient_dialogue(cls, value: object) -> object:
        return value if value in ("dashes", "quotes") else None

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
    """Terms the engine proposed, over every batch (including those already in the glossary)."""
    style_notes: str = ""
    """The style notes now in ``pipeline.yaml``."""
    dialogue: DialogueStyle | None = None
    """The dialogue style now in ``pipeline.yaml``."""
    source_dialogue: DialogueStyle | None = None
    """How the original marks speech, now in ``pipeline.yaml``."""
    dropped: int = 0
    """Proposed terms that vetting dropped."""
    sampled_blocks: int = 0
    sampled_tokens: int = 0
    batches: int = 0
    """Engine calls the sample was split into (``0``: nothing to analyze)."""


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


def is_navigation(block: Block) -> bool:
    """Whether ``block`` only points elsewhere in the book: a navigation label (``toc_label``)
    or a table-of-contents entry, all of whose text sits inside links (``<a href>``).
    Such blocks tell the analysis nothing about the prose, and a long table of contents can
    otherwise use up a whole chapter's sample."""
    if block.kind == "toc_label":
        return True
    links = {
        span.n
        for span in block.spans
        if not span.void and span.tag.rpartition("}")[2] == "a" and "href" in span.attrs
    }
    if not links:
        return False
    tokens, problems = tokenize(block.source)
    if problems:
        return False
    depth = 0
    linked = False
    for token in tokens:
        if token.kind == "open" and token.n in links:
            depth += 1
        elif token.kind == "close" and token.n in links:
            depth -= 1
        elif token.kind == "text" and any(char.isalnum() for char in token.text):
            if depth == 0:
                return False  # text of its own, outside the links
            linked = True
    return linked


def reading_sections[B: Block](documents: Sequence[Sequence[B]]) -> list[list[B]]:
    """The book's text as the analysis reads it: navigation blocks (:func:`is_navigation`)
    left out (and the headings of a document that holds nothing else, such as the "Contents"
    title of a table of contents), and each document split into sections where a run of
    headings starts.

    Many books (most Project Gutenberg EPUBs among them) keep every chapter in one file:
    sampling per section instead of per file reads each chapter's opening, not only the
    first one's. Pure and deterministic; empty sections are dropped."""
    sections: list[list[B]] = []
    for blocks in documents:
        others = [block for block in blocks if block.kind != "heading"]
        if others and all(is_navigation(block) for block in others):
            continue  # a table of contents: its title ("Contents") goes with it
        current: list[B] = []
        for block in blocks:
            if is_navigation(block):
                continue
            if block.kind == "heading" and current and current[-1].kind != "heading":
                sections.append(current)
                current = []
            current.append(block)
        if current:
            sections.append(current)
    return sections


def batch_samples[B: Block](samples: Sequence[B], batch_tokens: int | None) -> list[list[B]]:
    """``samples`` split into batches of at most ``batch_tokens`` (estimated), in order.

    Whole chapters (consecutive blocks of one document) go together while they fit; a chapter
    larger than the budget is split between its blocks. A block larger than the budget is a
    batch of its own. ``None`` means one batch. Pure and deterministic.
    """
    if not samples:
        return []
    if batch_tokens is None:
        return [list(samples)]
    chapters: list[list[B]] = []
    for block in samples:
        if chapters and chapters[-1][-1].document_href == block.document_href:
            chapters[-1].append(block)
        else:
            chapters.append([block])
    batches: list[list[B]] = []
    current: list[B] = []
    used = 0
    for blocks in chapters:
        size = sum(block.tokens for block in blocks)
        if current and used + size > batch_tokens:
            batches.append(current)
            current, used = [], 0
        if size <= batch_tokens:
            current.extend(blocks)
            used += size
            continue
        for block in blocks:  # an oversized chapter: split between its blocks
            if current and used + block.tokens > batch_tokens:
                batches.append(current)
                current, used = [], 0
            current.append(block)
            used += block.tokens
    if current:
        batches.append(current)
    return batches


MIN_DIALOGUE_BLOCKS = 5
DIALOGUE_SHARE = 0.8


def source_dialogue_style(
    texts: Sequence[str], source_language: str | None
) -> DialogueStyle | None:
    """How the original marks speech: the style most of the blocks that open with dialogue
    use, when there are at least :data:`MIN_DIALOGUE_BLOCKS` of them and the style has
    :data:`DIALOGUE_SHARE` of them; otherwise the convention of ``source_language``
    (``None`` or ``auto``: unknown, so ``None``). Pure."""
    openings = [style for text in texts if (style := dialogue_opening(text)) is not None]
    for style in ("dashes", "quotes"):
        count = openings.count(style)
        if len(openings) >= MIN_DIALOGUE_BLOCKS and count >= DIALOGUE_SHARE * len(openings):
            return style
    if source_language is None or source_language == AUTO_LANGUAGE:
        return None
    return conventional_dialogue(source_language)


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


def _entry(term: AnalyzedTerm, target_language: str) -> GlossaryEntry:
    translation = bare_rendering(term.term, term.translation, target_language)
    note = term.note
    if translation != term.translation:
        logger.info("analysis: %r rendered as %r, not %r", term.term, translation, term.translation)
        proposed = (
            f"Proposed as \u201c{term.translation}\u201d: add articles or titles only where "
            "the sentence or the original calls for them."
        )
        note = f"{note} {proposed}" if note else proposed
    return GlossaryEntry(
        term=term.term, translation=translation, note=note, kind=term.kind, source="analyze"
    )


def to_entries(result: AnalysisResult, target_language: str) -> list[GlossaryEntry]:
    """The proposed terms as glossary entries (``source: analyze``), at most :data:`MAX_TERMS`,
    with base-form renderings (:func:`~openbooktranslation.pipeline.glossary.bare_rendering`;
    the note keeps the proposal)."""
    return [_entry(term, target_language) for term in result.terms[:MAX_TERMS]]


async def _samples(
    project: Project, book: Book, config: PipelineConfig, embedder: Embedder | None
) -> list[Block]:
    settings = config.stages.analyze
    documents = [document.blocks for document in book.documents]
    sections = reading_sections(documents)
    whole = sum(block.tokens for blocks in sections for block in blocks)
    if settings.coverage == "full" or whole <= settings.max_total_tokens:
        return [block for blocks in sections for block in blocks]  # the whole book fits
    if settings.sampling == "diverse":
        if embedder is None:
            logger.info("diverse sampling needs embeddings; reading chapter openings instead")
        else:
            try:
                return await diverse_sample(
                    sections,
                    sample_tokens=settings.sample_tokens,
                    max_total_tokens=settings.max_total_tokens,
                    embedder=project_embedder(embedder, project.repo),
                )
            except EmbeddingError as exc:
                logger.warning("diverse sampling failed (%s); reading chapter openings", exc)
    return sample_blocks(
        sections,
        sample_tokens=settings.sample_tokens,
        max_total_tokens=settings.max_total_tokens,
    )


def cap_proposals(
    entries: list[GlossaryEntry], limit: int = MAX_TOTAL_TERMS
) -> list[GlossaryEntry]:
    """At most ``limit`` entries, in reading order: when there are more, the ``term`` entries
    are dropped from the end first (names and places matter most), then the last of the rest."""
    excess = len(entries) - limit
    if excess <= 0:
        return entries
    drop: set[int] = set()
    for index in range(len(entries) - 1, -1, -1):
        if len(drop) == excess:
            break
        if entries[index].kind == "term":
            drop.add(index)
    for index in range(len(entries) - 1, -1, -1):
        if len(drop) == excess:
            break
        drop.add(index)
    return [entry for index, entry in enumerate(entries) if index not in drop]


async def _call(engine: Engine, config: PipelineConfig, system: str, user: str) -> AnalysisResult:
    return await engine.complete_json(
        system, user, AnalysisResult, model=config.engine.model, effort=config.engine.effort
    )


async def _run_batches(
    engine: Engine,
    config: PipelineConfig,
    book: Book,
    system: str,
    batches: Sequence[Sequence[Block]],
    known: list[str],
) -> list[AnalysisResult | InvalidOutput]:
    """The answer of each batch, in reading order (an invalid one as its exception).

    With a concurrency of 1 the batches run in turn and each call's ``known_terms`` includes
    the terms of the earlier batches. Otherwise up to ``engine.concurrency`` calls run at a
    time, each with the glossary's terms only; any other error (a rate limit, a sign-in
    problem, a cancel) stops the other calls and propagates."""
    results: list[AnalysisResult | InvalidOutput] = []
    if config.engine.concurrency <= 1:
        seen = {term.casefold() for term in known}
        for batch in batches:
            try:
                result = await _call(
                    engine, config, system, render_analyze_user(book, batch, known)
                )
            except InvalidOutput as exc:
                results.append(exc)
                continue
            results.append(result)
            for entry in to_entries(result, config.target_language):
                if entry.term.casefold() not in seen:
                    seen.add(entry.term.casefold())
                    known.append(entry.term)
        return results

    limit = asyncio.Semaphore(config.engine.concurrency)

    async def one(batch: Sequence[Block]) -> AnalysisResult | InvalidOutput:
        async with limit:
            try:
                return await _call(engine, config, system, render_analyze_user(book, batch, known))
            except InvalidOutput as exc:
                return exc

    tasks = [asyncio.create_task(one(batch)) for batch in batches]
    try:
        return list(await asyncio.gather(*tasks))
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


async def run_analysis(
    project: Project,
    engine: Engine,
    config: PipelineConfig,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    embedder: Embedder | None = None,
) -> AnalysisOutcome:
    """Analyze ``project`` with ``engine`` and store the glossary and style notes.
    ``embedder`` is used for ``sampling: diverse``."""
    settings = config.stages.analyze
    book = await project.repo.book()
    samples = await _samples(project, book, config, embedder)
    glossary = project.load_glossary()
    if not samples:
        await project.repo.set_analyzed_at(clock())
        return AnalysisOutcome(
            style_notes=settings.style_notes,
            dialogue=settings.dialogue,
            source_dialogue=settings.source_dialogue,
        )
    system = render_analyze_system(
        source_language=config.source_language,
        target_language=config.target_language,
        style_prompt=config.stages.translate.style_prompt,
        max_terms=MAX_TERMS,
    )
    tokens = sum(block.tokens for block in samples)
    batch_tokens = settings.batch_tokens or engine.capabilities.analysis_batch_tokens
    if batch_tokens is None and settings.coverage == "full" and tokens > settings.max_total_tokens:
        batch_tokens = FULL_BATCH_TOKENS
    batches = batch_samples(samples, batch_tokens)
    logger.info(
        "analyzing %s: %d block(s), ~%d tokens, %d batch(es)",
        project.slug,
        len(samples),
        tokens,
        len(batches),
    )
    known = [entry.term for entry in glossary]
    results = await _run_batches(engine, config, book, system, batches, known)
    proposed: list[GlossaryEntry] = []
    proposed_terms: set[str] = set()
    proposed_count = 0
    notes = ""
    dialogue: DialogueStyle | None = None
    first_error: InvalidOutput | None = None
    succeeded = 0
    for number, (batch, result) in enumerate(zip(batches, results, strict=True), start=1):
        if isinstance(result, InvalidOutput):
            if len(batches) == 1:
                raise result
            logger.warning(
                "analysis of %s: batch %d/%d skipped (%s)",
                project.slug,
                number,
                len(batches),
                result,
            )
            first_error = first_error or result
            continue
        succeeded += 1
        proposed_count += len(result.terms)
        for entry in to_entries(result, config.target_language):
            if entry.term.casefold() not in proposed_terms:  # the first occurrence wins
                proposed_terms.add(entry.term.casefold())
                proposed.append(entry)
        notes = notes or result.style_notes.strip()
        dialogue = dialogue or result.dialogue
        logger.info(
            "analysis of %s: batch %d/%d, %d block(s), ~%d tokens, %d term(s)",
            project.slug,
            number,
            len(batches),
            len(batch),
            sum(block.tokens for block in batch),
            len(result.terms),
        )
    if first_error is not None and not succeeded:
        raise first_error
    convention = conventional_dialogue(config.target_language)
    if convention and dialogue and dialogue != convention:
        logger.info("analysis: dialogue %s, not %s (the convention)", convention, dialogue)
    dialogue = convention or dialogue

    book_texts = [block.source for block in book.iter_blocks() if not is_navigation(block)]
    source_language = config.source_language
    if source_language == AUTO_LANGUAGE:
        source_language = book.language or AUTO_LANGUAGE
    source_dialogue = source_dialogue_style(book_texts, source_language)
    proposed, rejected = vet_entries(
        proposed,
        book_texts,
        source_language=source_language,
        target_language=config.target_language,
    )
    for entry, reason in rejected:
        logger.info("analysis: dropped %r (%s)", entry.term, reason)
    total = len(proposed)
    proposed = cap_proposals(proposed, MAX_TOTAL_TERMS)
    if len(proposed) < total:
        logger.info("analysis: kept %d of %d proposed terms", len(proposed), total)

    # Re-read both files: the user may have edited them while the engine was working.
    merged, added = merge_glossary(project.load_glossary(), proposed)
    if added:
        project.save_glossary(merged)
    notes = notes[:MAX_STYLE_NOTES_CHARS]
    current = project.load_pipeline()
    update: dict[str, object] = {}
    if notes and notes != current.stages.analyze.style_notes:
        update["style_notes"] = notes
    if dialogue and dialogue != current.stages.analyze.dialogue:
        update["dialogue"] = dialogue
    if source_dialogue and source_dialogue != current.stages.analyze.source_dialogue:
        update["source_dialogue"] = source_dialogue
    if update:
        analyze = current.stages.analyze.model_copy(update=update)
        stages = current.stages.model_copy(update={"analyze": analyze})
        await project.save_pipeline(current.model_copy(update={"stages": stages}))
    await project.repo.set_analyzed_at(clock())
    logger.info("analysis of %s: %d new glossary entries", project.slug, len(added))
    return AnalysisOutcome(
        added=added,
        proposed=proposed_count,
        style_notes=notes or current.stages.analyze.style_notes,
        dialogue=dialogue or current.stages.analyze.dialogue,
        source_dialogue=source_dialogue or current.stages.analyze.source_dialogue,
        dropped=len(rejected),
        sampled_blocks=len(samples),
        sampled_tokens=tokens,
        batches=len(batches),
    )
