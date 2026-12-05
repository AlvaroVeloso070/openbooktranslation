"""Export file names (E16) and upload names: the rules, limits and a property test."""

from __future__ import annotations

import unicodedata
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest
from hypothesis import given
from hypothesis import strategies as st

from openbooktranslation.storage.filenames import (
    MAX_STEM_BYTES,
    MAX_STEM_CHARS,
    clean_authors,
    export_filename,
    export_stem,
    is_safe_export_name,
    safe_upload_name,
)


@pytest.mark.parametrize(
    ("title", "authors", "stem"),
    [
        ("Three Fables of Aesop", ["Aesop"], "Three Fables of Aesop - Aesop"),
        ("Dom Casmurro", [], "Dom Casmurro"),
        ("Title: The Subtitle", ["A"], "Title - The Subtitle - A"),
        ("Title : Spaced", [], "Title - Spaced"),
        ("War/Peace\\Love|Hate", [], "War-Peace-Love-Hate"),
        ("Why? *Now* <here>", [], "Why Now here"),
        ('The "Quoted" Book', [], "The 'Quoted' Book"),
        ("  Lots \t of\n\nspace  ", [], "Lots of space"),
        ("...Hidden. ", [], "Hidden"),
        ("- Dashed -", [], "Dashed -"),
        ("Ends with dots...", [], "Ends with dots"),
        ("Two", ["Ann", "Bo"], "Two - Ann, Bo"),
        ("Three", ["Ann", "Bo", "Cy"], "Three - Ann, Bo, Cy"),
        ("Four", ["Ann", "Bo", "Cy", "Di"], "Four - Ann et al"),
        ("Dups", ["Ann", "ann", " Ann ", "Bo"], "Dups - Ann, Bo"),
        ("Empty authors", ["", "  ", "\u200b"], "Empty authors"),
        ("Cafe\u0301", ["Ze\u0301"], "Café - Zé"),
        ("Bidi \u202eevil\u202c name", [], "Bidi evil name"),
        ("Zero\u200bwidth\ufeff", [], "Zerowidth"),
        ("Control\x00\x07\x1b chars", [], "Control chars"),
        ("Private\ue000use", [], "Privateuse"),
        ("می\u200cخواهم", ["نویسنده"], "می\u200cخواهم - نویسنده"),  # noqa: RUF001
        ("CON", [], "_CON"),
        ("con.txt", [], "_con.txt"),
        ("Aux", ["Writer"], "Aux - Writer"),
        ("", ["Aesop"], "book"),
        ("???", ["Aesop"], "book"),
        ("東京物語", ["小津安二郎"], "東京物語 - 小津安二郎"),
    ],
)
def test_export_stem_rules(title: str, authors: list[str], stem: str) -> None:
    assert export_stem(title, authors) == stem
    assert export_stem(stem, []) == stem  # idempotent


def test_a_custom_fallback() -> None:
    assert export_stem(" . ", [], fallback="untitled") == "untitled"


def test_a_leading_combining_mark_is_dropped() -> None:
    assert export_stem(".́Accent", []) == "Accent"


def test_a_title_cut_down_to_nothing_falls_back() -> None:
    assert export_stem("," * 200, [], max_chars=40) == "book"


def test_export_filename_adds_the_extension() -> None:
    assert export_filename("Fábulas", ["Esopo"], "epub") == "Fábulas - Esopo.epub"
    assert export_filename("Fábulas", ["Esopo"], "bilingual.epub") == (
        "Fábulas - Esopo.bilingual.epub"
    )
    assert export_filename("Ends with a dot.", [], "md") == "Ends with a dot.md"


def test_clean_authors_keeps_order_and_drops_duplicates() -> None:
    assert clean_authors(["Bo", "Ann", "BO", "", "Ann "]) == ["Bo", "Ann"]


def test_the_author_list_is_shortened_before_the_title() -> None:
    title = "A Reasonably Long Title"
    authors = ["Someone Quite Long", "Another Long Name", "Third Person"]
    full = f"{title} - Someone Quite Long, Another Long Name, Third Person"
    assert export_stem(title, authors, max_chars=len(full)) == full
    assert export_stem(title, authors, max_chars=len(full) - 1) == (
        f"{title} - Someone Quite Long et al"
    )
    assert export_stem(title, authors, max_chars=len(title) + 21) == (
        f"{title} - Someone Quite Long"
    )


