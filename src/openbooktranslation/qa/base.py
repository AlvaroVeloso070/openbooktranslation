"""Types shared by the QA checks."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from openbooktranslation.embeddings.base import Embedder
from openbooktranslation.model import InlineSpan
from openbooktranslation.pipeline.config import (
    AUTO_LANGUAGE,
    DialogueStyle,
    LengthRatioConfig,
    MeaningCheckConfig,
)
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.placeholders import strip_placeholders

Severity = Literal["info", "warning", "error"]
CheckName = Literal[
    "placeholders",
    "length_ratio",
    "untranslated",
    "glossary",
    "artifacts",
    "dialogue",
    "meaning",
    "alignment",
]
CHECK_NAMES: tuple[CheckName, ...] = get_args(CheckName)
EMBEDDING_CHECKS: tuple[CheckName, ...] = ("meaning", "alignment")
"""Checks that need an embedder and run over a batch (not in :data:`~.runner.CHECKS`)."""

_SPACES = re.compile(r"\s+")


class Finding(BaseModel):
    """One problem a check found in one block's translation."""

    model_config = ConfigDict(frozen=True)

    block_id: str
    check: CheckName
    severity: Severity
    message: str
    """One or two sentences for a reader (not a log line)."""
    data: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])
    """The facts behind the message, per check: ``glossary`` {term, rendering};
    ``length_ratio`` {ratio, min, max}; ``placeholders`` {missing, extra};
    ``untranslated`` {detected_language, leftovers}; ``artifacts`` {match}; ``dialogue`` {expected,
    found}; ``meaning`` {kind, sentence,
    similarity, threshold}; ``alignment`` {direction, similarity, neighbour_similarity,
    threshold}."""


@dataclass(frozen=True)
class QAInput:
    """One translated block."""

    block_id: str
    source: str
    """Source text with placeholders."""
    translation: str
    """Translation with placeholders."""
    spans: Sequence[InlineSpan] = ()
    position: tuple[int, int] | None = None
    """``(document index, seq)``: lets the ``meaning`` check compare a block with its
    neighbours (a translation shifted to the next or previous paragraph)."""


@dataclass(frozen=True)
class QAContext:
    """What the checks need to know about the project."""

    target_language: str
    source_language: str | None = None
    """BCP 47 tag; ``None`` (or ``auto``) when unknown: language-dependent checks are lenient."""
    glossary: Sequence[GlossaryEntry] = ()
    length_ratio: LengthRatioConfig = field(default_factory=LengthRatioConfig)
    min_detect_chars: int = 40
    """Language detection is skipped for translations shorter than this."""
    dialogue: DialogueStyle | None = None
    """The book's dialogue punctuation (``stages.analyze.dialogue``); ``None``: not checked."""
    source_dialogue: DialogueStyle | None = None
    """How the original marks speech (``stages.analyze.source_dialogue``): a block that opens
    in another style (a thought between quotation marks in a book of dashes) is not dialogue."""
    meaning: MeaningCheckConfig = field(default_factory=MeaningCheckConfig)
    embedder: Embedder | None = None
    """Runs the ``meaning`` check (E17) when set and ``meaning.enabled``."""

    @property
    def known_source(self) -> str | None:
        if self.source_language is None or self.source_language == AUTO_LANGUAGE:
            return None
        return self.source_language


def plain_text(text: str) -> str:
    """``text`` without placeholders, with runs of whitespace collapsed and ends stripped."""
    return _SPACES.sub(" ", strip_placeholders(text)).strip()


def join_words(words: Sequence[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    if len(words) <= 1:
        return "".join(words)
    return f"{', '.join(words[:-1])} and {words[-1]}"


def primary_subtag(tag: str) -> str:
    """``pt`` for ``pt-BR``."""
    return tag.split("-", 1)[0].lower()
