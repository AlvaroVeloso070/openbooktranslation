"""Similar passages for the translate context (E17, ``stages.translate.context.similar_blocks``).

The positional context only shows the blocks just before a chunk. A recurring phrase, a
character's way of speaking or a repeated description may have been translated chapters
earlier: :class:`SimilarPassages` finds the already translated blocks (``done`` or ``edited``,
anywhere in the book) whose source is most similar to the chunk's, by embedding.

- Each candidate scores its best similarity to any block of the chunk; the top
  ``similar_blocks`` above the model's similarity floor are kept, in reading order.
- Headings and very short blocks are neither queries nor candidates (they match too easily).
- The chunk's own blocks and the positional context are excluded.
- Texts are normalized for the model and vectors cached in the project
  (:func:`~openbooktranslation.embeddings.cache.project_embedder`): each source is embedded once.
- An embedding failure is logged once and turns the feature off for the rest of the run: the
  translation goes on with the positional context only.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Sequence

from openbooktranslation.embeddings.base import Embedder, cosine
from openbooktranslation.embeddings.cache import project_embedder
from openbooktranslation.embeddings.errors import EmbeddingError
from openbooktranslation.pipeline.config import MeaningCheckConfig
from openbooktranslation.placeholders import strip_placeholders
from openbooktranslation.qa.meaning import resolve_threshold
from openbooktranslation.storage.repository import BlockRecord, Repository

logger = logging.getLogger(__name__)

MIN_CHARS = 20
"""Blocks with fewer plain characters are not compared."""


def _plain(block: BlockRecord) -> str:
    return " ".join(strip_placeholders(block.source).split())


def _comparable(block: BlockRecord) -> bool:
    return block.kind != "heading" and len(_plain(block)) >= MIN_CHARS


class SimilarPassages:
    """Finds already translated blocks similar to a chunk, for one run."""

    def __init__(self, repo: Repository, embedder: Embedder, limit: int) -> None:
        self.repo = repo
        self.embedder = project_embedder(embedder, repo)
        self.limit = limit
        self.disabled = False
        self.min_similarity = resolve_threshold(embedder.model_id, MeaningCheckConfig())

    async def pairs(
        self, blocks: Sequence[BlockRecord], exclude: Collection[str] = ()
    ) -> list[tuple[str, str]]:
        """``(source, translation)`` of the blocks most similar to ``blocks``, in reading
        order; none when there is nothing to compare or embedding fails."""
        if self.disabled or self.limit <= 0:
            return []
        skip = set(exclude) | {block.id for block in blocks}
        queries = [_plain(block) for block in blocks if _comparable(block)]
        candidates = [
            block
            for block in await self.repo.translated_blocks()
            if block.id not in skip and _comparable(block)
        ]
        if not queries or not candidates:
            return []
        try:
            vectors = await self.embedder.embed([*queries, *map(_plain, candidates)])
        except EmbeddingError as exc:
            logger.warning("similar passages are turned off for this run: %s", exc)
            self.disabled = True
            return []
        query_vectors, candidate_vectors = vectors[: len(queries)], vectors[len(queries) :]
        scored = sorted(
            (
                (max(cosine(vector, query) for query in query_vectors), index)
                for index, vector in enumerate(candidate_vectors)
            ),
            reverse=True,
        )
        chosen = sorted(
            index for score, index in scored[: self.limit] if score >= self.min_similarity
        )
        return [(candidates[i].source, candidates[i].translation or "") for i in chosen]
