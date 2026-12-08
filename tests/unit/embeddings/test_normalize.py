# ruff: noqa: RUF001, RUF003 - Cyrillic letters are the point here
"""Text normalization before embedding (E17): pre-1918 Russian spelling, and nothing else."""

from __future__ import annotations

import pytest

from openbooktranslation.embeddings.fake import FakeEmbedder
from openbooktranslation.embeddings.normalize import (
    NormalizingEmbedder,
    has_old_russian_spelling,
    normalize_for_embedding,
)


@pytest.mark.parametrize(
    ("text", "modern"),
    [
        ("Я узналъ о смерти Ивана Ильича въ судѣ.", "Я узнал о смерти Ивана Ильича в суде."),
        ("Онъ объявилъ войну.", "Он объявил войну."),  # the separating ъ stays
        ("какъ-то разъ", "как-то раз"),
        ("Прасковьи Ѳедоровны", "Прасковьи Федоровны"),
        ("ВЪ СУДѢ", "В СУДЕ"),
        ("мiръ и міръ", "мiр и мир"),  # a Latin i is not Cyrillic і
        ("сѵнодъ", "синод"),
    ],
)
def test_old_russian_spelling_is_modernized(text: str, modern: str) -> None:
    assert has_old_russian_spelling(text)
    assert normalize_for_embedding(text) == modern


@pytest.mark.parametrize(
    "text",
    [
        "Он объявил войну.",  # modern Russian
        "Він ішов додому, і це було добре.",  # Ukrainian keeps its і
        "Съм в път към вкъщи.",  # Bulgarian: ъ inside words only
        "Ele calou-se e fez careta.",
        "",
    ],
)
def test_other_text_is_left_alone(text: str) -> None:
    assert not has_old_russian_spelling(text)
    assert normalize_for_embedding(text) == text


async def test_the_normalizing_embedder_feeds_modern_spelling() -> None:
    inner = FakeEmbedder()
    embedder = NormalizingEmbedder(inner)

    [old, modern] = await embedder.embed(["Я узналъ правду.", "Я узнал правду."])

    assert inner.calls == [["Я узнал правду.", "Я узнал правду."]]
    assert old == modern
    assert embedder.model_id == inner.model_id
