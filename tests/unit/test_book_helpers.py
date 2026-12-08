"""The EPUB fixture builders of tests/helpers/books.py that the e2e specs use."""

from __future__ import annotations

from pathlib import Path

from openbooktranslation.formats.epub.reader import read_epub
from tests.helpers.books import FABLES, build_epub, long_fables


def test_long_fables_gives_every_fable_that_many_paragraphs_of_varied_length(
    tmp_path: Path,
) -> None:
    book = read_epub(build_epub("public-domain-short", tmp_path / "long.epub", long_fables(12)))

    chapters = {d.href.rsplit("/", 1)[-1]: d for d in book.documents}
    for href, heading, who in FABLES:
        blocks = chapters[href].blocks
        assert [b.kind for b in blocks] == ["heading"] + ["paragraph"] * 12
        assert blocks[0].source == heading
        assert blocks[1].source.startswith(f"1. The {who} walked on")
        sentences = [b.source.count("walked on") for b in blocks[1:]]
        assert sentences == [1, 2, 3, 4, 5, 6, 7, 8, 1, 2, 3, 4]