def test_the_title_is_cut_at_a_word_boundary() -> None:
    title = "The Remarkably Long and Winding Story of an Ordinary Lighthouse Keeper"
    stem = export_stem(title, ["Ann Keeper"], max_chars=50)
    assert stem == "The Remarkably Long and Winding Story - Ann Keeper"
    assert len(stem) <= 50


def test_a_huge_author_name_still_keeps_the_title_first() -> None:
    stem = export_stem("Short Title", ["X" * 400], max_chars=60)
    assert stem.startswith("Short Title - ")
    assert len(stem) <= 60


def test_cjk_names_respect_the_byte_budget() -> None:
    title = "長" * 100  # 3 bytes each: 300 bytes
    stem = export_stem(title, ["作者"])
    assert len(stem.encode("utf-8")) <= MAX_STEM_BYTES
    assert len(stem) <= MAX_STEM_CHARS
    assert stem.endswith(" - 作者")
    assert stem == "長" * 58 + " - 作者"  # 174 + 9 bytes


def test_a_cut_never_splits_a_letter_from_its_marks() -> None:
    title = "a" * 8 + "e\u0301\u0301" + "bbb"  # é plus another mark: no single code point
    stem = export_stem(title, [], max_chars=9)
    assert stem == "a" * 8
    assert unicodedata.is_normalized("NFC", stem)


def test_a_reserved_name_stays_within_the_limits() -> None:
    stem = export_stem("NUL." + "x" * 200, [], max_chars=20)
    assert stem.startswith("_NUL.")
    assert len(stem) <= 20


# ---------------------------------------------------------------- safe names


@pytest.mark.parametrize(
    "name",
    [
        "Three Fables of Aesop - Aesop.epub",
        "Fábulas - Esopo.bilingual.epub",
        "東京物語 - 小津安二郎.epub",
        "Book..and more.md",
        "می\u200cخواهم.txt",  # noqa: RUF001
        "a" * 250 + ".epub",
    ],
)
def test_safe_export_names(name: str) -> None:
    assert is_safe_export_name(name)


@pytest.mark.parametrize(
    "name",
    [
        "",
        ".",
        "..",
        ".hidden.epub",
        " leading.epub",
        "trailing.epub ",
        "trailing.epub.",
        "stem .epub",
        "stem..epub",
        "dir/name.epub",
        "dir\\name.epub",
        "nul\x00.epub",
        "bell\x07.epub",
        "rlo\u202etxt.epub",
        "zero\u200bwidth.epub",
        "CON.epub",
        "x" * 300 + ".epub",
        "é" * 126 + ".epub",  # 252 + 5 bytes
        "surrogate\udcff.epub",
    ],
)
def test_unsafe_export_names(name: str) -> None:
    assert not is_safe_export_name(name)


@given(
    title=st.text(max_size=300),
    authors=st.lists(st.text(max_size=80), max_size=6),
    max_chars=st.integers(min_value=40, max_value=MAX_STEM_CHARS),
)
def test_any_title_gives_a_safe_normalized_idempotent_name(
    title: str, authors: list[str], max_chars: int
) -> None:
    stem = export_stem(title, authors, max_chars=max_chars)
    name = f"{stem}.bilingual.epub"
    assert stem
    assert len(stem) <= max_chars
    assert len(stem.encode("utf-8")) <= MAX_STEM_BYTES
    assert unicodedata.is_normalized("NFC", stem)
    assert is_safe_export_name(name)
    assert export_stem(stem, [], max_chars=max_chars) == stem
    assert Path(name).name == name
    assert PurePosixPath(name).name == PureWindowsPath(name).name == name


# ---------------------------------------------------------------- uploads


@pytest.mark.parametrize(
    ("name", "suffix", "safe"),
    [
        ("My Book.epub", ".epub", "My Book.epub"),
        ("C:\\Users\\me\\Livro.docx", ".docx", "Livro.docx"),
        ("../../etc/passwd.md", ".md", "passwd.md"),
        ("weird:*name?.txt", ".txt", "weird_name_.txt"),
        (" .hidden. .epub", ".epub", "hidden.epub"),
        (".epub", ".epub", "book.epub"),
        ("con.epub", ".epub", "_con.epub"),
        ("x" * 200 + ".pdf", ".pdf", "x" * 120 + ".pdf"),
        ("noext", "", "noext"),
    ],
)
def test_safe_upload_name(name: str, suffix: str, safe: str) -> None:
    assert safe_upload_name(name, suffix) == safe
