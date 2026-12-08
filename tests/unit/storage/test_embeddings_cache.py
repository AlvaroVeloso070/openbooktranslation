"""The embeddings cache (E17): repository methods and ``CachedEmbedder``."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from openbooktranslation.embeddings.base import pack, unpack
from openbooktranslation.embeddings.cache import CachedEmbedder
from openbooktranslation.embeddings.errors import EmbeddingError
from openbooktranslation.embeddings.fake import FakeEmbedder
from openbooktranslation.storage.db import latest_version, text_hash
from openbooktranslation.storage.repository import Repository


async def test_vectors_are_stored_per_model(repo: Repository) -> None:
    await repo.save_embeddings("m1", {"h1": pack([1.0, 0.0]), "h2": pack([0.0, 1.0])})
    await repo.save_embeddings("m2", {"h1": pack([0.5, 0.5])})

    found = await repo.embeddings("m1", ["h1", "h3", "h1"])

    assert {key: unpack(value) for key, value in found.items()} == {"h1": [1.0, 0.0]}
    assert unpack((await repo.embeddings("m2", ["h1"]))["h1"]) == [0.5, 0.5]


async def test_saving_again_replaces(repo: Repository) -> None:
    await repo.save_embeddings("m", {"h": pack([1.0])})
    await repo.save_embeddings("m", {"h": pack([2.0])})

    assert unpack((await repo.embeddings("m", ["h"]))["h"]) == [2.0]


async def test_many_hashes_are_looked_up_in_batches(repo: Repository) -> None:
    vectors = {f"h{index}": pack([float(index)]) for index in range(1203)}
    await repo.save_embeddings("m", vectors)

    assert len(await repo.embeddings("m", vectors)) == 1203


def test_the_migration_creates_the_table(repo: Repository) -> None:
    with closing(sqlite3.connect(repo.path)) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        columns = [row[1] for row in conn.execute("PRAGMA table_info(embeddings)")]

    assert version == latest_version() >= 7
    assert columns == ["model", "text_hash", "vector"]


async def test_cached_embedder_embeds_each_text_once(repo: Repository) -> None:
    inner = FakeEmbedder()
    cached = CachedEmbedder(inner, repo)

    first = await cached.embed(["alpha beta", "gamma", "alpha beta"])
    second = await cached.embed(["gamma", "delta"])

    assert inner.calls == [["alpha beta", "gamma"], ["delta"]]
    assert first[0] == first[2]
    assert second[0] == first[1]
    assert cached.model_id == inner.model_id
    stored = await repo.embeddings(inner.model_id, [text_hash("delta") or ""])
    assert unpack(stored[text_hash("delta") or ""]) == second[1]
    assert await cached.embed([]) == []


async def test_cached_vectors_equal_fresh_ones(repo: Repository) -> None:
    fresh = await CachedEmbedder(FakeEmbedder(), repo).embed(["one two three"])
    again = await CachedEmbedder(FakeEmbedder(), repo).embed(["one two three"])

    assert fresh == again


class Broken(FakeEmbedder):
    async def embed(self, texts):  # type: ignore[override]
        return []


async def test_a_short_answer_is_an_error(repo: Repository) -> None:
    with pytest.raises(EmbeddingError, match="0 vectors for 1 texts"):
        await CachedEmbedder(Broken(), repo).embed(["x"])
