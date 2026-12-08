"""The embedder protocol and the vector arithmetic the features share (E17).

An :class:`Embedder` turns texts into unit-length vectors in a space shared by every language
the model knows, so that a sentence and its translation land close to each other. Vectors are
plain ``list[float]``: books are small enough (thousands of blocks, a few hundred dimensions)
for pure Python, and the core stays free of numeric libraries.

Every comparison is symmetric (sentence against sentence, passage against passage), so
providers apply the same prefix to every text; there is no query/document distinction.
"""

from __future__ import annotations

import math
import sys
from array import array
from collections.abc import Sequence
from typing import Protocol, runtime_checkable

Vector = list[float]


@runtime_checkable
class Embedder(Protocol):
    """Embeds texts with one model."""

    @property
    def model_id(self) -> str:
        """Identifies the model *and* how texts are prepared for it (``ollama:bge-m3``).
        Vectors cached under one id are never mixed with another's."""
        ...

    async def embed(self, texts: Sequence[str]) -> list[Vector]:
        """One unit-length vector per text, in order. Raises
        :class:`~openbooktranslation.embeddings.errors.EmbeddingError`."""
        ...


def normalize(vector: Sequence[float]) -> Vector:
    """``vector`` scaled to length 1 (a zero vector stays zero)."""
    norm = math.sqrt(math.fsum(value * value for value in vector))
    if norm == 0.0:
        return [0.0] * len(vector)
    return [value / norm for value in vector]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity of two **unit-length** vectors (their dot product)."""
    if len(a) != len(b):
        raise ValueError(f"vectors of different sizes: {len(a)} and {len(b)}")
    return math.fsum(x * y for x, y in zip(a, b, strict=True))


def mean_vector(vectors: Sequence[Sequence[float]]) -> Vector:
    """The normalized mean of unit-length vectors (the centroid direction)."""
    if not vectors:
        raise ValueError("no vectors to average")
    size = len(vectors[0])
    total = [0.0] * size
    for vector in vectors:
        for index, value in enumerate(vector):
            total[index] += value
    return normalize(total)


def pack(vector: Sequence[float]) -> bytes:
    """``vector`` as little-endian float32 bytes (how the cache stores it)."""
    values = array("f", vector)
    if sys.byteorder == "big":  # pragma: no cover - every supported platform is little-endian
        values.byteswap()
    return values.tobytes()


def unpack(data: bytes) -> Vector:
    """The vector :func:`pack` stored."""
    values = array("f")
    values.frombytes(data)
    if sys.byteorder == "big":  # pragma: no cover - every supported platform is little-endian
        values.byteswap()
    return values.tolist()


def batched[T](items: Sequence[T], size: int) -> list[Sequence[T]]:
    """``items`` in consecutive slices of at most ``size``."""
    if size < 1:
        raise ValueError(f"size must be >= 1, got {size}")
    return [items[start : start + size] for start in range(0, len(items), size)]
