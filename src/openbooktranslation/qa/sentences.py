# ruff: noqa: RUF001, RUF002 - the punctuation of other scripts is the point here
"""Split plain text into sentences, for the ``meaning`` check (E17).

A rule-based splitter that is good enough to compare a passage with its translation:

- a sentence ends at ``.``, ``!``, ``?`` or ``…`` (closing quotes and brackets stay with it)
  followed by whitespace and a capital letter, a digit, an opening quote, a dash or an
  inverted ``¿``/``¡``; or at ``。``, ``！``, ``？`` (scripts without spaces);
- a period after a common abbreviation (``Mr.``, ``Dr.``, ``Sra.``) or a single letter (initials
  such as ``J. R. R.``) does not end a sentence;
- fragments shorter than :data:`MIN_SENTENCE_CHARS` are joined to the previous sentence (or
  the next one, at the start), so ``"Yes."`` does not count as a sentence on its own.
"""

from __future__ import annotations

import re

MIN_SENTENCE_CHARS = 12

_LATIN_END = re.compile(r"[.!?…]+[\"'”’»)\]]*(?=\s+(\S))")
_CJK_END = re.compile(r"[。！？]+[」』”’）]*")
_OPENERS = frozenset("\"'“‘«([¿¡—–-")
_ABBREVIATIONS = frozenset(
    {
        *("mr", "mrs", "ms", "dr", "prof", "sr", "sra", "srta", "st", "jr", "vs", "etc"),
        *("ex", "fig", "no", "nº", "vol", "pp", "p", "cf", "ca", "approx", "av", "dra"),
        *("profa", "sto", "sta"),
    }
)


def _ends_sentence(text: str, end: int, next_char: str) -> bool:
    if not (next_char.isupper() or next_char.isdigit() or next_char in _OPENERS):
        return False
    if text[end - 1] != "." or text[end - 2 : end] == "..":
        return True
    word = re.search(r"(\w+)\.$", text[:end])
    if word is None:
        return True
    token = word[1]
    return not (len(token) == 1 or token.casefold() in _ABBREVIATIONS)


def _raw_split(text: str) -> list[str]:
    pieces: list[str] = []
    start = 0
    for match in _LATIN_END.finditer(text):
        end = match.end()
        if _ends_sentence(text, len(text[:end].rstrip("\"'”’»)]")), match[1]):
            pieces.append(text[start:end])
            start = end
    pieces.append(text[start:])
    sentences: list[str] = []
    for piece in pieces:
        cut = 0
        for match in _CJK_END.finditer(piece):
            sentences.append(piece[cut : match.end()])
            cut = match.end()
        sentences.append(piece[cut:])
    return [sentence.strip() for sentence in sentences if sentence.strip()]


def split_sentences(text: str) -> list[str]:
    """The sentences of ``text`` (plain text: no placeholders), short fragments merged."""
    merged: list[str] = []
    for sentence in _raw_split(text.strip()):
        if merged and min(len(sentence), len(merged[-1])) < MIN_SENTENCE_CHARS:
            merged[-1] = f"{merged[-1]} {sentence}"
        else:
            merged.append(sentence)
    return merged
