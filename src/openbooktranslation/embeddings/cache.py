"""``CachedEmbedder``: an embedder whose vectors are kept in the project database (E17).

Texts are keyed by ``(model id, SHA-256 of the text)``, so a sentence is embedded once per
model however many times the QA runs, and a changed translation needs no invalidation: its new
text simply has another hash. Duplicate texts in one call are embedded once.
"""

from __future__ import annotations

from collections.abc import Sequence

from openbooktranslation.embeddings.base import Embedder, Vector, pack, unpack
from openbooktranslation.embeddings.errors import EmbeddingError
from openbooktranslation.embeddings.normalize import NormalizingEmbedder
from openbooktranslation.storage.db import text_hash
from openbooktranslation.storage.repository import Repository


def _hash(text: str) -> str:
    digest = text_hash(text)
    if digest is None:  # pragma: no cover - text_hash only returns None for None
        raise TypeError("text_hash returned None for a string")
    return digest


class CachedEmbedder:
    """``inner`` with a cache in ``repo``."""

    def __init__(self, inner: Embedder, repo: Repository) -> None:
        self.inner = inner
        self.repo = repo

    @property
    def model_id(self) -> str:
        return self.inner.model_id

    async def embed(self, texts: Sequence[str]) -> list[Vector]:
        if not texts:
            return []
        hashes = [_hash(text) for text in texts]
        found = await self.repo.embeddings(self.model_id, hashes)
        stored = {key: unpack(value) for key, value in found.items()}
        missing = {key: text for key, text in zip(hashes, texts, strict=True) if key not in stored}
        if missing:
            vectors = await self.inner.embed(list(missing.values()))
            if len(vectors) != len(missing):
                raise EmbeddingError(
                    f"the embedder returned {len(vectors)} vectors for {len(missing)} texts"
                )
            packed = {key: pack(vector) for key, vector in zip(missing, vectors, strict=True)}
            await self.repo.save_embeddings(self.model_id, packed)
            # Hand out what a later call would read back (float32), so results never depend
            # on whether a text was cached.
            stored.update({key: unpack(value) for key, value in packed.items()})
        return [stored[key] for key in hashes]


def project_embedder(embedder: Embedder, repo: Repository) -> Embedder:
    """``embedder`` as the features use it in a project: texts normalized for the model
    (:mod:`.normalize`), then vectors cached in ``repo``."""
    return NormalizingEmbedder(CachedEmbedder(embedder, repo))
