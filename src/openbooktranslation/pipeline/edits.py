"""Span edits: the LLM review's corrections, applied only where they can be checked (E18-3).

The reviewer answers with edits ``{quote, fix, category, severity, reason}`` instead of a
rewritten paragraph. :func:`apply_edits` applies them one at a time, each on the text as it
stands after the edits before it, and refuses one when:

- ``quote`` is empty (``no_quote``), occurs nowhere (``not_found``) or more than once
  (``ambiguous``) in the text: a quote is copied character for character, so anything fuzzier
  than surrounding whitespace (tried only when the exact quote is not found) is not tolerated;
- ``fix`` equals ``quote`` (``no_change``);
- the optional ``guard`` rejects the result, for instance :class:`EditGuard`:
  ``placeholders`` (the result breaks the block's placeholders), ``source_word`` (it brings
  back a word of the original the translation did not have) or ``new_finding`` (a
  deterministic QA check fires on the result and did not on the text before).

Everything here is pure; the review stage decides what to do with the result.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Literal, NamedTuple, cast, get_args

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from openbooktranslation.model import InlineSpan
from openbooktranslation.pipeline.config import DialogueStyle
from openbooktranslation.pipeline.postprocess import normalize_translation
from openbooktranslation.placeholders import restore_missing_voids, strip_placeholders, validate
from openbooktranslation.qa import QAContext, QAInput, run_checks

logger = logging.getLogger(__name__)

EditCategory = Literal[
    "mistranslation",
    "omission",
    "addition",
    "untranslated",
    "grammar",
    "terminology",
    "punctuation",
]
EDIT_CATEGORIES: tuple[EditCategory, ...] = get_args(EditCategory)
EditSeverity = Literal["minor", "major", "critical"]
EDIT_SEVERITIES: tuple[EditSeverity, ...] = get_args(EditSeverity)
"""From the least to the most severe."""
REPAIR_CATEGORIES: frozenset[str] = frozenset({"omission", "untranslated"})
"""Errors a block is translated again for when no edit of theirs could be applied."""

RejectReason = Literal[
    "no_quote",
    "not_found",
    "ambiguous",
    "no_change",
    "placeholders",
    "source_word",
    "new_finding",
]
REJECT_REASONS: tuple[RejectReason, ...] = get_args(RejectReason)

MAX_EDIT_REASON_CHARS = 500
MIN_WORD_LETTERS = 4
"""Shorter words are too common across languages to tell a word of the original."""

_WORD = re.compile(r"[^\W\d_]+")


class SpanEdit(BaseModel):
    """One correction: replace ``quote`` (a span of the current translation) with ``fix``.

    Lenient where a small model slips harmlessly: the category is matched without case or
    surrounding spaces, an unknown severity counts as ``minor``, the reason is trimmed and
    capped. An unknown category is an error (the edit is dropped by :func:`parse_edits`).
    The JSON schema sent to structured-output engines requires every field.
    """

    model_config = ConfigDict(
        json_schema_extra={"required": ["quote", "fix", "category", "severity", "reason"]}
    )

    quote: str = ""
    """Empty only for a request to translate the block again (``omission``/``untranslated``)."""
    fix: str = ""
    category: EditCategory
    severity: EditSeverity = "minor"
    reason: str = ""

    @field_validator("category", mode="before")
    @classmethod
    def _fold_category(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("severity", mode="before")
    @classmethod
    def _lenient_severity(cls, value: object) -> object:
        folded = value.strip().lower() if isinstance(value, str) else value
        return folded if folded in EDIT_SEVERITIES else "minor"

    @field_validator("reason", mode="before")
    @classmethod
    def _trim_reason(cls, value: object) -> object:
        if value is None:
            return ""
        return value.strip()[:MAX_EDIT_REASON_CHARS] if isinstance(value, str) else value


def parse_edits(value: object) -> object:
    """The valid edits of a raw list, each validated on its own: an edit with an unknown
    category, or a ``quote`` without a ``fix``, is dropped (and logged) without the others.
    Anything but a list is returned as is (and fails validation)."""
    if not isinstance(value, list):
        return value
    kept: list[SpanEdit] = []
    for item in cast("list[object]", value):
        if isinstance(item, SpanEdit):
            kept.append(item)
            continue
        if isinstance(item, dict):
            raw = cast("dict[str, object]", item)
            quote = raw.get("quote")
            if isinstance(quote, str) and quote.strip() and not isinstance(raw.get("fix"), str):
                logger.info("review: dropped an edit without a fix")
                continue
        try:
            kept.append(SpanEdit.model_validate(item))
        except ValidationError as exc:
            logger.info("review: dropped an invalid edit (%s)", exc.errors()[0]["msg"])
    return kept


Guard = Callable[[str, str, SpanEdit], RejectReason | None]
"""``guard(text before the edit, text after it, edit)``: a reason to refuse it, or ``None``."""


class EditsApplied(NamedTuple):
    text: str
    """The text with the accepted edits applied."""
    applied: list[SpanEdit]
    rejected: list[tuple[SpanEdit, RejectReason]]


def count_occurrences(text: str, quote: str, limit: int = 2) -> int:
    """How often ``quote`` occurs in ``text``, overlapping occurrences included, counting up to
    ``limit``."""
    count = 0
    start = text.find(quote)
    while start >= 0 and count < limit:
        count += 1
        start = text.find(quote, start + 1)
    return count


def _locate(text: str, edit: SpanEdit) -> tuple[str, str] | Literal["not_found", "ambiguous"]:
    """The ``(quote, fix)`` to replace: the exact quote, or, when it occurs nowhere, the quote
    and the fix without the whitespace at their ends."""
    candidates = [(edit.quote, edit.fix)]
    if edit.quote.strip() != edit.quote:
        candidates.append((edit.quote.strip(), edit.fix.strip()))
    for quote, fix in candidates:
        found = count_occurrences(text, quote)
        if found == 1:
            return quote, fix
        if found > 1:
            return "ambiguous"
    return "not_found"


def apply_edits(text: str, edits: Iterable[SpanEdit], guard: Guard | None = None) -> EditsApplied:
    """Apply ``edits`` in order, each on the text left by the ones before it (so two edits of
    the same span: the second is ``not_found``); see the module docstring for the refusals."""
    applied: list[SpanEdit] = []
    rejected: list[tuple[SpanEdit, RejectReason]] = []
    for edit in edits:
        if not edit.quote.strip():
            rejected.append((edit, "no_quote"))
            continue
        if edit.quote.strip() == edit.fix.strip():
            rejected.append((edit, "no_change"))
            continue
        located = _locate(text, edit)
        if isinstance(located, str):
            rejected.append((edit, located))
            continue
        quote, fix = located
        result = text.replace(quote, fix, 1)
        reason = None if guard is None else guard(text, result, edit)
        if reason is not None:
            rejected.append((edit, reason))
            continue
        text = result
        applied.append(edit)
    return EditsApplied(text, applied, rejected)


def words(text: str) -> set[str]:
    """The words of ``text`` (letters only, at least :data:`MIN_WORD_LETTERS`), case-folded,
    placeholders left out."""
    return {
        word
        for word in _WORD.findall(strip_placeholders(text).casefold())
        if len(word) >= MIN_WORD_LETTERS
    }


def source_words_brought_back(
    before: str, edit: SpanEdit, source: str, allowed: Iterable[str] = ()
) -> set[str]:
    """The words of ``edit.fix`` that are words of ``source`` but of neither the translation
    ``before`` the edit nor the edit's quote: a word of the original put back into the
    translation ("sucesso" → "suceso"). ``allowed`` (the words of the block's glossary
    renderings) never count. Between scripts this never fires."""
    brought = words(edit.fix) & words(source)
    if not brought:
        return set()
    return brought - words(before) - words(edit.quote) - set(allowed)


@dataclass
class EditGuard:
    """The checks an edit of one block must pass (a :data:`Guard`): placeholders, no word of
    the original brought back, no new deterministic finding. The text is checked as it would
    be saved: with any invisible void placeholder it lost put back and the mechanical slips
    fixed (:meth:`finish`)."""

    source: str
    spans: Sequence[InlineSpan]
    context: QAContext
    dialogue: DialogueStyle | None = None
    allowed_words: frozenset[str] = frozenset()
    """The words of the glossary renderings of the block's terms."""
    block_id: str = ""
    _checks: dict[str, frozenset[str]] = field(default_factory=dict[str, frozenset[str]])

    def finish(self, text: str) -> str:
        """``text`` as it would be saved."""
        text = restore_missing_voids(text, self.source, self.spans)
        return normalize_translation(
            self.source,
            text,
            dialogue=self.dialogue,
            target_language=self.context.target_language,
        )

    def checks(self, text: str) -> frozenset[str]:
        """The deterministic checks that fire on ``text`` (finished; cached)."""
        finished = self.finish(text)
        cached = self._checks.get(finished)
        if cached is None:
            item = QAInput(self.block_id, self.source, finished, self.spans)
            cached = frozenset(f.check for f in run_checks([item], self.context))
            self._checks[finished] = cached
        return cached

    def __call__(self, before: str, after: str, edit: SpanEdit) -> RejectReason | None:
        if validate(self.finish(after), self.spans):
            return "placeholders"
        if source_words_brought_back(before, edit, self.source, self.allowed_words):
            return "source_word"
        if self.checks(after) - self.checks(before):
            return "new_finding"
        return None
