"""The project glossary (``glossary.yaml``): a list of ``{term, translation, note}``.

Entries found by the analyze stage (E07) also carry ``kind`` and ``source: analyze``.
"""

from __future__ import annotations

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
