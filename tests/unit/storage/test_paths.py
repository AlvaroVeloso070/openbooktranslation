from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from openbooktranslation.storage.paths import (
    SLUG_MAX_LENGTH,
    InvalidSlugError,
    ProjectPaths,
    is_valid_slug,
    is_windows_reserved,
    projects_dir,
    slug_candidates,
    slugify,
    unique_slug,
    validate_slug,
)


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Pride and Prejudice", "pride-and-prejudice"),
        ("  The   Time Machine!  ", "the-time-machine"),
        ("Les Misérables", "les-miserables"),
        ("Straße der Ölmühle", "strasse-der-olmuhle"),
        ("Æsop\u2019s Fables", "aesops-fables"),
        ("Alice's Adventures", "alices-adventures"),
        ("Dom Casmurro (1899)", "dom-casmurro-1899"),
        ("Crime_and_Punishment", "crime-and-punishment"),
        ("Łódź Œuvres", "lodz-oeuvres"),
    ],
)
def test_slugify_is_ascii_lowercase_hyphenated(title: str, expected: str) -> None:
    assert slugify(title) == expected


@pytest.mark.parametrize("title", ["", "   ", "源氏物語", "!!!", "---"])
def test_slugify_falls_back_when_nothing_is_left(title: str) -> None:
    assert slugify(title) == "book"


@pytest.mark.parametrize("title", ["CON", "nul", "Aux", "com1", "LPT9"])
def test_slugify_avoids_windows_reserved_names(title: str) -> None:
    slug = slugify(title)
    assert slug != title.lower()
    assert is_valid_slug(slug)


def test_slugify_truncates_long_titles_at_a_word_boundary() -> None:
    slug = slugify("word " * 40)
    assert len(slug) <= SLUG_MAX_LENGTH
    assert slug.endswith("word")
    assert is_valid_slug(slug)


@pytest.mark.parametrize(
    "title", ["../../etc/passwd", "..", "a/b\\c", "/absolute/path", "C:\\Windows", "x\x00y"]
)
def test_slugify_neutralizes_path_traversal(title: str) -> None:
    slug = slugify(title)
    assert is_valid_slug(slug)
    assert "/" not in slug
    assert "\\" not in slug
    assert ".." not in slug


@given(st.text())
def test_slugify_always_returns_a_valid_slug(title: str) -> None:
    slug = slugify(title)
    assert is_valid_slug(slug)
    assert slug.isascii()
    assert len(slug) <= SLUG_MAX_LENGTH


def test_slug_candidates_add_numeric_suffixes() -> None:
    candidates = slug_candidates("My Book")
    expected = ["my-book", "my-book-2", "my-book-3", "my-book-4"]
    assert [next(candidates) for _ in range(4)] == expected


def test_slug_candidates_keep_suffixed_slugs_within_the_length_limit() -> None:
    candidates = slug_candidates("a" * 200)
    first, second = next(candidates), next(candidates)
    assert len(first) == SLUG_MAX_LENGTH
    assert len(second) <= SLUG_MAX_LENGTH
    assert second.endswith("-2")
    assert is_valid_slug(second)


def test_unique_slug_skips_existing_project_folders(data_dir: Path) -> None:
    root = projects_dir(data_dir)
    (root / "my-book").mkdir(parents=True)
    (root / "my-book-2").mkdir()
    assert unique_slug("My Book", root) == "my-book-3"
    assert unique_slug("Other", root) == "other"


def test_unique_slug_works_without_a_projects_folder(data_dir: Path) -> None:
    assert unique_slug("My Book", projects_dir(data_dir)) == "my-book"


@pytest.mark.parametrize(
    "slug", ["", "..", "../x", "a/b", "a\\b", "A", "a--b", "-a", "a-", "a.b", "a b", "x" * 65]
)
def test_invalid_slugs_are_rejected(slug: str) -> None:
    assert not is_valid_slug(slug)
    with pytest.raises(InvalidSlugError):
        validate_slug(slug)


def test_project_paths_layout(data_dir: Path) -> None:
    paths = ProjectPaths(data_dir, "my-book")
    root = data_dir / "projects" / "my-book"
    assert paths.root == root
    assert paths.db == root / "project.sqlite"
    assert paths.pipeline == root / "pipeline.yaml"
    assert paths.glossary == root / "glossary.yaml"
    assert paths.output_dir == root / "output"
    assert paths.source_for(".epub") == root / "source.epub"


def test_project_paths_source_finds_the_imported_file(data_dir: Path) -> None:
    paths = ProjectPaths(data_dir, "my-book")
    with pytest.raises(FileNotFoundError):
        _ = paths.source
    paths.root.mkdir(parents=True)
    paths.source_for(".md").write_text("# x\n", encoding="utf-8")
    assert paths.source == paths.root / "source.md"


@pytest.mark.parametrize("slug", ["..", "../outside", "a/../../b", "/etc"])
def test_project_paths_reject_traversal(data_dir: Path, slug: str) -> None:
    with pytest.raises(InvalidSlugError):
        ProjectPaths(data_dir, slug)


@pytest.mark.parametrize("suffix", ["epub", "../x", ".a/b", ".EPUB "])
def test_source_for_rejects_odd_suffixes(data_dir: Path, suffix: str) -> None:
    with pytest.raises(ValueError, match="suffix"):
        ProjectPaths(data_dir, "my-book").source_for(suffix)


def test_project_paths_cover(data_dir: Path) -> None:
    paths = ProjectPaths(data_dir, "my-book")
    assert paths.cover is None
    assert paths.cover_for(".jpg") == paths.root / "cover.jpg"
    paths.root.mkdir(parents=True)
    paths.cover_for(".png").write_bytes(b"png")
    assert paths.cover == paths.root / "cover.png"
    paths.cover_for(".jpg").write_bytes(b"jpg")
    assert paths.cover == paths.root / "cover.jpg"
    with pytest.raises(ValueError, match="invalid cover suffix"):
        paths.cover_for(".gif")


@pytest.mark.parametrize(
    ("name", "reserved"),
    [
        ("CON", True),
        ("con", True),
        ("nul.txt", True),
        ("LPT1.tar.gz", True),
        ("aux .md", True),
        ("com0", False),
        ("console", False),
        ("my-con", False),
        ("book.con", False),
    ],
)
def test_windows_reserved_names(name: str, reserved: bool) -> None:
    assert is_windows_reserved(name) is reserved
