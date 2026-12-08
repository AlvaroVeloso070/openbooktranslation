"""Diverse sampling for the analysis (E17, ``stages.analyze.sampling: diverse``).

The default sample (:func:`~openbooktranslation.pipeline.stages.analyze.sample_blocks`) reads
the headings and the opening of each chapter, so a name that first appears mid-chapter is
never seen. :func:`diverse_sample` spends the same budget differently:

- each chapter's budget is split in two: half goes to its opening, as before (headings are
  always kept);
- the other half goes to the chapter's passages least like what was already picked from it
  (farthest-first over embeddings): a new scene, a new place, new people;
- only substantial paragraphs are candidates (:data:`MIN_CHARS`), at most
  :data:`MAX_CANDIDATES_PER_DOCUMENT` per chapter, evenly spread, which keeps the pure-Python
  arithmetic quick;
- the result is in reading order and deterministic for a given embedder.
"""

from __future__ import annotations

from collections.abc import Sequence

from openbooktranslation.embeddings.base import Embedder, Vector, cosine
from openbooktranslation.model import Block
from openbooktranslation.placeholders import strip_placeholders

MIN_CHARS = 80
"""Shorter blocks are not picked for diversity (they are rarely informative)."""
MAX_CANDIDATES_PER_DOCUMENT = 200


def _plain(block: Block) -> str:
    return " ".join(strip_placeholders(block.source).split())


def _spread[T](items: Sequence[T], limit: int) -> list[T]:
    """At most ``limit`` of ``items``, evenly spaced, in order."""
    if len(items) <= limit:
        return list(items)
    step = len(items) / limit
    return [items[int(index * step)] for index in range(limit)]


def _openings[B: Block](blocks: Sequence[B], budget: int) -> list[B]:
    """Every heading, plus the blocks from the start while they fit ``budget`` (the first
    block always), as the default sample does for one chapter."""
    picked: list[B] = []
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


def _farthest_first[B: Block](
    candidates: Sequence[B],
    vectors: Sequence[Vector],
    anchors: Sequence[Vector],
    budget: int,
) -> list[B]:
    """Pick candidates, each time the one least similar to everything picked or anchored,
    while they fit ``budget`` tokens."""
    closest = [
        max((cosine(vector, anchor) for anchor in anchors), default=-1.0) for vector in vectors
    ]
    chosen: list[B] = []
    taken: set[int] = set()
    remaining = budget
    while True:
        options = [
            index
            for index, block in enumerate(candidates)
            if index not in taken and block.tokens <= remaining
        ]
        if not options:
            return chosen
        best = min(options, key=lambda index: (closest[index], index))
        taken.add(best)
        chosen.append(candidates[best])
        remaining -= candidates[best].tokens
        for index, vector in enumerate(vectors):
            if index not in taken:
                closest[index] = max(closest[index], cosine(vector, vectors[best]))


async def diverse_sample[B: Block](
    documents: Sequence[Sequence[B]],
    *,
    sample_tokens: int,
    max_total_tokens: int,
    embedder: Embedder,
) -> list[B]:
    """The blocks the analysis reads, in reading order (see the module docstring). Raises
    :class:`~openbooktranslation.embeddings.errors.EmbeddingError` when embedding fails."""
    chapters = [blocks for blocks in documents if blocks]
    if not chapters:
        return []
    budget = max(1, min(sample_tokens, max_total_tokens // len(chapters)))
    plan: list[tuple[list[B], list[B], int]] = []
    texts: list[str] = []
    for blocks in chapters:
        opening = _openings(blocks, max(1, budget // 2))
        opened = {block.id for block in opening}
        candidates = _spread(
            [
                block
                for block in blocks
                if block.id not in opened
                and block.kind != "heading"
                and len(_plain(block)) >= MIN_CHARS
            ],
            MAX_CANDIDATES_PER_DOCUMENT,
        )
        used = sum(block.tokens for block in opening)
        plan.append((opening, candidates, max(0, budget - used)))
        texts.extend(_plain(block) for block in (*opening, *candidates))
    unique = [text for text in dict.fromkeys(texts) if text]
    vectors = dict(zip(unique, await embedder.embed(unique), strict=True))
    picked: set[str] = set()
    for opening, candidates, remaining in plan:
        picked.update(block.id for block in opening)
        if not candidates or remaining <= 0:
            continue
        anchors = [vectors[_plain(block)] for block in opening if _plain(block)]
        chosen = _farthest_first(
            candidates, [vectors[_plain(block)] for block in candidates], anchors, remaining
        )
        picked.update(block.id for block in chosen)
    return [block for blocks in chapters for block in blocks if block.id in picked]
