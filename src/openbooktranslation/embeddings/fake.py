"""``FakeEmbedder``: deterministic, offline embeddings for tests and demos (E17).

Each word is hashed into a few signed dimensions and the counts are normalized (feature
hashing), so texts that share words are similar and texts that share none are close to
orthogonal. ``aliases`` maps words of one language to another (``{"gato": "cat"}``) to stand
in for a multilingual model; the fake engine's ``[pt-BR] `` prefix keeps the source's words.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence

from openbooktranslation.embeddings.base import Vector, normalize
from openbooktranslation.embeddings.errors import EmbeddingError

DEFAULT_DIMENSIONS = 256
_WORD = re.compile(r"\w+")
# Placeholders and the fake engine's language prefix are not words of the text.
_IGNORED = re.compile(r"⟦[^⟧]*⟧|^\[[A-Za-z-]+\]\s*")


class FakeEmbedder:
    """Feature-hashing embeddings; ``fail`` makes every call raise (to test fallbacks)."""

    def __init__(
        self,
        *,
        dimensions: int = DEFAULT_DIMENSIONS,
        aliases: Mapping[str, str] | None = None,
        fail: bool = False,
    ) -> None:
        if dimensions < 8:
            raise ValueError("dimensions must be >= 8")
        self.dimensions = dimensions
        self.aliases = {key.casefold(): value.casefold() for key, value in (aliases or {}).items()}
        self.fail = fail
        self.calls: list[list[str]] = []
        """The texts of every call, in order (for tests)."""

    @property
    def model_id(self) -> str:
        return f"fake:{self.dimensions}"

    async def embed(self, texts: Sequence[str]) -> list[Vector]:
        self.calls.append(list(texts))
        if self.fail:
            raise EmbeddingError("the fake embedder was told to fail")
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> Vector:
        values = [0.0] * self.dimensions
        for match in _WORD.finditer(_IGNORED.sub(" ", text).casefold()):
            word = self.aliases.get(match[0], match[0])
            digest = hashlib.blake2b(word.encode("utf-8"), digest_size=8).digest()
            for offset in (0, 4):
                index = int.from_bytes(digest[offset : offset + 3], "little") % self.dimensions
                values[index] += 1.0 if digest[offset + 3] & 1 else -1.0
        return normalize(values)
