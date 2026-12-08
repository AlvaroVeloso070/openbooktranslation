"""QA check: meaning (E17), with the fake embedder (shared words stand for shared meaning)."""

from __future__ import annotations

import pytest

from openbooktranslation.embeddings.fake import FakeEmbedder
from openbooktranslation.pipeline.config import MeaningCheckConfig
from openbooktranslation.qa import QAInput
from openbooktranslation.qa.meaning import (
    DEFAULT_THRESHOLD,
    MAX_FINDINGS_PER_BLOCK,
    MAX_QUOTE_CHARS,
    MODEL_THRESHOLDS,
    check_meaning,
    resolve_threshold,
)

FIRST = "The old captain sailed the ship across the northern sea."
SECOND = "He never came back to his village again."
THIRD = "Bread rises slowly overnight in a warm kitchen corner."
SOURCE = f"{FIRST} {SECOND}"
CONFIG = MeaningCheckConfig()


def item(translation: str, source: str = SOURCE, block_id: str = "0000-00001") -> QAInput:
    return QAInput(block_id=block_id, source=source, translation=translation)


async def check(*items: QAInput, config: MeaningCheckConfig = CONFIG):
    return await check_meaning(items, FakeEmbedder(), config)


async def test_a_faithful_translation_passes() -> None:
    assert await check(item(f"[pt-BR] {FIRST} ⟦1⟧{SECOND}⟦/1⟧")) == []


async def test_an_omitted_sentence_is_flagged() -> None:
    [finding] = await check(item(f"[pt-BR] {FIRST}"))

    assert finding.check == "meaning"
    assert finding.severity == "warning"
    assert finding.data["kind"] == "omission"
    assert finding.data["sentence"] == SECOND
    assert finding.data["threshold"] == MODEL_THRESHOLDS["fake"]
    assert finding.message == (
        f"This sentence of the original seems to be missing from the translation: “{SECOND}”"
    )


async def test_an_added_sentence_is_flagged() -> None:
    [finding] = await check(item(f"{FIRST} {SECOND} {THIRD}"))

    assert finding.data["kind"] == "addition"
    assert finding.data["sentence"] == THIRD
    assert "does not seem to be in the original" in finding.message


async def test_split_and_merged_sentences_still_match() -> None:
    # One source sentence rendered as two (and two as one) is not an omission.
    split = item(
        "The old captain sailed the ship. Across the northern sea he went.",
        f"{FIRST} {SECOND}",
        block_id="0000-00001",
    )
    merged = item(f"{FIRST[:-1]}, and {SECOND[0].lower()}{SECOND[1:]}", block_id="0000-00002")

    findings = await check(split, merged)

    # Only SECOND, which `split` really leaves out.
    assert [(f.block_id, f.data["kind"], f.data["sentence"]) for f in findings] == [
        ("0000-00001", "omission", SECOND)
    ]


async def test_single_sentences_that_differ_are_a_mismatch() -> None:
    [finding] = await check(item(THIRD, source=FIRST))

    assert finding.data["kind"] == "mismatch"
    assert finding.data["sentence"] == FIRST
    assert finding.message == (
        f"The translation of this sentence does not seem to say the same: “{FIRST}”"
    )


async def test_a_dropped_sentence_cannot_hide_behind_a_neighbour_on_the_same_topic() -> None:
    # The middle sentence shares most words with the last one, but that translation sentence
    # already belongs to the last source sentence: aligning in order leaves the middle one out.
    source = (
        "The captain walked to the harbour at dawn. "
        "The captain talked to the old sailors about the storm. "
        "The old sailors talked about the storm all night."
    )
    translation = (
        "[pt] The captain walked to the harbour at dawn. "
        "The old sailors talked about the storm all night."
    )

    [finding] = await check(item(translation, source=source))

    assert finding.data["kind"] == "omission"
    assert finding.data["sentence"] == "The captain talked to the old sailors about the storm."
    assert float(str(finding.data["similarity"])) > MODEL_THRESHOLDS["fake"]  # the topic matches


async def test_short_untranslated_and_empty_blocks_are_skipped() -> None:
    findings = await check(
        item("Something else entirely here.", source="Chapter one"),
        item(SOURCE),  # identical: the untranslated check reports it
        item(""),
    )
    assert findings == []


async def test_at_most_a_few_findings_per_block_worst_first() -> None:
    source = " ".join(f"Sentence number {word} talks about {word} things." for word in "abcdef")
    translation = "[pt-BR] Completely unrelated words go here now."

    findings = await check(item(translation, source=source))

    assert len(findings) == MAX_FINDINGS_PER_BLOCK
    similarities = [float(str(f.data["similarity"])) for f in findings]
    assert similarities == sorted(similarities)


async def test_long_sentences_are_quoted_shortened() -> None:
    long_sentence = "The " + " ".join(f"word{index}" for index in range(60)) + "."
    [finding] = await check(item(f"[pt-BR] {FIRST}", source=f"{FIRST} {long_sentence}"))

    quote = finding.message.split("“", 1)[1].rstrip("”")
    assert len(quote) == MAX_QUOTE_CHARS
    assert quote.endswith("…")
    assert finding.data["sentence"] == long_sentence


async def test_the_configured_threshold_applies() -> None:
    close = item(f"[pt-BR] {FIRST[:-1]} today.", source=FIRST)

    assert await check(close) == []
    [finding] = await check(close, config=MeaningCheckConfig(min_similarity=0.99))
    assert finding.data["kind"] == "mismatch"
    assert finding.data["threshold"] == 0.99


# ---------------------------------------------------------------- thresholds


@pytest.mark.parametrize(
    ("model_id", "family"),
    [
        ("onnx:multilingual-e5-small@614241f6", "onnx:multilingual-e5-small"),
        (
            "onnx:paraphrase-multilingual-minilm-l12-v2@e8f8c211",
            "onnx:paraphrase-multilingual-minilm-l12-v2",
        ),
        ("ollama:bge-m3", "ollama:bge-m3"),
        ("ollama:bge-m3:latest", "ollama:bge-m3"),
        ("ollama:qwen3-embedding:0.6b", "ollama:qwen3-embedding"),
        ("fake:256", "fake"),
    ],
)
def test_thresholds_are_found_by_model_family(model_id: str, family: str) -> None:
    assert resolve_threshold(model_id, CONFIG) == MODEL_THRESHOLDS[family]


def test_unknown_models_get_the_default_and_the_setting_wins() -> None:
    assert resolve_threshold("ollama:something-new", CONFIG) == DEFAULT_THRESHOLD
    assert resolve_threshold("fake:8", MeaningCheckConfig(min_similarity=0.2)) == 0.2
