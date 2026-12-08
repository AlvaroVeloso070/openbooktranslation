"""``OllamaEmbedder`` against a mocked transport (no socket is opened)."""

from __future__ import annotations

import json
from typing import Any

import httpx2
import pytest

from openbooktranslation.embeddings.errors import EmbeddingError, EmbeddingModelError
from openbooktranslation.embeddings.ollama import MODEL_PREFIXES, START_HINT, OllamaEmbedder


class Server:
    """Answers ``/api/embed`` with ``answer(body)`` and records the request bodies."""

    def __init__(self, answer: Any = None) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.urls: list[str] = []
        self.answer = answer or self.vectors

    @staticmethod
    def vectors(body: dict[str, Any]) -> httpx2.Response:
        return httpx2.Response(
            200, json={"embeddings": [[float(len(text)), 0.0] for text in body["input"]]}
        )

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        self.bodies.append(body)
        self.urls.append(str(request.url))
        return self.answer(body)

    @property
    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self.handle)


async def test_texts_are_sent_in_batches_and_normalized() -> None:
    server = Server()
    embedder = OllamaEmbedder("bge-m3", env={}, transport=server.transport, batch_size=2)

    vectors = await embedder.embed(["a", "bb", "ccc"])

    assert vectors == [[1.0, 0.0], [1.0, 0.0], [1.0, 0.0]]
    assert server.bodies == [
        {"model": "bge-m3", "input": ["a", "bb"], "truncate": True},
        {"model": "bge-m3", "input": ["ccc"], "truncate": True},
    ]
    assert server.urls[0] == "http://127.0.0.1:11434/api/embed"
    assert embedder.model_id == "ollama:bge-m3"


async def test_no_texts_no_request() -> None:
    server = Server()
    assert await OllamaEmbedder(env={}, transport=server.transport).embed([]) == []
    assert server.bodies == []


async def test_ollama_host_and_model_prefixes_apply() -> None:
    server = Server()
    embedder = OllamaEmbedder(
        "qwen3-embedding:0.6b", env={"OLLAMA_HOST": "10.0.0.5:9999"}, transport=server.transport
    )

    await embedder.embed(["hello"])

    assert server.urls == ["http://10.0.0.5:9999/api/embed"]
    assert server.bodies[0]["input"] == [MODEL_PREFIXES["qwen3-embedding"] + "hello"]


def test_a_model_is_required() -> None:
    with pytest.raises(ValueError, match="model"):
        OllamaEmbedder("  ")


async def test_missing_model_says_how_to_pull_it() -> None:
    server = Server(lambda body: httpx2.Response(404, json={"error": "model not found"}))

    with pytest.raises(EmbeddingModelError) as caught:
        await OllamaEmbedder("bge-m3", env={}, transport=server.transport).embed(["x"])

    assert "model not found" in caught.value.message
    assert caught.value.hint == "Run `ollama pull bge-m3`."


@pytest.mark.parametrize(
    ("response", "detail"),
    [
        (httpx2.Response(500, json={"error": "out of memory"}), "out of memory"),
        (httpx2.Response(500, text="plain failure"), "plain failure"),
        (httpx2.Response(400, json={"other": 1}), '{"other"'),
    ],
)
async def test_other_statuses_raise(response: httpx2.Response, detail: str) -> None:
    server = Server(lambda body: response)

    with pytest.raises(EmbeddingError, match="could not embed") as caught:
        await OllamaEmbedder(env={}, transport=server.transport).embed(["x"])

    assert detail in caught.value.message


@pytest.mark.parametrize(
    "payload",
    [
        {"embeddings": [[1.0]]},  # one vector for two texts
        {"embeddings": [[1.0], []]},
        {"embeddings": [[1.0], ["a"]]},
        {"vectors": []},
        [1, 2],
    ],
)
async def test_unexpected_shapes_raise(payload: Any) -> None:
    server = Server(lambda body: httpx2.Response(200, json=payload))

    with pytest.raises(EmbeddingError, match="unexpected"):
        await OllamaEmbedder(env={}, transport=server.transport).embed(["x", "y"])


async def test_non_json_answer_raises() -> None:
    server = Server(lambda body: httpx2.Response(200, text="not json"))

    with pytest.raises(EmbeddingError, match="unexpected"):
        await OllamaEmbedder(env={}, transport=server.transport).embed(["x"])


async def test_unreachable_ollama_has_a_hint() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused", request=request)

    embedder = OllamaEmbedder(env={}, transport=httpx2.MockTransport(refuse))

    with pytest.raises(EmbeddingError, match="Could not reach Ollama") as caught:
        await embedder.embed(["x"])

    assert caught.value.hint == START_HINT


async def test_timeout_is_reported() -> None:
    def slow(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow", request=request)

    embedder = OllamaEmbedder(env={}, transport=httpx2.MockTransport(slow))

    with pytest.raises(EmbeddingError, match="did not answer"):
        await embedder.embed(["x"])
