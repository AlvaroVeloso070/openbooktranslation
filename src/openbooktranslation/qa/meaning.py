"""The ``meaning`` check: sentences omitted from, or added to, a translation (E17); and the
``alignment`` check: translations that belong to a neighbouring block.

Unlike the other checks it needs an embedder, so it is async and runs over a batch of blocks
(:func:`check_meaning`), embedding all their sentences in one go.

For each block, the source and the translation are split into sentences (:mod:`.sentences`)
and **aligned in order**, the way bitext aligners do it (dynamic programming over the two
sentence lists). Each step either:

- pairs one source sentence with one translation sentence (1-1), or one with two adjacent ones
  (1-2, 2-1: a sentence translated as two, or two as one), scoring ``similarity - threshold``;
- or leaves one sentence unpaired, scoring 0.

The best-scoring alignment wins. A pair below the threshold costs more than leaving both
sentences out, so they are left out. Two other properties follow from aligning in order:

- a merge is only chosen when it beats the 1-1 pair, that is, when the extra sentence really
  belongs to it;
- a translation sentence serves one source sentence only, so a dropped sentence cannot hide
  behind a neighbour on the same topic.

Sentences left out become findings. A source sentence is an **omission**, a translation
sentence an **addition**, and a source and a translation sentence left out at the same place
are a **mismatch**. Unpaired sentences shorter than :data:`MIN_SENTENCE_CHARS` are not
reported.

**Shifted blocks.** A model that drifts while translating a chunk can give each block the
translation of its neighbour (every id answered, so nothing else notices). Each block, short
ones included, is also compared as a whole (the mean of its sentence vectors) with the source of
the blocks next to it in the same document. When a neighbour's source is above the threshold
and matches the translation better than the block's own source by a margin (per model,
:func:`resolve_shift_margin`), and the
next or the previous block leans the same way (a shift moves a run of blocks; one block alone
is more likely an odd rendering), the block gets one ``alignment`` finding, an error, instead of
its sentence findings: it should be retranslated. It is a check of its own so that a ``meaning``
finding marked as fine (by the user or the review) does not hide it.

The threshold is per model (:data:`MODEL_THRESHOLDS`). It is measured by the E17-0 spike
(``scripts/embedding_spike.py``) for the models the spike names, estimated for the others, and
can be overridden with ``stages.review.meaning.min_similarity``.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from openbooktranslation.embeddings.base import Embedder, Vector, cosine, mean_vector
from openbooktranslation.pipeline.config import MeaningCheckConfig
from openbooktranslation.qa.base import Finding, QAInput, plain_text
from openbooktranslation.qa.sentences import MIN_SENTENCE_CHARS, split_sentences

MIN_SOURCE_CHARS = 20
"""Blocks whose plain source is shorter than this are not checked (headings, labels)."""
MAX_FINDINGS_PER_BLOCK = 3
MAX_QUOTE_CHARS = 160
SHIFT_MARGIN = 0.10
"""How much better a neighbour's source must match a translation than its own source (MiniLM
on a real shifted chapter: own 0.1-0.7, neighbour 0.6-0.95)."""
MODEL_SHIFT_MARGINS: dict[str, float] = {
    # E5 squeezes every similarity into a narrow, high band: at 0.10 it found 4 of the 29
    # shifted blocks of that chapter, at 0.03 28 (no false alarm in it nor in a whole
    # unshifted novel; MiniLM and bge-m3 find all 29 at any margin from 0.02 to 0.10).
    "onnx:multilingual-e5-small": 0.03,
}
"""Shift margins that differ from :data:`SHIFT_MARGIN`, per model family."""

Kind = Literal["omission", "addition", "mismatch"]
Direction = Literal["next", "previous"]

MODEL_THRESHOLDS: dict[str, float] = {
    # Measured (E17-0, en->pt/es, 2026-12-08): midway between the edited sentences' median
    # similarity and the faithful ones' 5th percentile.
    "onnx:paraphrase-multilingual-minilm-l12-v2": 0.53,
    "ollama:bge-m3": 0.65,
    "onnx:multilingual-e5-small": 0.84,  # E5 squeezes everything into a narrow, high band
    # Estimates, not measured yet.
    "ollama:qwen3-embedding": 0.45,
    "ollama:granite-embedding": 0.50,
    "ollama:snowflake-arctic-embed2": 0.40,
    "fake": 0.30,
}
"""The similarity below which two sentences are not a translation of each other, per model
family (the model id up to ``@`` or ``:<tag>``)."""
DEFAULT_THRESHOLD = 0.45


def _family(model_id: str) -> str:
    provider, _, name = model_id.partition(":")
    name = name.split("@", 1)[0]
    if provider == "ollama":
        name = name.split(":", 1)[0]
    return f"{provider}:{name}" if provider != "fake" else "fake"


def resolve_shift_margin(model_id: str) -> float:
    """The margin by which a neighbour must beat a block's own source (``alignment``)."""
    return MODEL_SHIFT_MARGINS.get(_family(model_id), SHIFT_MARGIN)


