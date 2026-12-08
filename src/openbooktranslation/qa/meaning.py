"""The ``meaning`` check: sentences omitted from, or added to, a translation (E17).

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

The threshold is per model (:data:`MODEL_THRESHOLDS`). It is measured by the E17-0 spike
(``scripts/embedding_spike.py``) for the models the spike names, estimated for the others, and
can be overridden with ``stages.review.meaning.min_similarity``.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from openbooktranslation.embeddings.base import Embedder, Vector, cosine
from openbooktranslation.pipeline.config import MeaningCheckConfig
from openbooktranslation.qa.base import Finding, QAInput, plain_text
from openbooktranslation.qa.sentences import MIN_SENTENCE_CHARS, split_sentences

MIN_SOURCE_CHARS = 20
"""Blocks whose plain source is shorter than this are not checked (headings, labels)."""
MAX_FINDINGS_PER_BLOCK = 3
MAX_QUOTE_CHARS = 160

Kind = Literal["omission", "addition", "mismatch"]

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
    """The ``meaning`` findings of ``items``, block by block in the given order. Raises
    :class:`~openbooktranslation.embeddings.errors.EmbeddingError` when embedding fails."""
    prepared = [entry for entry in map(_prepare, items) if entry is not None]
    texts = list(
        dict.fromkeys(
            text
            for entry in prepared
            for text in (*_units(entry.source), *_units(entry.translation))
        )
    )
    if not texts:
        return []
    vectors = dict(zip(texts, await embedder.embed(texts), strict=True))
    threshold = resolve_threshold(embedder.model_id, config)
    findings: list[Finding] = []
    for entry in prepared:
        unpaired = align(entry.source, entry.translation, vectors, threshold)
        worst = sorted(unpaired, key=lambda item: item.similarity)[:MAX_FINDINGS_PER_BLOCK]
        findings.extend(
            Finding(
                block_id=entry.block_id,
                check="meaning",
                severity="warning",
                message=_message(item),
                data={
                    "kind": item.kind,
                    "sentence": item.sentence,
                    "similarity": round(item.similarity, 3),
                    "threshold": round(threshold, 3),
                },
            )
            for item in worst
        )
    return findings
