"""The project glossary (``glossary.yaml``): a list of ``{term, translation, note}``.

Entries found by the analyze stage (E07) also carry ``kind`` and ``source: analyze``.

A rendering is a base form: the translator inflects it and adds the articles and contractions
the sentence needs. :func:`bare_rendering` turns an analysis proposal into one ("O Outro" for
"Anderer" becomes "Outro", "Padre Peiper" for "Peiper" becomes "Peiper"), and
:func:`without_article` lets the glossary check find "ao Outro" for "O Outro".
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from openbooktranslation.pipeline.config import (
    ConfigError,
    atomic_write_text,
    dump_yaml,
    format_validation_error,
)

TermKind = Literal["name", "place", "term"]
EntrySource = Literal["user", "analyze"]


class GlossaryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    term: str = Field(min_length=1)
    """The source-language term."""
    translation: str
    """How to render it in the target language (may equal ``term``: keep untranslated)."""
    note: str = ""
    """Optional guidance for the translator (gender, register, context)."""
    kind: TermKind | None = None
    """What the term is (set by the analysis; optional for entries written by hand)."""
    source: EntrySource = "user"
    """Who wrote the entry: the user, or the analyze stage (E07). The analysis never
    overwrites an existing entry."""


_ENTRIES = TypeAdapter(list[GlossaryEntry])

ARTICLES: dict[str, tuple[str, ...]] = {
    "ca": ("el", "la", "els", "les", "l'"),
    "de": ("der", "die", "das", "den", "dem", "des"),
    "en": ("the",),
    "es": ("el", "la", "los", "las", "lo"),
    "fr": ("le", "la", "les", "l'"),
    "it": ("il", "lo", "la", "i", "gli", "le", "l'"),
    "nl": ("de", "het"),
    "pt": ("o", "a", "os", "as"),
}
"""Definite articles by language (primary subtag); ``l'`` elides before the next word."""
_ANY_ARTICLE = frozenset(article for articles in ARTICLES.values() for article in articles)
_APOSTROPHES = str.maketrans({"\u2019": "'", "\u02bc": "'"})


def _leading_article(text: str, articles: Sequence[str]) -> str | None:
    """The article ``text`` starts with (as written), when one of ``articles`` is followed by
    more text."""
    normalized = text.translate(_APOSTROPHES).casefold()
    for article in articles:
        if article.endswith("'"):
            if normalized.startswith(article) and len(text) > len(article):
                return text[: len(article)]
        elif re.match(rf"{re.escape(article)}\s+\S", normalized):
            return text[: len(article)]
    return None


def without_article(text: str, language: str) -> str:
    """``text`` without a leading definite article of ``language`` (BCP 47), if it has one."""
    articles = ARTICLES.get(language.split("-", 1)[0].lower(), ())
    article = _leading_article(text, articles)
    return text[len(article) :].lstrip() if article else text


def _word_pattern(word: str) -> re.Pattern[str]:
    before = r"(?<!\w)" if word[0].isalnum() else ""
    after = r"(?!\w)" if word[-1].isalnum() else ""
    return re.compile(before + re.escape(word) + after, re.IGNORECASE)


def bare_rendering(term: str, translation: str, language: str) -> str:
    """The base form of an analysis proposal for ``term`` in ``language`` (BCP 47).

    - A rendering that keeps the term and adds words to it ("Padre Peiper" or "Rio Staubi"
      for "Peiper" and "Staubi") becomes the term: the additions are not in the original.
    - A leading definite article before a single word is dropped ("O Outro" becomes
      "Outro") unless the term starts with an article of its own ("Die Keinauge", "The
      Other"). A longer rendering keeps it: a title such as "The Death of Ivan Ilyich" needs
      it, and a source language without articles (Russian) never has one to match.

    Anything else is returned unchanged.
    """
    term, translation = term.strip(), translation.strip()
    if not term or not translation or term.casefold() == translation.casefold():
        return translation
    kept = _word_pattern(term).search(translation)
    if kept:
        return kept.group(0)
    if _leading_article(term, sorted(_ANY_ARTICLE)):
        return translation
    bare = without_article(translation, language)
    return bare if len(bare.split()) == 1 else translation


def load_glossary(path: Path) -> list[GlossaryEntry]:
    """Load ``glossary.yaml``. A missing or empty file is an empty glossary."""
    if not path.is_file():
        return []
    try:
        raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: not valid YAML ({exc})") from exc
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConfigError(f"{path}: expected a list of glossary entries")
    try:
        return _ENTRIES.validate_python(raw)
    except ValidationError as exc:
        raise ConfigError(f"{path}: invalid glossary:\n{format_validation_error(exc)}") from exc


def merge_glossary(
    existing: Sequence[GlossaryEntry], proposed: Sequence[GlossaryEntry]
) -> tuple[list[GlossaryEntry], list[GlossaryEntry]]:
    """Add the ``proposed`` entries whose term is new (case-insensitive) after ``existing``.

    Existing entries are kept exactly as they are (a user's entry always wins; so does an
    earlier analysis entry the user may have reviewed). Added entries are marked
    ``source: analyze``. Returns ``(merged, added)``.
    """
    seen = {entry.term.casefold() for entry in existing}
    added: list[GlossaryEntry] = []
    for entry in proposed:
        key = entry.term.casefold()
        if key in seen:
            continue
        seen.add(key)
        added.append(entry.model_copy(update={"source": "analyze"}))
    return [*existing, *added], added


def save_glossary(path: Path, entries: Sequence[GlossaryEntry]) -> None:
    data = [entry.model_dump(exclude_defaults=True) for entry in entries]
    atomic_write_text(path, dump_yaml(data))
