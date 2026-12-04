"""Chunking (pure) and continuity context (against a project database)."""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from openbooktranslation.model import Block, make_block_id
from openbooktranslation.pipeline.chunker import Chunk, build_context, make_chunks
from openbooktranslation.storage.project import ProjectStore
from openbooktranslation.storage.repository import Repository


def block(doc: int, seq: int, tokens: int) -> Block:
    return Block(
        id=make_block_id(doc, seq),
        document_href=f"doc{doc}.xhtml",
        seq=seq,
        locator=f"/p[{seq + 1}]",
        kind="paragraph",
        source=f"text {doc}/{seq}",
        tokens=tokens,
    )


def sizes(chunks: list[Chunk[Block]]) -> list[list[int]]:
    return [[b.tokens for b in chunk.blocks] for chunk in chunks]


def test_packs_blocks_up_to_the_budget() -> None:
    blocks = [block(0, i, t) for i, t in enumerate([40, 50, 10, 60, 100, 1])]
    chunks = make_chunks(blocks, 100)
    assert sizes(chunks) == [[40, 50, 10], [60], [100], [1]]
    assert all(chunk.tokens <= 100 for chunk in chunks)
    assert chunks[0].ids == ["0000-00000", "0000-00001", "0000-00002"]
    assert chunks[0].document_href == "doc0.xhtml"


def test_never_crosses_a_document_boundary() -> None:
    blocks = [block(0, 0, 10), block(0, 1, 10), block(1, 0, 10), block(2, 0, 10)]
    chunks = make_chunks(blocks, 1000)
    assert [chunk.ids for chunk in chunks] == [
        ["0000-00000", "0000-00001"],
        ["0001-00000"],
        ["0002-00000"],
    ]


def test_an_oversized_block_is_alone() -> None:
    blocks = [block(0, 0, 30), block(0, 1, 500), block(0, 2, 30)]
    assert sizes(make_chunks(blocks, 100)) == [[30], [500], [30]]


def test_empty_input_and_bad_budget() -> None:
    assert make_chunks([], 100) == []
    with pytest.raises(ValueError, match="chunk_tokens"):
        make_chunks([block(0, 0, 1)], 0)
    with pytest.raises(ValueError, match="at least one block"):
        Chunk(())


def test_deterministic() -> None:
    blocks = [block(d, s, (d * 7 + s * 13) % 90 + 1) for d in range(3) for s in range(20)]
    assert make_chunks(blocks, 120) == make_chunks(list(blocks), 120)


@st.composite
def books(draw: st.DrawFn) -> list[Block]:
    documents = draw(st.lists(st.lists(st.integers(0, 400), max_size=15), max_size=6))
    return [
        block(doc, seq, tokens)
        for doc, sizes in enumerate(documents)
        for seq, tokens in enumerate(sizes)
    ]


@given(books(), st.integers(1, 500))
def test_every_block_once_in_order_within_budget(blocks: list[Block], budget: int) -> None:
    chunks = make_chunks(blocks, budget)
    flattened = [b for chunk in chunks for b in chunk.blocks]
    assert flattened == blocks
    for chunk in chunks:
        assert len({b.document_href for b in chunk.blocks}) == 1
        if chunk.tokens > budget:
            assert len(chunk.blocks) == 1
    # Greedy packing: the next block never fits into the previous chunk of the same document.
    for previous, current in itertools.pairwise(chunks):
        if previous.document_href == current.document_href:
            assert previous.tokens + current.blocks[0].tokens > budget


# ---------------------------------------------------------------- context

MD = "# One\n\nA1.\n\nA2.\n\nA3.\n\nA4.\n\n# Two\n\nB1.\n\nB2.\n"


@pytest.fixture
async def repo(data_dir: Path, tmp_path: Path) -> Repository:
    source = tmp_path / "book.md"
    source.write_text(MD, encoding="utf-8")
    project = await ProjectStore(data_dir).create_project(source, "pt-BR")
    return project.repo


async def test_context_uses_previous_pairs_of_the_same_document(repo: Repository) -> None:
    job = (await repo.create_job({})).id
    one = await repo.blocks(0)  # heading, A1, A2, A3, A4
    two = await repo.blocks(1)  # heading, B1, B2
    await repo.mark_in_progress([one[0].id, one[1].id, one[2].id, two[0].id], job)
    await repo.save_translations(
        {one[0].id: "Um", one[1].id: "a1", two[0].id: "Dois"}, "f", "m", job
    )
    await repo.mark_failed([one[2].id], "bad")
    await repo.edit_translation(one[3].id, "a3 (edited)")

    chunk = Chunk((one[4],))
    context = await build_context(chunk, repo, previous_blocks=5)
    # A2 failed: excluded. The edited A3 is included. Nothing from document two.
    assert context == [("One", "Um"), ("A1.", "a1"), ("A3.", "a3 (edited)")]
    assert await build_context(chunk, repo, previous_blocks=2) == [
        ("A1.", "a1"),
        ("A3.", "a3 (edited)"),
    ]
    assert await build_context(chunk, repo, previous_blocks=0) == []
    assert await build_context(Chunk((two[1],)), repo, previous_blocks=3) == [("Two", "Dois")]
