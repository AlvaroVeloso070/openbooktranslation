"""Diverse sampling for the analysis (E17), with the fake embedder."""

from __future__ import annotations

from openbooktranslation.embeddings.fake import FakeEmbedder
from openbooktranslation.model import Block, BlockKind, make_block_id
from openbooktranslation.pipeline.sampling import (
    MAX_CANDIDATES_PER_DOCUMENT,
    MIN_CHARS,
    diverse_sample,
)

SEA = "The captain and the crew sailed the old ship across the cold northern sea for days."
SEA_AGAIN = "The captain and the crew sailed the old ship across the cold northern sea for weeks."
CASTLE = "Lady Morwen waited in the castle tower, watching the road from the eastern hills."
MARKET = "In the crowded market of Valdor, merchants sold spices, silk and silver lamps all day."


def block(doc: int, seq: int, text: str, tokens: int = 100, kind: BlockKind = "paragraph"):
    return Block(
        id=make_block_id(doc, seq),
        document_href=f"d{doc}.xhtml",
        seq=seq,
        locator=f"/p[{seq + 1}]",
        kind=kind,
        source=text,
        tokens=tokens,
    )


def ids(blocks: list[Block]) -> list[str]:
    return [b.id for b in blocks]


async def test_half_the_budget_goes_to_the_least_similar_passages() -> None:
    doc = [
        block(0, 0, "Chapter One", tokens=5, kind="heading"),
        block(0, 1, SEA),
        block(0, 2, SEA_AGAIN),
        block(0, 3, CASTLE),
        block(0, 4, SEA_AGAIN + " Again."),
        block(0, 5, MARKET),
    ]

    picked = await diverse_sample(
        [doc], sample_tokens=400, max_total_tokens=10_000, embedder=FakeEmbedder()
    )

    # Opening (up to 200 tokens): the heading and the first paragraph (105). Then, with the
    # other 295: the castle and the market (unlike the sea), not more sailing; 95 tokens are
    # left, which no candidate fits. Reading order is kept.
    assert ids(picked) == ["0000-00000", "0000-00001", "0000-00003", "0000-00005"]


async def test_headings_stay_and_short_blocks_are_not_candidates() -> None:
    doc = [
        block(0, 0, SEA),
        block(0, 1, "Part two", tokens=3, kind="heading"),
        block(0, 2, "Short line."),
        block(0, 3, CASTLE),
    ]

    picked = await diverse_sample(
        [doc], sample_tokens=300, max_total_tokens=10_000, embedder=FakeEmbedder()
    )

    assert ids(picked) == ["0000-00000", "0000-00001", "0000-00003"]
    assert len("Short line.") < MIN_CHARS


async def test_the_total_budget_is_shared_and_respected() -> None:
    documents = [
        [block(doc, seq, f"{text} ({doc})") for seq, text in enumerate([SEA, CASTLE, MARKET])]
        for doc in range(3)
    ]

    picked = await diverse_sample(
        documents, sample_tokens=10_000, max_total_tokens=600, embedder=FakeEmbedder()
    )

    # 200 tokens per chapter: the opening paragraph, then one more.
    assert sum(b.tokens for b in picked) <= 600
    assert [b.id[:4] for b in picked] == ["0000", "0000", "0001", "0001", "0002", "0002"]


async def test_it_is_deterministic_and_handles_empty_books() -> None:
    doc = [block(0, seq, f"{text} {seq}") for seq, text in enumerate([SEA, CASTLE, MARKET] * 3)]

    first = await diverse_sample(
        [doc], sample_tokens=500, max_total_tokens=10_000, embedder=FakeEmbedder()
    )
    second = await diverse_sample(
        [doc], sample_tokens=500, max_total_tokens=10_000, embedder=FakeEmbedder()
    )

    assert ids(first) == ids(second)
    assert (
        await diverse_sample(
            [[], []], sample_tokens=500, max_total_tokens=1000, embedder=FakeEmbedder()
        )
        == []
    )


async def test_long_chapters_are_thinned_before_comparing() -> None:
    doc = [block(0, seq, f"{SEA} Number {seq} of many.", tokens=1) for seq in range(500)]
    embedder = FakeEmbedder()

    await diverse_sample([doc], sample_tokens=2, max_total_tokens=10_000, embedder=embedder)

    [texts] = embedder.calls
    assert len(texts) == 1 + MAX_CANDIDATES_PER_DOCUMENT  # the opening and the candidates
