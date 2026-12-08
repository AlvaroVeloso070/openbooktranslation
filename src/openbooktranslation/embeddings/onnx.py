"""``OnnxEmbedder``: a small multilingual model run in process on ONNX Runtime (E17).

No PyTorch: the optional ``embed`` extra brings ``onnxruntime``, ``tokenizers`` and ``numpy``
(imported only when the embedder is first used). The model comes from a fixed registry
(:data:`ONNX_MODELS`): each entry pins a Hugging Face revision and the SHA-256 of its two
files, an int8-quantized ONNX graph (about 120 MB) and the tokenizer. They are downloaded once
into the models folder (:func:`models_dir`) and checked before use; a file that does not match
is deleted and refused. Nothing else is sent anywhere, and the Hugging Face client is not used.

Pooling (mean or CLS) and normalization follow each model's sentence-transformers settings.
Inference runs in a worker thread so the event loop stays responsive.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import logging
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx2
import platformdirs

from openbooktranslation.embeddings.base import Vector, batched, normalize
from openbooktranslation.embeddings.errors import EmbeddingModelError, EmbeddingsExtraMissing

logger = logging.getLogger(__name__)

ENV_MODELS_DIR = "OBT_MODELS_DIR"
HF_BASE_URL = "https://huggingface.co"
BATCH_SIZE = 16
DOWNLOAD_CHUNK_BYTES = 1 << 20
DOWNLOAD_TIMEOUT_SECONDS = 60.0
"""Longest silence accepted while a file downloads."""

Pooling = Literal["mean", "cls"]
Progress = Callable[[int, int], None]
"""``progress(bytes done, bytes in all)`` while a model downloads."""


@dataclass(frozen=True)
class ModelFile:
    path: str
    """Path inside the repository at the pinned revision."""
    size: int
    sha256: str


@dataclass(frozen=True)
class OnnxModelSpec:
    name: str
    repo: str
    revision: str
    model: ModelFile
    tokenizer: ModelFile
    pooling: Pooling
    prefix: str
    """Prepended to every text (``query: `` for the E5 models, as their card asks for
    symmetric tasks)."""
    max_tokens: int
    license: str

    @property
    def size(self) -> int:
        return self.model.size + self.tokenizer.size

    def url(self, file: ModelFile) -> str:
        return f"{HF_BASE_URL}/{self.repo}/resolve/{self.revision}/{file.path}"


ONNX_MODELS: dict[str, OnnxModelSpec] = {
    spec.name: spec
    for spec in (
        OnnxModelSpec(
            name="multilingual-e5-small",
            repo="intfloat/multilingual-e5-small",
            revision="614241f622f53c4eeff9890bdc4f31cfecc418b3",
            model=ModelFile(
                "onnx/model_qint8_avx512_vnni.onnx",
                118_346_824,
                "dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88",
            ),
            tokenizer=ModelFile(
                "tokenizer.json",
                17_082_730,
                "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
            ),
            pooling="mean",
            prefix="query: ",
            max_tokens=512,
            license="MIT",
        ),
        OnnxModelSpec(
            name="paraphrase-multilingual-minilm-l12-v2",
            repo="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
            revision="e8f8c211226b894fcb81acc59f3b34ba3efd5f42",
            model=ModelFile(
                "onnx/model_qint8_avx512_vnni.onnx",
                118_412_398,
                "783fea82d71a58179b830a4dbd2d58447e640609e98eedf9ffa12622d375a672",
            ),
            tokenizer=ModelFile(
                "tokenizer.json",
                9_081_518,
                "2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8",
            ),
            pooling="mean",
            prefix="",
            max_tokens=128,
            license="Apache-2.0",
        ),
    )
}
"""Models the in-process provider can run, by name. Hashes and sizes read from the Hugging Face
API at the pinned revisions on 2026-12-08."""

DEFAULT_ONNX_MODEL = "paraphrase-multilingual-minilm-l12-v2"
"""The widest gap between faithful and edited sentences in the E17-0 spike (ADR 0017)."""


def models_dir() -> Path:
    """Where downloaded models live: ``$OBT_MODELS_DIR``, else the per-user cache folder."""
    configured = os.environ.get(ENV_MODELS_DIR)
    if configured:
        return Path(configured)
    return Path(platformdirs.user_cache_dir("openbooktranslation")) / "models"


def get_spec(name: str) -> OnnxModelSpec:
    try:
        return ONNX_MODELS[name]
    except KeyError:
        known = ", ".join(sorted(ONNX_MODELS))
        raise EmbeddingModelError(
            f"Unknown in-process embedding model {name!r}.", hint=f"Use one of: {known}."
        ) from None


def _local(spec: OnnxModelSpec, root: Path, file: ModelFile) -> Path:
    return root / spec.name / Path(file.path).name


def is_downloaded(spec: OnnxModelSpec, root: Path) -> bool:
    """Whether both files are in ``root`` with their expected sizes (the SHA-256 was checked
    when they were written)."""
    return all(
        _local(spec, root, file).is_file() and _local(spec, root, file).stat().st_size == file.size
        for file in (spec.tokenizer, spec.model)
    )


async def download_model(
    spec: OnnxModelSpec,
    root: Path,
    *,
    transport: httpx2.AsyncBaseTransport | None = None,
    progress: Progress | None = None,
) -> None:
    """Download the files of ``spec`` that are missing into ``root``, checking each one's size
    and SHA-256 before it takes its final name. Raises :class:`EmbeddingModelError`."""
    folder = root / spec.name
    folder.mkdir(parents=True, exist_ok=True)
    done = sum(
        file.size
        for file in (spec.tokenizer, spec.model)
        if _local(spec, root, file).is_file()
        and _local(spec, root, file).stat().st_size == file.size
    )
    async with httpx2.AsyncClient(
        transport=transport,
        timeout=httpx2.Timeout(DOWNLOAD_TIMEOUT_SECONDS),
        follow_redirects=True,
    ) as client:
        for file in (spec.tokenizer, spec.model):
            target = _local(spec, root, file)
            if target.is_file() and target.stat().st_size == file.size:
                continue
            done = await _download_file(client, spec, file, target, done, progress)


async def _download_file(
    client: httpx2.AsyncClient,
    spec: OnnxModelSpec,
    file: ModelFile,
    target: Path,
    done: int,
    progress: Progress | None,
) -> int:
    partial = target.with_name(target.name + ".part")
    digest = hashlib.sha256()
    written = 0
    url = spec.url(file)
    logger.info("downloading %s (%d bytes)", url, file.size)
    try:
        async with client.stream("GET", url) as response:
            if response.status_code != 200:
                raise EmbeddingModelError(
                    f"Could not download {file.path} of {spec.repo} ({response.status_code})."
                )
            with partial.open("wb") as handle:
                async for chunk in response.aiter_bytes(DOWNLOAD_CHUNK_BYTES):
                    handle.write(chunk)
                    digest.update(chunk)
                    written += len(chunk)
                    if progress is not None:
                        progress(done + written, spec.size)
    except httpx2.HTTPError as exc:
        partial.unlink(missing_ok=True)
        raise EmbeddingModelError(
            f"Could not download {file.path} of {spec.repo} ({type(exc).__name__})."
        ) from exc
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    if written != file.size or digest.hexdigest() != file.sha256:
        partial.unlink(missing_ok=True)
        raise EmbeddingModelError(
            f"The download of {file.path} of {spec.repo} is not the expected file "
            "(size or SHA-256 differ); it was deleted."
        )
    os.replace(partial, target)
    return done + written


@dataclass(frozen=True)
class Runtime:
    """The modules of the ``embed`` extra (replaced by fakes in tests)."""

    onnxruntime: Any
    tokenizers: Any
    numpy: Any


def load_runtime() -> Runtime:
    """Import the ``embed`` extra; raises :class:`EmbeddingsExtraMissing`."""
    modules: list[Any] = []
    for name in ("onnxruntime", "tokenizers", "numpy"):
        try:
            modules.append(importlib.import_module(name))
        except ImportError:
            raise EmbeddingsExtraMissing(name) from None
    return Runtime(*modules)


def embed_extra_available() -> bool:
    """Whether the ``embed`` extra is installed."""
    try:
        load_runtime()
    except EmbeddingsExtraMissing:
        return False
    return True


def _pool(
    hidden: Sequence[Sequence[Sequence[float]]], masks: Sequence[Sequence[int]], pooling: Pooling
) -> list[Vector]:
    vectors: list[Vector] = []
    for tokens, mask in zip(hidden, masks, strict=True):
        if pooling == "cls":
            vectors.append(normalize(tokens[0]))
            continue
        total = [0.0] * len(tokens[0])
        count = 0
        for token, keep in zip(tokens, mask, strict=False):
            if not keep:
                continue
            count += 1
            for index, value in enumerate(token):
                total[index] += value
        vectors.append(normalize([value / max(count, 1) for value in total]))
    return vectors


class OnnxEmbedder:
    """Embed in process with a registry model (:data:`ONNX_MODELS`)."""

    def __init__(
        self,
        model: str = DEFAULT_ONNX_MODEL,
        *,
        root: Path | None = None,
        download: bool = True,
        transport: httpx2.AsyncBaseTransport | None = None,
        runtime_loader: Callable[[], Runtime] = load_runtime,
        batch_size: int = BATCH_SIZE,
    ) -> None:
        self.spec = get_spec(model)
        self.root = models_dir() if root is None else root
        self.download = download
        """Download the model when it is missing (else refuse with a hint)."""
        self.batch_size = batch_size
        self._transport = transport
        self._runtime_loader = runtime_loader
        self._lock = asyncio.Lock()
        self._loaded: tuple[Runtime, Any, Any, int] | None = None

    @property
    def model_id(self) -> str:
        return f"onnx:{self.spec.name}@{self.spec.revision[:8]}"

    async def embed(self, texts: Sequence[str]) -> list[Vector]:
        if not texts:
            return []
        loaded = await self._ensure_loaded()
        return await asyncio.to_thread(self._run, loaded, list(texts))

    async def _ensure_loaded(self) -> tuple[Runtime, Any, Any, int]:
        async with self._lock:
            if self._loaded is None:
                # Check the extra first: no point downloading a model nothing can run.
                runtime = self._runtime_loader()
                if not is_downloaded(self.spec, self.root):
                    if not self.download:
                        raise EmbeddingModelError(
                            f"The embedding model {self.spec.name!r} is not downloaded.",
                            hint="Download it from the settings, or with `obt embeddings pull`.",
                        )
                    await download_model(self.spec, self.root, transport=self._transport)
                self._loaded = await asyncio.to_thread(self._load, runtime)
            return self._loaded

    def _load(self, runtime: Runtime) -> tuple[Runtime, Any, Any, int]:
        tokenizer = runtime.tokenizers.Tokenizer.from_file(
            str(_local(self.spec, self.root, self.spec.tokenizer))
        )
        tokenizer.no_padding()
        tokenizer.enable_truncation(max_length=self.spec.max_tokens)
        pad_id = tokenizer.token_to_id("<pad>")
        session = runtime.onnxruntime.InferenceSession(
            str(_local(self.spec, self.root, self.spec.model)),
            providers=["CPUExecutionProvider"],
        )
        return runtime, tokenizer, session, 0 if pad_id is None else int(pad_id)

    def _run(self, loaded: tuple[Runtime, Any, Any, int], texts: list[str]) -> list[Vector]:
        runtime, tokenizer, session, pad_id = loaded
        np = runtime.numpy
        names = [str(item.name) for item in session.get_inputs()]
        vectors: list[Vector] = []
        for batch in batched(texts, self.batch_size):
            encodings = tokenizer.encode_batch([self.spec.prefix + text for text in batch])
            width = max(len(encoding.ids) for encoding in encodings)
            ids = [list(e.ids) + [pad_id] * (width - len(e.ids)) for e in encodings]
            masks = [[1] * len(e.ids) + [0] * (width - len(e.ids)) for e in encodings]
            values = {
                "input_ids": ids,
                "attention_mask": masks,
                "token_type_ids": [[0] * width for _ in encodings],
            }
            unknown = [name for name in names if name not in values]
            if unknown:
                raise EmbeddingModelError(
                    f"The model {self.spec.name!r} expects unknown inputs: {', '.join(unknown)}."
                )
            feeds = {name: np.array(values[name], dtype=np.int64) for name in names}
            hidden = session.run(None, feeds)[0]
            rows = hidden.tolist() if hasattr(hidden, "tolist") else hidden
            vectors.extend(_pool(rows, masks, self.spec.pooling))
        return vectors
