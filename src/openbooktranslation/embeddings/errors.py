"""Errors raised by embedding providers (E17).

The features that use embeddings (the ``meaning`` QA check, similar passages, diversity
sampling) are optional: callers catch :class:`EmbeddingError`, log it and carry on without them.
"""

from __future__ import annotations


class EmbeddingError(Exception):
    """An embedding provider could not embed the texts."""

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        """What the user can do about it."""

    def __str__(self) -> str:
        return self.message if self.hint is None else f"{self.message} {self.hint}"


class EmbeddingsExtraMissing(EmbeddingError):
    """The in-process provider needs the optional ``embed`` extra."""

    def __init__(self, module: str) -> None:
        super().__init__(
            f"The in-process embedding model needs {module!r}, which is not installed.",
            hint=(
                "Install the embed add-on in Settings → Quality (one click), "
                "or use Ollama for embeddings."
            ),
        )
        self.extra = "embed"


class EmbeddingModelError(EmbeddingError):
    """The model is unknown, missing, or its download failed or was corrupt."""
