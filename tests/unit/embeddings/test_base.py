"""Vector arithmetic, the fake embedder and the factory (E17)."""

from __future__ import annotations

import math

import pytest

from openbooktranslation.embeddings.base import (
    Embedder,
    batched,
    cosine,
    mean_vector,
    normalize,
    pack,
    unpack,
)
from openbooktranslation.embeddings.errors import (
    EmbeddingError,
    EmbeddingsExtraMissing,
)
from openbooktranslation.embeddings.factory import create_embedder
from openbooktranslation.embeddings.fake import FakeEmbedder
from openbooktranslation.embeddings.ollama import OllamaEmbedder
from openbooktranslation.embeddings.onnx import OnnxEmbedder
from openbooktranslation.pipeline.config import EmbeddingsConfig, PipelineConfig


def test_normalize_gives_unit_length_and_keeps_zero() -> None:
    assert normalize([3.0, 4.0]) == pytest.approx([0.6, 0.8])
    assert normalize([0.0, 0.0]) == [0.0, 0.0]


def test_cosine_of_unit_vectors() -> None:
    assert cosine([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert cosine(normalize([1.0, 1.0]), normalize([1.0, 1.0])) == pytest.approx(1.0)
    with pytest.raises(ValueError, match="different sizes"):
        cosine([1.0], [1.0, 0.0])


def test_mean_vector_is_the_normalized_centroid() -> None:
    assert mean_vector([[1.0, 0.0], [0.0, 1.0]]) == pytest.approx([math.sqrt(0.5), math.sqrt(0.5)])
    with pytest.raises(ValueError, match="no vectors"):
        mean_vector([])


def test_pack_round_trips_as_float32() -> None:
    vector = [0.25, -0.5, 1.0]
    data = pack(vector)
    assert len(data) == 12
    assert unpack(data) == vector


def test_batched_slices_in_order() -> None:
    assert batched([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]
    assert batched([], 3) == []
    with pytest.raises(ValueError, match=">= 1"):
        batched([1], 0)


def test_errors_carry_a_hint() -> None:
    error = EmbeddingError("it broke", hint="Do this.")
    assert str(error) == "it broke Do this."
    assert str(EmbeddingError("plain")) == "plain"
    missing = EmbeddingsExtraMissing("onnxruntime")
    assert missing.extra == "embed"
    # The UI installs the add-on in one click (ADR 0019): the hint points there, not to a command.
    assert "embed add-on" in str(missing)
    assert "uv " not in str(missing)


# ---------------------------------------------------------------- fake


async def test_fake_embedder_is_deterministic_and_unit_length() -> None:
    embedder = FakeEmbedder()
    [first, second] = await embedder.embed(["The fox ran away.", "The fox ran away."])

    assert first == second
    assert math.fsum(value * value for value in first) == pytest.approx(1.0)
    assert (await FakeEmbedder().embed(["The fox ran away."]))[0] == first
    assert isinstance(embedder, Embedder)
    assert embedder.model_id == "fake:256"
    assert embedder.calls == [["The fox ran away.", "The fox ran away."]]


async def test_fake_embedder_scores_shared_words_higher() -> None:
    [source, close, far] = await FakeEmbedder().embed(
        [
            "The old captain sailed the ship across the sea.",
            "[pt-BR] The old ⟦1⟧captain⟦/1⟧ sailed the ship across the sea.",
            "Bread rises slowly overnight in a warm kitchen.",
        ]
    )

    assert cosine(source, close) == pytest.approx(1.0)
    assert cosine(source, far) < 0.5


async def test_fake_embedder_aliases_stand_in_for_translation() -> None:
    embedder = FakeEmbedder(aliases={"gato": "cat", "preto": "black"})
    [english, portuguese] = await embedder.embed(["black cat", "gato preto"])

    assert cosine(english, portuguese) == pytest.approx(1.0)


async def test_fake_embedder_can_fail_and_checks_dimensions() -> None:
    with pytest.raises(EmbeddingError):
        await FakeEmbedder(fail=True).embed(["x"])
    with pytest.raises(ValueError, match="dimensions"):
        FakeEmbedder(dimensions=4)


# ---------------------------------------------------------------- factory


def config(**embeddings: str | None) -> PipelineConfig:
    return PipelineConfig(target_language="pt-BR", embeddings=EmbeddingsConfig(**embeddings))  # type: ignore[arg-type]


def test_factory_builds_each_provider() -> None:
    assert create_embedder(config()) is None
    assert isinstance(create_embedder(config(provider="fake")), FakeEmbedder)

    ollama = create_embedder(config(provider="ollama"))
    assert isinstance(ollama, OllamaEmbedder)
    assert ollama.model_id == "ollama:bge-m3"
    custom = create_embedder(config(provider="ollama", model="qwen3-embedding:0.6b"))
    assert custom is not None
    assert custom.model_id == "ollama:qwen3-embedding:0.6b"

    onnx = create_embedder(config(provider="onnx"), download=False)
    assert isinstance(onnx, OnnxEmbedder)
    assert onnx.model_id == "onnx:paraphrase-multilingual-minilm-l12-v2@e8f8c211"
    e5 = create_embedder(config(provider="onnx", model="multilingual-e5-small"))
    assert e5 is not None
    assert e5.model_id == "onnx:multilingual-e5-small@614241f6"
    assert onnx.download is False
