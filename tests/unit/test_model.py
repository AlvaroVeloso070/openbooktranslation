"""Domain model: deterministic ids and the token estimate."""

from __future__ import annotations

from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from openbooktranslation.formats.epub.reader import read_epub
from openbooktranslation.model import Block, Book, Document, estimate_tokens, make_block_id
from tests.helpers.books import EPUB_TREES, build_epub


def test_block_ids_are_deterministic_across_reads(tmp_path: Path) -> None:
    for name in EPUB_TREES:
        path = build_epub(name, tmp_path / f"{name}.epub")

        first, second = read_epub(path), read_epub(path)

        assert first.model_dump() == second.model_dump()
        ids = [block.id for block in first.iter_blocks()]
        assert len(ids) == len(set(ids))


def test_block_id_format() -> None:
    assert make_block_id(3, 12) == "0003-00012"


def test_iter_blocks_in_reading_order() -> None:
    def block(doc: int, seq: int) -> Block:
        return Block(
            id=make_block_id(doc, seq),
            document_href=f"d{doc}",
            seq=seq,
            locator="1-1",
            kind="paragraph",
            source="x",
            tokens=1,
        )

    book = Book(
        format="txt",
        title="t",
        documents=[
            Document(index=0, href="d0", blocks=[block(0, 0), block(0, 1)]),
            Document(index=1, href="d1", blocks=[block(1, 0)]),
        ],
    )

    assert [b.id for b in book.iter_blocks()] == ["0000-00000", "0000-00001", "0001-00000"]


def test_estimate_tokens_basics() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcde") == 2
    # CJK characters count about one token each, far more than 4 chars per token.
    assert estimate_tokens("翻訳する本") == 5
    assert estimate_tokens("한국어") == 3
    assert estimate_tokens("中" * 40) > estimate_tokens("a" * 40)


@given(st.text(), st.text())
def test_estimate_tokens_is_monotonic(prefix: str, suffix: str) -> None:
    assert estimate_tokens(prefix + suffix) >= estimate_tokens(prefix)
    assert estimate_tokens(prefix + suffix) >= estimate_tokens(suffix)
