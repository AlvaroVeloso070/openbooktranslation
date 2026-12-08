"""Multilingual embeddings (E17, ADR 0017).

A model that puts a sentence and its translation close together in one vector space lets the
pipeline compare meaning across languages without an LLM call. Embeddings are optional: the
provider is ``none`` by default, and every feature that uses them goes on without them when
they are off or fail.

- :mod:`.base`: the :class:`Embedder` protocol and vector arithmetic (pure Python);
- :mod:`.fake`: deterministic feature-hashing embeddings (tests, demos);
- :mod:`.ollama`: the user's Ollama (``/api/embed``), no new dependency;
- :mod:`.onnx`: a small model in process on ONNX Runtime (the ``embed`` extra), no PyTorch;
- :mod:`.cache`: vectors kept in the project database by ``(model, text hash)``;
- :mod:`.factory`: the embedder a pipeline configuration asks for.
"""

from openbooktranslation.embeddings.base import Embedder, Vector, cosine, normalize
from openbooktranslation.embeddings.errors import (
    EmbeddingError,
    EmbeddingModelError,
    EmbeddingsExtraMissing,
)

__all__ = [
    "Embedder",
    "EmbeddingError",
    "EmbeddingModelError",
    "EmbeddingsExtraMissing",
    "Vector",
    "cosine",
    "normalize",
]