def resolve_threshold(model_id: str, config: MeaningCheckConfig) -> float:
    """``config.min_similarity``, else the model's threshold."""
    if config.min_similarity is not None:
        return config.min_similarity
    return MODEL_THRESHOLDS.get(_family(model_id), DEFAULT_THRESHOLD)


def _units(sentences: Sequence[str]) -> list[str]:
    """The sentences and every pair of adjacent ones."""
    pairs = [f"{a} {b}" for a, b in itertools.pairwise(sentences)]
    return [*sentences, *pairs]


@dataclass(frozen=True)
class _Prepared:
    block_id: str
    source: list[str]
    translation: list[str]


def _prepare(item: QAInput) -> _Prepared | None:
    source = plain_text(item.source)
    translation = plain_text(item.translation)
    if len(source) < MIN_SOURCE_CHARS or not translation or source == translation:
        return None
    return _Prepared(item.block_id, split_sentences(source), split_sentences(translation))


@dataclass(frozen=True)
class Shift:
    """A translation that matches a neighbouring block's source better than its own."""

    direction: Direction
    similarity: float
    """Of the translation to its own source."""
    neighbour_similarity: float
    """Of the translation to the neighbour's source."""


@dataclass(frozen=True)
class _Positioned:
    """A block as the alignment check sees it: short ones included (a heading or a short
    line can be part of a shifted run, or be where a shifted translation belongs)."""

    block_id: str
    source: list[str]
    translation: list[str]
    """Empty when the block has no translation of its own to judge."""


def _positioned(items: Sequence[QAInput]) -> dict[tuple[int, int], _Positioned]:
    blocks: dict[tuple[int, int], _Positioned] = {}
    for item in items:
        source = plain_text(item.source)
        if item.position is None or not source:
            continue
        translation = plain_text(item.translation)
        judged = translation and translation != source
        blocks[item.position] = _Positioned(
            item.block_id,
            split_sentences(source) or [source],
            (split_sentences(translation) or [translation]) if judged else [],
        )
    return blocks


def find_shifts(
    blocks: dict[tuple[int, int], _Positioned],
    vectors: dict[str, Vector],
    threshold: float,
    margin: float = SHIFT_MARGIN,
) -> dict[str, Shift]:
    """The blocks whose translation belongs to a neighbour (see the module docstring)."""
    sources = {
        position: mean_vector([vectors[sentence] for sentence in block.source])
        for position, block in blocks.items()
    }
    leaning: dict[tuple[int, int], tuple[str, Shift]] = {}
    for (document, seq), block in blocks.items():
        if not block.translation:
            continue
        translation = mean_vector([vectors[sentence] for sentence in block.translation])
        own = cosine(translation, sources[document, seq])
        best: Shift | None = None
        sides: tuple[tuple[Direction, int], ...] = (("next", seq + 1), ("previous", seq - 1))
        for direction, neighbour in sides:
            vector = sources.get((document, neighbour))
            similarity = -1.0 if vector is None else cosine(translation, vector)
            leans = similarity >= threshold and similarity - own >= margin
            if leans and (best is None or similarity > best.neighbour_similarity):
                best = Shift(direction, own, similarity)
        if best is not None:
            leaning[document, seq] = (block.block_id, best)
    shifts: dict[str, Shift] = {}
    for (document, seq), (block_id, shift) in leaning.items():
        neighbours = (leaning.get((document, seq - 1)), leaning.get((document, seq + 1)))
        if any(other is not None and other[1].direction == shift.direction for other in neighbours):
            shifts[block_id] = shift
    return shifts


@dataclass(frozen=True)
class Unpaired:
    """A sentence the alignment left out."""

    kind: Kind
    sentence: str
    """The source sentence (omission, mismatch) or the translation sentence (addition)."""
    similarity: float
    """Its best similarity to any sentence (or adjacent pair) of the other side."""


