# ruff: noqa: RUF001, RUF002 - Cyrillic letters are the point here
"""Text normalization before embedding (E17).

Embedding models are trained on modern text. A book or an editorial apparatus printed in an
older spelling looks like another language to them, so a faithful translation scores as a
mismatch. On *Смерть Ивана Ильича*, drafts printed in the Russian spelling used before 1918 drew
99 meaning findings in about 130 blocks; with the spelling modernized first, 13.

:func:`normalize_for_embedding` only changes what the model sees: findings still quote the book's
own text. It modernizes **pre-1918 Russian spelling**, and only in a text that shows it (one of
ѣ, ѳ or ѵ, or a word ending in a consonant followed by ъ). Ukrainian, Belarusian, Bulgarian
and modern Russian text has none of these marks, so it is left alone. In particular, Ukrainian і
is never touched.

- ѣ → е, і → и, ѳ → ф, ѵ → и (both cases);
- a ъ that ends a word after a consonant is dropped (``узналъ`` → ``узнал``, ``какъ-то`` →
  ``как-то``); the separating ъ inside a word stays (``объявилъ`` → ``объявил``).

:class:`NormalizingEmbedder` applies it in front of another embedder. Texts are normalized
before the cache sees them, so a normalized text is cached once, under its new spelling.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from openbooktranslation.embeddings.base import Embedder, Vector

_CONSONANTS = "бвгджзклмнпрстфхцчшщ"
_FINAL_HARD_SIGN = re.compile(
    f"(?<=[{_CONSONANTS}{_CONSONANTS.upper()}])[ъЪ](?![а-яёА-ЯЁѣѢіІѳѲѵѴ])"
)
_OLD_LETTERS = re.compile("[ѣѢѳѲѵѴ]")
_OLD_SPELLING = str.maketrans(
    {"ѣ": "е", "Ѣ": "Е", "і": "и", "І": "И", "ѳ": "ф", "Ѳ": "Ф", "ѵ": "и", "Ѵ": "И"}
)


def has_old_russian_spelling(text: str) -> bool:
    """Whether ``text`` shows the Russian spelling used before 1918."""
    return _OLD_LETTERS.search(text) is not None or _FINAL_HARD_SIGN.search(text) is not None


def normalize_for_embedding(text: str) -> str:
    """``text`` as an embedding model should see it (see the module docstring)."""
    if not has_old_russian_spelling(text):
        return text
    return _FINAL_HARD_SIGN.sub("", text.translate(_OLD_SPELLING))


class NormalizingEmbedder:
    """``inner``, fed normalized texts (:func:`normalize_for_embedding`)."""

    def __init__(self, inner: Embedder) -> None:
        self.inner = inner

    @property
    def model_id(self) -> str:
        return self.inner.model_id

    async def embed(self, texts: Sequence[str]) -> list[Vector]:
        return await self.inner.embed([normalize_for_embedding(text) for text in texts])
