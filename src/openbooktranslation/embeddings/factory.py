"""Build the embedder a pipeline configuration asks for (E17)."""

from __future__ import annotations

from openbooktranslation.embeddings.base import Embedder
from openbooktranslation.embeddings.fake import FakeEmbedder
from openbooktranslation.embeddings.ollama import DEFAULT_OLLAMA_MODEL, OllamaEmbedder
from openbooktranslation.embeddings.onnx import DEFAULT_ONNX_MODEL, OnnxEmbedder
from openbooktranslation.pipeline.config import PipelineConfig


def create_embedder(config: PipelineConfig, *, download: bool = True) -> Embedder | None:
    """The embedder of ``config.embeddings``, or ``None`` when embeddings are off.

    ``download=False`` makes the in-process provider refuse (instead of fetch) a model that is
    not downloaded yet: for quick requests that must not wait for a download.

    Nothing is loaded or downloaded here: providers do that on their first call, so building
    one is cheap and never fails for a missing extra or model (their errors surface where the
    embeddings are used, which then go on without them).
    """
    settings = config.embeddings
    match settings.provider:
        case "none":
            return None
        case "ollama":
            return OllamaEmbedder(settings.model or DEFAULT_OLLAMA_MODEL)
        case "onnx":
            return OnnxEmbedder(settings.model or DEFAULT_ONNX_MODEL, download=download)
        case "fake":
            return FakeEmbedder()
