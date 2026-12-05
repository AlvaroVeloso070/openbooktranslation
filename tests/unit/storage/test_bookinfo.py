"""The book's own cover, cached in the project folder, and the chapter count (E12-4)."""

from __future__ import annotations

import io
import json
import logging
import os
from pathlib import Path

import pytest
from PIL import Image

from openbooktranslation.formats.epub import ereader
from openbooktranslation.formats.epub.ereader import EpubInspection
from openbooktranslation.storage import bookinfo
from openbooktranslation.storage.bookinfo import (
    BookInfo,
    book_info,
    count_chapters,
    image_version,
    project_cover,
)
from openbooktranslation.storage.paths import ProjectPaths
from openbooktranslation.storage.repository import DocumentInfo
from tests.helpers.books import build_epub, fables_with_cover


def png(size: tuple[int, int] = (400, 640), color: tuple[int, int, int] = (10, 20, 30)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="PNG")
    return out.getvalue()


COVER = png()


@pytest.fixture
def paths(data_dir: Path) -> ProjectPaths:
    paths = ProjectPaths(data_dir, "fables")
    paths.root.mkdir(parents=True)
    return paths


@pytest.fixture
def inspections(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Count the times the EPUB is opened."""
    calls: list[Path] = []
    real = ereader.inspect_epub

    def counting(source: Path) -> EpubInspection:
        calls.append(source)
        return real(source)

    monkeypatch.setattr(bookinfo, "inspect_epub", counting)
    return calls


def with_cover(paths: ProjectPaths, cover: bytes = COVER) -> Path:
    return build_epub("public-domain-short", paths.root / "source.epub", fables_with_cover(cover))


def test_the_cover_is_found_and_cached(paths: ProjectPaths, inspections: list[Path]) -> None:
    with_cover(paths)

    first = book_info(paths)
    second = book_info(paths)

    assert first == second
    assert len(inspections) == 1
    assert first.cover is not None
    assert first.cover.path == paths.cache_dir / "book-cover.png"
    assert first.cover.path.read_bytes() == COVER
    assert (first.cover.media_type, first.cover.source) == ("image/png", "found")
    assert first.cover.version == image_version(COVER)
    assert first.linear is not None
    assert "OEBPS/fable1.xhtml" in first.linear
    index = json.loads((paths.cache_dir / "book.json").read_text(encoding="utf-8"))
    assert index["cover"] == {"file": "book-cover.png", "hash": first.cover.version}


def test_a_changed_source_is_inspected_again(paths: ProjectPaths, inspections: list[Path]) -> None:
    source = with_cover(paths)
    old = book_info(paths).cover
    other = png(color=(200, 0, 0))
    with_cover(paths, other)
    stat = source.stat()
    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    new = book_info(paths).cover

    assert len(inspections) == 2
    assert old is not None
    assert new is not None
    assert new.version != old.version
    assert new.path.read_bytes() == other


@pytest.mark.parametrize(
    "damage",
    [
        lambda p: (p.cache_dir / "book-cover.png").unlink(),
        lambda p: (p.cache_dir / "book.json").write_text("{not json", encoding="utf-8"),
        lambda p: (p.cache_dir / "book.json").write_text("[]", encoding="utf-8"),
        lambda p: _edit_index(p, version=99),
        lambda p: _edit_index(p, linear="nope"),
        lambda p: _edit_index(p, cover="nope"),
        lambda p: _edit_index(p, cover={"file": "../source.epub", "hash": "x"}),
        lambda p: _edit_index(p, cover={"file": 1, "hash": "x"}),
    ],
    ids=["image", "json", "not-a-dict", "version", "linear", "cover", "path", "type"],
)
def test_a_damaged_cache_is_rebuilt(
    paths: ProjectPaths, inspections: list[Path], damage: object
) -> None:
    with_cover(paths)
    book_info(paths)
    damage(paths)  # type: ignore[operator]

    again = book_info(paths)

    assert len(inspections) == 2
    assert again.cover is not None
    assert again.cover.path.read_bytes() == COVER


def _edit_index(paths: ProjectPaths, **changes: object) -> None:
    path = paths.cache_dir / "book.json"
    index = json.loads(path.read_text(encoding="utf-8"))
    index.update(changes)
    path.write_text(json.dumps(index), encoding="utf-8")


def test_a_book_without_a_cover_is_cached_too(paths: ProjectPaths, inspections: list[Path]) -> None:
    build_epub("public-domain-short", paths.root / "source.epub")  # an SVG cover

    assert book_info(paths).cover is None
    assert book_info(paths).cover is None
    assert len(inspections) == 1
    assert not list(paths.cache_dir.glob("book-cover.*"))


def test_a_cover_that_went_away_is_removed_from_the_cache(paths: ProjectPaths) -> None:
    source = with_cover(paths)
    assert book_info(paths).cover is not None
    build_epub("public-domain-short", source)
    os.utime(source, ns=(0, source.stat().st_mtime_ns + 1_000_000_000))

    assert book_info(paths).cover is None
    assert not (paths.cache_dir / "book-cover.png").exists()


@pytest.mark.parametrize("name", ["source.md", "source.txt", "source.docx"])
def test_other_formats_have_no_cover(paths: ProjectPaths, name: str) -> None:
    (paths.root / name).write_bytes(b"# Title\n")
    assert book_info(paths) == BookInfo(cover=None, linear=None)


def test_a_project_without_a_source(paths: ProjectPaths) -> None:
    assert book_info(paths) == BookInfo(cover=None, linear=None)


def test_an_unreadable_book_is_logged_not_raised(
    paths: ProjectPaths, caplog: pytest.LogCaptureFixture
) -> None:
    (paths.root / "source.epub").write_bytes(b"not a zip")
    with caplog.at_level(logging.WARNING):
        assert book_info(paths) == BookInfo(cover=None, linear=None)
    assert "InvalidBookError" in caplog.text


def test_a_cache_that_cannot_be_written_is_logged(
    paths: ProjectPaths, caplog: pytest.LogCaptureFixture
) -> None:
    with_cover(paths)
    paths.cache_dir.write_text("a file where the folder should be", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        result = book_info(paths)
    assert result.cover is None
    assert result.linear is not None
    assert "could not cache the cover" in caplog.text


def test_a_chosen_cover_wins(paths: ProjectPaths, inspections: list[Path]) -> None:
    with_cover(paths)
    chosen = png(color=(0, 200, 0))
    paths.cover_for(".png").write_bytes(chosen)

    cover = project_cover(paths)

    assert cover is not None
    assert (cover.path, cover.source) == (paths.cover_for(".png"), "custom")
    assert cover.version == image_version(chosen)
    assert inspections == []  # the book is not opened
    paths.cover_for(".png").unlink()
    found = project_cover(paths)
    assert found is not None
    assert found.source == "found"


def test_a_chosen_cover_removed_meanwhile(
    paths: ProjectPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    gone = paths.cover_for(".jpg")
    monkeypatch.setattr(ProjectPaths, "cover", property(lambda _self: gone))
    assert project_cover(paths, BookInfo(cover=None, linear=None)) is None


def _doc(idx: int, href: str, blocks: int) -> DocumentInfo:
    return DocumentInfo(idx=idx, href=href, title=None, blocks=blocks)


def test_count_chapters() -> None:
    documents = [
        _doc(0, "OEBPS/title.xhtml", 2),
        _doc(1, "OEBPS/fable1.xhtml", 5),
        _doc(2, "OEBPS/empty.xhtml", 0),
        _doc(3, "OEBPS/notes.xhtml", 4),
        _doc(4, "OEBPS/toc.ncx", 6),
    ]
    linear = ["OEBPS/title.xhtml", "OEBPS/fable1.xhtml", "OEBPS/empty.xhtml"]
    assert count_chapters(documents, linear) == 2
    assert count_chapters(documents, None) == 4  # not an EPUB: every document with text
