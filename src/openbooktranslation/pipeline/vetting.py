"""Vetting of the glossary entries the analysis proposes, against the book's own text.

A small model proposes bad entries: terms that never occur in the book (a whole title as the
hero's name), phrases the book writes in a third language (translated, though the author
meant them to stay), common nouns written with a capital (``Castelo``, ``Elmo``) and kinship
words tagged as names (``Mutter``, ``Vater``). :func:`vet_entries` checks each against the
whole source text, in this order:

1. The term must occur (case-insensitive, whole words, like the translate prompt matches
   it); a ``term`` entry needs two occurrences. Otherwise it is dropped.
2. A term in another script than the book's, or a ``term`` phrase of three words or more
   that ``lingua`` detects (confidence 0.9) in a language that is neither the source's nor
   the target's, stays as it is written (``translation = term``, with a note).
3. A ``term``'s rendering starts with a lowercase letter, unless the source writes the term
   with a capital in the middle of a sentence most of the time. German capitalizes every
   noun, so a German source always lowercases (unless the target is German too).
4. A ``name`` that the source mostly (60%) has right after an article or a possessive is a
   common noun (Mutter, Vater, Chef): it becomes a ``term``, then rule 3 applies.

Pure: no I/O. Names and places are never lowercased.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable, Sequence

from openbooktranslation.pipeline.glossary import ARTICLES, GlossaryEntry
from openbooktranslation.pipeline.prompts import _term_pattern  # pyright: ignore[reportPrivateUsage]
from openbooktranslation.placeholders import strip_placeholders
from openbooktranslation.qa.base import primary_subtag
from openbooktranslation.qa.language import Detection, detect_among
from openbooktranslation.qa.untranslated import main_script

logger = logging.getLogger(__name__)

MIN_TERM_OCCURRENCES = 2
MIN_PHRASE_WORDS = 3
MIN_DETECTION_CONFIDENCE = 0.9
ARTICLE_SHARE = 0.6
"""A name is a common noun when at least this share of its occurrences follow an article."""

_POSSESSIVE_WORDS = {
    "de": (
        "sein seine seinen seinem seiner ihr ihre ihren ihrem ihrer mein meine meinen meinem "
        "meiner unser unsere"
    ),
    "en": "his her my their our your",
    "es": "su sus mi mis",
    "fr": "son sa ses mon ma mes notre leur",
    "it": "suo sua suoi sue mio mia miei mie",
    "pt": "seu sua seus suas meu minha meus minhas",
}
POSSESSIVES: dict[str, tuple[str, ...]] = {
    language: tuple(words.split()) for language, words in _POSSESSIVE_WORDS.items()
}
"""Possessive determiners by language: a name does not take one, a common noun does."""

_DETECTION_LANGUAGES = ("de", "en", "es", "fr", "it", "nl", "pt")
_SENTENCE_END = ".!?…"
_OPENERS = "\u00ab\u201c\u201e\"'\u2018\u2014\u2013\u2015-([ \t\n"

Detector = Callable[[str, tuple[str, ...]], Detection | None]


def _occurrences(term: str, text: str) -> list[re.Match[str]]:
    return list(re.finditer(_term_pattern(term).pattern, text, re.IGNORECASE))


def _starts_sentence(text: str, start: int) -> bool:
    before = text[:start].rstrip(_OPENERS.replace("\n", ""))
    return not before or before[-1] in _SENTENCE_END or before[-1] == "\n"


def _capitalized_mid_sentence(text: str, matches: Sequence[re.Match[str]]) -> bool:
    mid = [m for m in matches if not _starts_sentence(text, m.start())]
    if not mid:
        return False
    return sum(1 for m in mid if m.group(0)[:1].isupper()) * 2 > len(mid)


def _follows_article(text: str, match: re.Match[str], determiners: frozenset[str]) -> bool:
    before = text[max(0, match.start() - 24) : match.start()]
    elided = re.search(r"(\w)['\u2019]$", before)
    if elided is not None:
        return f"{elided.group(1).casefold()}'" in determiners
    word = re.search(r"(\w+)\s+$", before)
    return word is not None and word.group(1).casefold() in determiners


def _lowered(translation: str) -> str:
    if not translation[:1].isupper() or translation[:2].isupper():
        return translation  # already lowercase, or an acronym
    return translation[0].lower() + translation[1:]


def _foreign(
    entry: GlossaryEntry, book_script: str | None, source: str, target: str, detect: Detector
) -> bool:
    term = entry.term
    script = main_script(term)
    if script is not None and book_script is not None and script != book_script:
        return True
    # Detection only for phrases that are not names: a name of several words ("Amadís de
    # Gaula") has no language to detect. A phrase detected as the target language is not
    # trusted either: between close languages (Spanish into Portuguese) that is how the
    # source language itself gets misread, and the phrase would be left untranslated.
    if entry.kind != "term" or len(term.split()) < MIN_PHRASE_WORDS:
        return False
    codes = tuple(sorted({source, target, *_DETECTION_LANGUAGES}))
    detection = detect(term, codes)
    return (
        detection is not None
        and detection.language not in (source, target)
        and detection.confidence >= MIN_DETECTION_CONFIDENCE
    )


def vet_entries(
    entries: Iterable[GlossaryEntry],
    source_texts: Iterable[str],
    *,
    source_language: str,
    target_language: str,
    detect: Detector = detect_among,
) -> tuple[list[GlossaryEntry], list[tuple[GlossaryEntry, str]]]:
    """``(kept, dropped)``: the entries to keep (some of them adjusted, see the module
    docstring) and the ones dropped, each with the reason. ``source_texts`` is the whole
    book's source text, placeholders allowed. Order is preserved."""
    text = "\n".join(strip_placeholders(item) for item in source_texts)
    source, target = primary_subtag(source_language), primary_subtag(target_language)
    book_script = main_script(text)
    determiners = frozenset((*ARTICLES.get(source, ()), *POSSESSIVES.get(source, ())))
    kept: list[GlossaryEntry] = []
    dropped: list[tuple[GlossaryEntry, str]] = []
    for entry in entries:
        matches = _occurrences(entry.term, text)
        if not matches:
            dropped.append((entry, "the term does not occur in the book"))
            continue
        if entry.kind == "term" and len(matches) < MIN_TERM_OCCURRENCES:
            dropped.append((entry, "a common term that occurs only once"))
            continue
        if _foreign(entry, book_script, source, target, detect):
            note = "Written in another language in the original: it stays as written."
            logger.info("vetting: %r stays in the original language", entry.term)
            kept.append(
                entry.model_copy(
                    update={
                        "translation": entry.term,
                        "note": f"{entry.note} {note}".strip(),
                    }
                )
            )
            continue
        if entry.kind == "name" and (
            sum(_follows_article(text, m, determiners) for m in matches)
            >= ARTICLE_SHARE * len(matches)
        ):
            logger.info("vetting: %r is a common noun, not a name", entry.term)
            entry = entry.model_copy(update={"kind": "term"})
            if len(matches) < MIN_TERM_OCCURRENCES:
                dropped.append((entry, "a common term that occurs only once"))
                continue
        if entry.kind == "term" and entry.translation:
            keeps_capital = (source != "de" or target == "de") and _capitalized_mid_sentence(
                text, matches
            )
            lowered = entry.translation if keeps_capital else _lowered(entry.translation)
            if lowered != entry.translation:
                logger.info(
                    "vetting: %r rendered %r, not %r", entry.term, lowered, entry.translation
                )
                entry = entry.model_copy(update={"translation": lowered})
        kept.append(entry)
    return kept, dropped
