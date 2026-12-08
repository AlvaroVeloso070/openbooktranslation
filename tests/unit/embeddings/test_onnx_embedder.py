"""``OnnxEmbedder``: download and checks, pooling, prefixes and the missing extra, with a fake
runtime (ONNX Runtime, tokenizers and numpy are not needed) and a mocked transport."""

from __future__ import annotations

import hashlib
import importlib
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, ClassVar

import httpx2
import pytest

from openbooktranslation.embeddings import onnx
from openbooktranslation.embeddings.errors import EmbeddingModelError, EmbeddingsExtraMissing
from openbooktranslation.embeddings.onnx import (
    ONNX_MODELS,
    ModelFile,
    OnnxEmbedder,
    OnnxModelSpec,
    Runtime,
    download_model,
    embed_extra_available,
    get_spec,
    is_downloaded,
    load_runtime,
    models_dir,
)

MODEL_BYTES = b"fake onnx graph" * 10
TOKENIZER_BYTES = b'{"fake": "tokenizer"}'


def file_for(path: str, content: bytes) -> ModelFile:
    return ModelFile(path, len(content), hashlib.sha256(content).hexdigest())


SPEC = OnnxModelSpec(
    name="tiny",
    repo="someone/tiny",
    revision="0123456789abcdef",
    model=file_for("onnx/model.onnx", MODEL_BYTES),
    tokenizer=file_for("tokenizer.json", TOKENIZER_BYTES),
    pooling="mean",
    prefix="query: ",
    max_tokens=8,
    license="MIT",
)


@pytest.fixture(autouse=True)
def tiny_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(ONNX_MODELS, "tiny", SPEC)
    monkeypatch.setitem(ONNX_MODELS, "tiny-cls", replace(SPEC, name="tiny-cls", pooling="cls"))


class Hub:
    """Serves the model files; ``overrides`` replace a file's bytes or status."""

    def __init__(self, overrides: dict[str, httpx2.Response] | None = None) -> None:
        self.requests: list[str] = []
        self.overrides = overrides or {}

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        self.requests.append(url)
        name = url.rsplit("/", 1)[-1]
        if name in self.overrides:
            return self.overrides[name]
        return httpx2.Response(200, content={"model.onnx": MODEL_BYTES}.get(name, TOKENIZER_BYTES))

    @property
    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self.handle)


# ---------------------------------------------------------------- fake runtime


@dataclass
class Encoding:
    ids: list[int]


class FakeTokenizer:
    loaded: ClassVar[list[str]] = []

    def __init__(self) -> None:
        self.max_length = 0
        self.padding = True

    @classmethod
    def from_file(cls, path: str) -> FakeTokenizer:
        cls.loaded.append(path)
        return cls()

    def no_padding(self) -> None:
        self.padding = False

    def enable_truncation(self, max_length: int) -> None:
        self.max_length = max_length

    def token_to_id(self, token: str) -> int | None:
        return 7 if token == "<pad>" else None  # noqa: S105 - a token, not a password

    def encode_batch(self, texts: Sequence[str]) -> list[Encoding]:
        """One token per word, whose id is the word's length."""
        return [Encoding([len(word) for word in text.split()][: self.max_length]) for text in texts]


@dataclass
class Input:
    name: str


class FakeSession:
    feeds: ClassVar[list[dict[str, Any]]] = []

    def __init__(self, path: str, providers: list[str]) -> None:
        assert providers == ["CPUExecutionProvider"]
        self.path = path

    def get_inputs(self) -> list[Input]:
        return [Input("input_ids"), Input("attention_mask"), Input("token_type_ids")]

    def run(self, outputs: None, feeds: dict[str, Any]) -> list[Any]:
        FakeSession.feeds.append(feeds)
        # Each token's hidden state: [id, 1.0, 0.0].
        return [[[[float(token), 1.0, 0.0] for token in row] for row in feeds["input_ids"]]]


