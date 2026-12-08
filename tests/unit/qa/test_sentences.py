"""Sentence splitting for the ``meaning`` check (E17)."""

from __future__ import annotations

import pytest

from openbooktranslation.qa.sentences import split_sentences


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "The ship left at dawn. Nobody saw it go! Where did it sail to?",
            ["The ship left at dawn.", "Nobody saw it go!", "Where did it sail to?"],
        ),
        (
            "Mr. Smith met Dr. Jones in town. They talked for hours.",
            ["Mr. Smith met Dr. Jones in town.", "They talked for hours."],
        ),
        (
            "J. R. R. Tolkien wrote the book. It sold millions of copies.",
            ["J. R. R. Tolkien wrote the book.", "It sold millions of copies."],
        ),
        (
            "The rate rose 3.5 percent last year. Prices followed slowly.",
            ["The rate rose 3.5 percent last year.", "Prices followed slowly."],
        ),
        (
            '"Stop the cart!" she cried out loud. "Nobody move at all."',
            ['"Stop the cart!" she cried out loud.', '"Nobody move at all."'],
        ),
        (
            "—Hola, amigo mío —dijo él—. ¿Cómo estás hoy, de verdad?",
            ["—Hola, amigo mío —dijo él—.", "¿Cómo estás hoy, de verdad?"],
        ),
        (
            "He waited for a while... Then the door finally opened.",
            ["He waited for a while...", "Then the door finally opened."],
        ),
        (
            "he said it. and then left without a word.",
            ["he said it. and then left without a word."],
        ),
        (
            "我们明天早上一起去公园散步吧。今天的天气真的非常非常好！",  # noqa: RUF001
            ["我们明天早上一起去公园散步吧。", "今天的天气真的非常非常好！"],  # noqa: RUF001
        ),
        ("One line only", ["One line only"]),
        ("", []),
    ],
)
def test_splits(text: str, expected: list[str]) -> None:
    assert split_sentences(text) == expected


def test_short_fragments_join_their_neighbours() -> None:
    assert split_sentences("Yes. The captain nodded slowly. No. Fine.") == [
        "Yes. The captain nodded slowly. No. Fine."
    ]
    assert split_sentences("The captain nodded slowly. Yes. The crew cheered loudly.") == [
        "The captain nodded slowly. Yes.",
        "The crew cheered loudly.",
    ]
