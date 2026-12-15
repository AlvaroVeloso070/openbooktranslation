"""Prompt templates (Jinja2) and the pure functions that render them.

The templates live next to this module (``translate.j2``, ``analyze.j2``, ``review.j2``,
``metadata.j2``) so
they can be improved without code changes. Rendering is pure: the same inputs always give the
same prompt.

The system prompt reaches the ``claude`` CLI as a command-line argument, which Linux caps at
128 KiB, so rendered prompts are kept below :data:`MAX_SYSTEM_PROMPT_BYTES`: glossary entries
that do not fit are left out (and logged).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable, Sequence
from functools import cache

import jinja2

from openbooktranslation.pipeline.config import AUTO_LANGUAGE, DialogueStyle
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.placeholders import strip_placeholders

logger = logging.getLogger(__name__)

MAX_SYSTEM_PROMPT_BYTES = 64 * 1024
TRANSLATE_TEMPLATE = "translate.j2"
ANALYZE_TEMPLATE = "analyze.j2"
REVIEW_TEMPLATE = "review.j2"
METADATA_TEMPLATE = "metadata.j2"


class PromptTooLargeError(ValueError):
    """A rendered prompt is larger than :data:`MAX_SYSTEM_PROMPT_BYTES` even without glossary."""


@cache
def _environment() -> jinja2.Environment:
    return jinja2.Environment(
        loader=jinja2.PackageLoader("openbooktranslation.pipeline", "prompts"),
        # The prompts are plain text sent to an LLM, not HTML: escaping would corrupt them.
        autoescape=False,  # noqa: S701
        undefined=jinja2.StrictUndefined,
        keep_trailing_newline=True,
    )


def _is_word_char(char: str) -> bool:
    # Scripts written without spaces (CJK, Thai, ...) have no word boundaries to check.
    return char.isalnum() and ord(char) < 0x2E80


def _term_pattern(term: str) -> re.Pattern[str]:
    folded = re.escape(term.casefold())
    before = r"(?<!\w)" if _is_word_char(term[0]) else ""
    after = r"(?!\w)" if _is_word_char(term[-1]) else ""
    return re.compile(before + folded + after)


def filter_glossary(entries: Sequence[GlossaryEntry], texts: Iterable[str]) -> list[GlossaryEntry]:
    """The glossary entries whose term occurs in ``texts`` (case-insensitive, whole words for
    alphabetic scripts, placeholders ignored), in glossary order."""
    haystack = "\n".join(strip_placeholders(text) for text in texts).casefold()
    return [entry for entry in entries if _term_pattern(entry.term).search(haystack)]


def _source(source_language: str) -> str | None:
    return None if source_language == AUTO_LANGUAGE else source_language


def _fits(text: str) -> bool:
    return len(text.encode("utf-8")) <= MAX_SYSTEM_PROMPT_BYTES


def _render_with_glossary(
    render: Callable[[Sequence[GlossaryEntry]], str], glossary: Sequence[GlossaryEntry]
) -> str:
    """``render(glossary)``, dropping entries from the end until it fits the size limit."""
    text = render(glossary)
    if _fits(text):
        return text
    if not _fits(render(())):
        raise PromptTooLargeError(
            f"the system prompt is larger than {MAX_SYSTEM_PROMPT_BYTES} bytes"
        )
    # Keep the longest prefix of the glossary that fits: fits(low) holds, fits(high) does not.
    low, high = 0, len(glossary)
    while high - low > 1:
        middle = (low + high) // 2
        if _fits(render(glossary[:middle])):
            low = middle
        else:
            high = middle
    logger.warning("system prompt too large: using %d of %d glossary entries", low, len(glossary))
    return render(glossary[:low])


def render_translate_system(
    *,
    source_language: str,
    target_language: str,
    style_prompt: str = "",
    style_notes: str = "",
    glossary: Sequence[GlossaryEntry] = (),
    similar_passages: bool = False,
    dialogue: DialogueStyle | None = None,
    source_dialogue: DialogueStyle | None = None,
) -> str:
    """The system prompt of a translate request.

    ``glossary`` should already be filtered to the chunk (:func:`filter_glossary`). Entries
    that would push the prompt over :data:`MAX_SYSTEM_PROMPT_BYTES` are dropped from the end.
    ``style_notes`` come from the analyze stage (``stages.analyze.style_notes``).
    ``similar_passages``: the context starts with similar passages from elsewhere (E17).
    ``dialogue``: the dialogue punctuation to require (``stages.analyze.dialogue``).
    ``source_dialogue``: how the original itself marks speech
    (``stages.analyze.source_dialogue``): when it uses dashes, what it puts between quotation
    marks is a thought or a quotation, and the prompt says so.
    """
    template = _environment().get_template(TRANSLATE_TEMPLATE)

    def render(entries: Sequence[GlossaryEntry]) -> str:
        return template.render(
            source_language=_source(source_language),
            target_language=target_language,
            style_prompt=style_prompt.strip(),
            style_notes=style_notes.strip(),
            glossary=entries,
            similar_passages=similar_passages,
            dialogue=dialogue,
            source_dialogue=source_dialogue,
        )

    return _render_with_glossary(render, glossary)


def render_review_system(
    *,
    source_language: str,
    target_language: str,
    style_prompt: str = "",
    style_notes: str = "",
    glossary: Sequence[GlossaryEntry] = (),
    followup: bool = False,
    dialogue: DialogueStyle | None = None,
    source_dialogue: DialogueStyle | None = None,
) -> str:
    """The system prompt of the LLM review pass (same glossary handling, ``dialogue`` and
    ``source_dialogue`` as translate); ``followup`` for its second look at the blocks whose
    findings are still unanswered."""
    template = _environment().get_template(REVIEW_TEMPLATE)

    def render(entries: Sequence[GlossaryEntry]) -> str:
        return template.render(
            source_language=_source(source_language),
            target_language=target_language,
            style_prompt=style_prompt.strip(),
            style_notes=style_notes.strip(),
            glossary=entries,
            followup=followup,
            dialogue=dialogue,
            source_dialogue=source_dialogue,
        )

    return _render_with_glossary(render, glossary)


def render_analyze_system(
    *,
    source_language: str,
    target_language: str,
    style_prompt: str = "",
    max_terms: int = 150,
) -> str:
    """The system prompt of the analyze stage (the samples go in the user message)."""
    text = (
        _environment()
        .get_template(ANALYZE_TEMPLATE)
        .render(
            source_language=_source(source_language),
            target_language=target_language,
            style_prompt=style_prompt.strip(),
            max_terms=max_terms,
        )
    )
    if not _fits(text):
        raise PromptTooLargeError(
            f"the system prompt is larger than {MAX_SYSTEM_PROMPT_BYTES} bytes"
        )
    return text


def render_metadata_system(
    *,
    source_language: str,
    target_language: str,
    style_prompt: str = "",
    glossary: Sequence[GlossaryEntry] = (),
) -> str:
    """The system prompt of the title and authors suggestion (E16; the title and authors go in
    the user message). ``glossary`` should already be filtered to the title and authors
    (:func:`filter_glossary`); entries that do not fit are dropped from the end."""
    template = _environment().get_template(METADATA_TEMPLATE)

    def render(entries: Sequence[GlossaryEntry]) -> str:
        return template.render(
            source_language=_source(source_language),
            target_language=target_language,
            style_prompt=style_prompt.strip(),
            glossary=entries,
        )

    return _render_with_glossary(render, glossary)