class FakeNumpy:
    int64 = "int64"

    @staticmethod
    def array(data: Any, dtype: Any = None) -> Any:
        assert dtype == "int64"
        return data


class Module:
    def __init__(self, **attributes: Any) -> None:
        self.__dict__.update(attributes)


def fake_runtime() -> Runtime:
    return Runtime(
        onnxruntime=Module(InferenceSession=FakeSession),
        tokenizers=Module(Tokenizer=FakeTokenizer),
        numpy=FakeNumpy,
    )


def embedder(tmp_path: Path, hub: Hub | None = None, **options: Any) -> OnnxEmbedder:
    options.setdefault("model", "tiny")
    return OnnxEmbedder(
        root=tmp_path,
        transport=(hub or Hub()).transport,
        runtime_loader=fake_runtime,
        **options,
    )


def unit(*values: float) -> list[float]:
    norm = math.sqrt(sum(value * value for value in values))
    return [value / norm for value in values]


# ---------------------------------------------------------------- tests


async def test_first_use_downloads_checks_and_embeds(tmp_path: Path) -> None:
    hub = Hub()
    FakeSession.feeds.clear()
    model = embedder(tmp_path, hub, batch_size=2)

    vectors = await model.embed(["aa bbbb", "ccc", "d"])

    assert hub.requests == [
        "https://huggingface.co/someone/tiny/resolve/0123456789abcdef/tokenizer.json",
        "https://huggingface.co/someone/tiny/resolve/0123456789abcdef/onnx/model.onnx",
    ]
    assert (tmp_path / "tiny" / "model.onnx").read_bytes() == MODEL_BYTES
    assert is_downloaded(SPEC, tmp_path)
    # "query: " is a word of length 6 before each text; padding (id 7) is masked out.
    assert vectors[0] == pytest.approx(unit(4.0, 1.0, 0.0))  # mean of 6, 2, 4
    assert vectors[1] == pytest.approx(unit(4.5, 1.0, 0.0))  # mean of 6, 3
    assert vectors[2] == pytest.approx(unit(3.5, 1.0, 0.0))  # mean of 6, 1
    first = FakeSession.feeds[0]
    assert first["input_ids"] == [[6, 2, 4], [6, 3, 7]]
    assert first["attention_mask"] == [[1, 1, 1], [1, 1, 0]]
    assert first["token_type_ids"] == [[0, 0, 0], [0, 0, 0]]
    assert model.model_id == "onnx:tiny@01234567"

    await model.embed(["again"])
    assert len(hub.requests) == 2  # loaded once


async def test_cls_pooling_and_truncation(tmp_path: Path) -> None:
    vectors = await embedder(tmp_path, model="tiny-cls").embed(["a b c d e f g h i j k"])

    assert vectors == [pytest.approx(unit(6.0, 1.0, 0.0))]  # the first token ("query:")


async def test_no_texts_loads_nothing(tmp_path: Path) -> None:
    hub = Hub()
    assert await embedder(tmp_path, hub).embed([]) == []
    assert hub.requests == []


async def test_files_already_there_are_not_downloaded_again(tmp_path: Path) -> None:
    await download_model(SPEC, tmp_path, transport=Hub().transport)
    hub = Hub()

    await embedder(tmp_path, hub).embed(["x"])

    assert hub.requests == []


async def test_progress_is_reported(tmp_path: Path) -> None:
    seen: list[tuple[int, int]] = []

    await download_model(
        SPEC, tmp_path, transport=Hub().transport, progress=lambda *p: seen.append(p)
    )

    assert seen[-1] == (SPEC.size, SPEC.size)
    assert all(total == SPEC.size for _, total in seen)


async def test_a_corrupt_download_is_deleted_and_refused(tmp_path: Path) -> None:
    hub = Hub({"model.onnx": httpx2.Response(200, content=b"x" * len(MODEL_BYTES))})

    with pytest.raises(EmbeddingModelError, match="not the expected file"):
        await embedder(tmp_path, hub).embed(["x"])

    assert not (tmp_path / "tiny" / "model.onnx").exists()
    assert not (tmp_path / "tiny" / "model.onnx.part").exists()
    assert (tmp_path / "tiny" / "tokenizer.json").exists()  # good files are kept