def align(
    source: Sequence[str], translation: Sequence[str], vectors: dict[str, Vector], threshold: float
) -> list[Unpaired]:
    """The sentences left out by the best in-order alignment (see the module docstring).
    ``vectors`` holds every sentence and adjacent pair of both sides."""
    n, m = len(source), len(translation)

    def sim(src: Sequence[str], tgt: Sequence[str]) -> float:
        return cosine(vectors[" ".join(src)], vectors[" ".join(tgt)])

    # best[i][j]: the best score aligning source[:i] with translation[:j]; step[i][j]: how.
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    step: list[list[tuple[int, int]]] = [[(0, 0)] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        for j in range(m + 1):
            if i == 0 and j == 0:
                continue
            options: list[tuple[float, tuple[int, int]]] = []
            for di, dj in ((1, 1), (1, 2), (2, 1)):
                if i >= di and j >= dj:
                    score = sim(source[i - di : i], translation[j - dj : j]) - threshold
                    options.append((best[i - di][j - dj] + score, (di, dj)))
            if i >= 1:
                options.append((best[i - 1][j], (1, 0)))
            if j >= 1:
                options.append((best[i][j - 1], (0, 1)))
            # Ties go to pairing (listed first), so equal scores never invent findings.
            best[i][j], step[i][j] = max(options, key=lambda option: option[0])
    left_source: list[int] = []
    left_translation: list[int] = []
    gaps: list[tuple[list[int], list[int]]] = []
    i, j = n, m
    while i or j:
        di, dj = step[i][j]
        if di and dj:
            if left_source or left_translation:
                gaps.append((left_source, left_translation))
                left_source, left_translation = [], []
        elif di:
            left_source.insert(0, i - 1)
        else:
            left_translation.insert(0, j - 1)
        i, j = i - di, j - dj
    if left_source or left_translation:
        gaps.append((left_source, left_translation))
    source_units = [vectors[text] for text in _units(source)]
    translation_units = [vectors[text] for text in _units(translation)]
    unpaired: list[Unpaired] = []
    for sources, translations in reversed(gaps):
        for index in range(max(len(sources), len(translations))):
            if index < len(sources):
                sentence = source[sources[index]]
                kind: Kind = "mismatch" if index < len(translations) else "omission"
                others = translation_units
            else:
                sentence = translation[translations[index]]
                kind = "addition"
                others = source_units
            if len(sentence) >= MIN_SENTENCE_CHARS:
                score = max(cosine(vectors[sentence], other) for other in others)
                unpaired.append(Unpaired(kind, sentence, score))
    return unpaired


def _quote(sentence: str) -> str:
    if len(sentence) <= MAX_QUOTE_CHARS:
        return sentence
    return sentence[: MAX_QUOTE_CHARS - 1].rstrip() + "…"


def _shift_message(shift: Shift) -> str:
    return (
        f"This translation seems to belong to the {shift.direction} paragraph of the original, "
        "not to this one: the paragraphs around it may be misaligned. Retranslate it."
    )


def _message(entry: Unpaired) -> str:
    quote = _quote(entry.sentence)
    match entry.kind:
        case "omission":
            return (
                f"This sentence of the original seems to be missing from the translation: “{quote}”"
            )
        case "addition":
            return (
                f"This sentence of the translation does not seem to be in the original: “{quote}”"
            )
        case "mismatch":
            return f"The translation of this sentence does not seem to say the same: “{quote}”"


async def check_meaning(
    items: Sequence[QAInput],
    embedder: Embedder,
    config: MeaningCheckConfig,
) -> list[Finding]:
    """The ``meaning`` and ``alignment`` findings of ``items``, block by block in the given
    order. Raises :class:`~openbooktranslation.embeddings.errors.EmbeddingError` when
    embedding fails."""
    prepared = {entry.block_id: entry for entry in map(_prepare, items) if entry is not None}
    positioned = _positioned(items)
    texts = list(
        dict.fromkeys(
            [
                *(
                    text
                    for entry in prepared.values()
                    for text in (*_units(entry.source), *_units(entry.translation))
                ),
                *(
                    sentence
                    for block in positioned.values()
                    for sentence in (*block.source, *block.translation)
                ),
            ]
        )
    )
    if not texts or not (prepared or any(b.translation for b in positioned.values())):
        return []
    vectors = dict(zip(texts, await embedder.embed(texts), strict=True))
    threshold = resolve_threshold(embedder.model_id, config)
    shifts = find_shifts(positioned, vectors, threshold, resolve_shift_margin(embedder.model_id))
    findings: list[Finding] = []
    for item in items:
        shift = shifts.get(item.block_id)
        if shift is not None:
            findings.append(
                Finding(
                    block_id=item.block_id,
                    check="alignment",
                    severity="error",
                    message=_shift_message(shift),
                    data={
                        "direction": shift.direction,
                        "similarity": round(shift.similarity, 3),
                        "neighbour_similarity": round(shift.neighbour_similarity, 3),
                        "threshold": round(threshold, 3),
                    },
                )
            )
            continue
        entry = prepared.get(item.block_id)
        if entry is None:
            continue
        unpaired = align(entry.source, entry.translation, vectors, threshold)
        worst = sorted(unpaired, key=lambda u: u.similarity)[:MAX_FINDINGS_PER_BLOCK]
        findings.extend(
            Finding(
                block_id=entry.block_id,
                check="meaning",
                severity="warning",
                message=_message(unpaired_item),
                data={
                    "kind": unpaired_item.kind,
                    "sentence": unpaired_item.sentence,
                    "similarity": round(unpaired_item.similarity, 3),
                    "threshold": round(threshold, 3),
                },
            )
            for unpaired_item in worst
        )
    return findings
