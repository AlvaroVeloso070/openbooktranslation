"""``OllamaEmbedder``: embeddings from the user's own Ollama (E17).

``POST /api/embed`` with ``{"model", "input": [texts], "truncate": true}`` answers
``{"embeddings": [[...], ...]}``. The URL comes from ``OLLAMA_HOST`` exactly as for the Ollama
engine, and environment proxies are ignored (``trust_env=False``): book text sent to a local
Ollama never goes through a proxy. No Python dependency is needed beyond the core.

Unlike a translation, an embedding never starts Ollama: the features that use it are optional,
so an Ollama that is not running only turns them off (with a hint in the log).

Docs: https://docs.ollama.com/api/embed, checked 2026-12-08.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping, Sequence
from typing import Any, cast

import httpx2

from openbooktranslation.embeddings.base import Vector, batched, normalize
from openbooktranslation.embeddings.errors import EmbeddingError, EmbeddingModelError
from openbooktranslation.engines.ollama import ollama_base_url

logger = logging.getLogger(__name__)

DEFAULT_OLLAMA_MODEL = "bge-m3"
"""BAAI's bge-m3 (MIT, about 1.2 GB, 100+ languages, 8K tokens): strong at matching a sentence
to its translation and at finding similar passages."""
SUGGESTED_OLLAMA_MODELS = (
    DEFAULT_OLLAMA_MODEL,
    "qwen3-embedding:0.6b",
    "snowflake-arctic-embed2",
    "granite-embedding:278m",
)
"""Multilingual embedding models with open licences that Ollama serves (ADR 0017), offered in
the settings; any other model name works too."""
BATCH_SIZE = 32
"""Texts per request: small enough to keep each request short, large enough to be efficient."""
TIMEOUT_SECONDS = 300.0
"""The first request loads the model, which can take a while on a slow disk."""
CONNECT_TIMEOUT_SECONDS = 10.0
START_HINT = "Start Ollama (the app, or `ollama serve`), or turn embeddings off."

MODEL_PREFIXES: dict[str, str] = {
    # Qwen3-Embedding expects an instruction before each query; the comparisons here are
    # symmetric, so every text gets the same one.
    "qwen3-embedding": "Instruct: Retrieve text with the same meaning\nQuery: ",
}
"""Text prepended to every input, by model family (the part of the name before ``:``)."""


def _prefix(model: str) -> str:
    return MODEL_PREFIXES.get(model.split(":", 1)[0], "")


def _error_text(response: httpx2.Response) -> str:
    try:
        data: Any = response.json()
    except ValueError:
        return response.text[:300] or response.reason_phrase
    if isinstance(data, dict):
        error = cast(dict[str, Any], data).get("error")
        if isinstance(error, str):
            return error[:300]
    return response.text[:300]


def _vectors(data: Any, expected: int) -> list[Vector]:
    embeddings = cast(dict[str, Any], data).get("embeddings") if isinstance(data, dict) else None
    if not isinstance(embeddings, list) or len(cast(list[Any], embeddings)) != expected:
        raise EmbeddingError("Ollama sent an unexpected embedding response.")
    vectors: list[Vector] = []
    for item in cast(list[Any], embeddings):
        if not isinstance(item, list) or not item:
            raise EmbeddingError("Ollama sent an unexpected embedding response.")
        values = cast(list[Any], item)
        if not all(isinstance(value, (int, float)) for value in values):
            raise EmbeddingError("Ollama sent an unexpected embedding response.")
        vectors.append(normalize([float(value) for value in values]))
    return vectors


class OllamaEmbedder:
    """Embed with a model served by Ollama (``ollama pull bge-m3`` installs the default)."""

    def __init__(
        self,
        model: str = DEFAULT_OLLAMA_MODEL,
        *,
        host: str | None = None,
        env: Mapping[str, str] | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
        batch_size: int = BATCH_SIZE,
    ) -> None:
        if not model.strip():
            raise ValueError("an Ollama embedding model is needed")
        environ = os.environ if env is None else env
        self.model = model.strip()
        self.base_url = ollama_base_url(host if host is not None else environ.get("OLLAMA_HOST"))
        self.batch_size = batch_size
        self._transport = transport
        self._prefix = _prefix(self.model)

    @property
    def model_id(self) -> str:
        return f"ollama:{self.model}"

    async def embed(self, texts: Sequence[str]) -> list[Vector]:
        if not texts:
            return []
        vectors: list[Vector] = []
        async with httpx2.AsyncClient(
            base_url=self.base_url,
            transport=self._transport,
            timeout=httpx2.Timeout(TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS),
            trust_env=False,
        ) as client:
            for batch in batched(texts, self.batch_size):
                vectors.extend(await self._embed_batch(client, batch))
        return vectors

    async def _embed_batch(self, client: httpx2.AsyncClient, texts: Sequence[str]) -> list[Vector]:
        body = {
            "model": self.model,
            "input": [self._prefix + text for text in texts],
            "truncate": True,
        }
        try:
            response = await client.post("/api/embed", json=body)
        except httpx2.TimeoutException as exc:
            raise EmbeddingError(
                f"Ollama did not answer within {TIMEOUT_SECONDS:g} s ({type(exc).__name__})."
            ) from exc
        except httpx2.TransportError as exc:
            raise EmbeddingError(
                f"Could not reach Ollama at {self.base_url} ({type(exc).__name__}).",
                hint=START_HINT,
            ) from exc
        if response.status_code == 404:
            raise EmbeddingModelError(
                f"Ollama has no model {self.model!r} ({_error_text(response)}).",
                hint=f"Run `ollama pull {self.model}`.",
            )
        if response.status_code != 200:
            raise EmbeddingError(
                f"Ollama could not embed ({response.status_code}): {_error_text(response)}"
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise EmbeddingError("Ollama sent an unexpected embedding response.") from exc
        return _vectors(data, len(texts))