async def test_http_errors_are_reported(tmp_path: Path) -> None:
    hub = Hub({"tokenizer.json": httpx2.Response(404)})

    with pytest.raises(EmbeddingModelError, match=r"Could not download tokenizer.json.*404"):
        await embedder(tmp_path, hub).embed(["x"])


async def test_transport_errors_are_reported(tmp_path: Path) -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("offline", request=request)

    model = OnnxEmbedder(
        "tiny",
        root=tmp_path,
        transport=httpx2.MockTransport(refuse),
        runtime_loader=fake_runtime,
    )

    with pytest.raises(EmbeddingModelError, match="ConnectError"):
        await model.embed(["x"])
    assert list((tmp_path / "tiny").iterdir()) == []


async def test_without_download_a_missing_model_is_refused(tmp_path: Path) -> None:
    hub = Hub()

    with pytest.raises(EmbeddingModelError, match="not downloaded") as caught:
        await embedder(tmp_path, hub, download=False).embed(["x"])

    assert caught.value.hint is not None
    assert hub.requests == []


async def test_the_missing_extra_is_reported_before_any_download(tmp_path: Path) -> None:
    def missing() -> Runtime:
        raise EmbeddingsExtraMissing("onnxruntime")

    hub = Hub()
    model = OnnxEmbedder("tiny", root=tmp_path, transport=hub.transport, runtime_loader=missing)

    with pytest.raises(EmbeddingsExtraMissing):
        await model.embed(["x"])
    assert hub.requests == []


def test_load_runtime_imports_the_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    imported: list[str] = []

    def fake_import(name: str) -> object:
        imported.append(name)
        return Module(name=name)

    monkeypatch.setattr(importlib, "import_module", fake_import)

    runtime = load_runtime()

    assert imported == ["onnxruntime", "tokenizers", "numpy"]
    assert runtime.numpy.name == "numpy"
    assert embed_extra_available()


def test_load_runtime_names_the_missing_module(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_import(name: str) -> object:
        if name == "tokenizers":
            raise ImportError(name)
        return Module()

    monkeypatch.setattr(importlib, "import_module", fake_import)

    with pytest.raises(EmbeddingsExtraMissing, match="tokenizers"):
        load_runtime()
    assert not embed_extra_available()


def test_unknown_models_are_refused() -> None:
    with pytest.raises(EmbeddingModelError, match="Unknown") as caught:
        get_spec("nope")
    assert "multilingual-e5-small" in (caught.value.hint or "")


def test_models_dir_honours_the_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(onnx.ENV_MODELS_DIR, str(tmp_path))
    assert models_dir() == tmp_path
    monkeypatch.delenv(onnx.ENV_MODELS_DIR)
    assert models_dir().name == "models"


def test_the_registry_pins_revisions_and_hashes() -> None:
    for spec in ONNX_MODELS.values():
        if spec.name.startswith("tiny"):
            continue
        assert len(spec.revision) == 40
        for file in (spec.model, spec.tokenizer):
            assert len(file.sha256) == 64
            assert file.size > 0
        assert spec.url(spec.model).startswith(f"https://huggingface.co/{spec.repo}/resolve/")


class OddSession(FakeSession):
    def get_inputs(self) -> list[Input]:
        return [Input("input_ids"), Input("pixel_values")]


async def test_a_model_with_unknown_inputs_is_refused(tmp_path: Path) -> None:
    def runtime() -> Runtime:
        return replace(fake_runtime(), onnxruntime=Module(InferenceSession=OddSession))

    model = OnnxEmbedder("tiny", root=tmp_path, transport=Hub().transport, runtime_loader=runtime)

    with pytest.raises(EmbeddingModelError, match="pixel_values"):
        await model.embed(["x"])
