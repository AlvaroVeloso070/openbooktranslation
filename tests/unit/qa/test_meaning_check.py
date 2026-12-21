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
    SHIFT_MARGIN,
    check_meaning,
    resolve_shift_margin,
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


# ---------------------------------------------------------------- shifted blocks

PARAGRAPHS = [
    "The old captain sailed the ship across the northern sea.",
    "Bread rises slowly overnight in a warm kitchen corner.",
    "Children played football in the dusty village square.",
    "Snow covered the mountain pass for three long months.",
    "A violinist tuned her strings before the evening concert.",
]


def positioned(
    translations: list[str], sources: list[str] = PARAGRAPHS, document: int = 0
) -> list[QAInput]:
    return [
        QAInput(f"{document:04d}-{seq:05d}", source, translation, (), (document, seq))
        for seq, (source, translation) in enumerate(zip(sources, translations, strict=True))
    ]


async def test_a_run_of_blocks_translated_as_their_next_neighbour_is_shifted() -> None:
    # Blocks 1-3 hold the translation of the next paragraph (block 4 got its own back).
    translations = [PARAGRAPHS[0], *PARAGRAPHS[2:5], PARAGRAPHS[4]]
    findings = await check(*positioned([f"[pt] {t}" for t in translations]))

    shifted = [f for f in findings if f.check == "alignment"]
    assert [f.block_id for f in shifted] == ["0000-00001", "0000-00002", "0000-00003"]
    first = shifted[0]
    assert (first.check, first.severity) == ("alignment", "error")
    assert first.data["direction"] == "next"
    assert float(str(first.data["neighbour_similarity"])) > float(str(first.data["similarity"]))
    assert first.message == (
        "This translation seems to belong to the next paragraph of the original, not to this "
        "one: the paragraphs around it may be misaligned. Retranslate it."
    )
    # A shifted block gets that finding instead of its sentence findings.
    others = [f.block_id for f in findings if f.check != "alignment"]
    assert not set(others) & {"0000-00001", "0000-00002", "0000-00003"}


async def test_blocks_translated_as_their_previous_neighbour_are_shifted() -> None:
    translations = [PARAGRAPHS[0], PARAGRAPHS[0], PARAGRAPHS[1], PARAGRAPHS[2], PARAGRAPHS[4]]
    findings = await check(*positioned([f"[pt] {t}" for t in translations]))

    shifted = {f.block_id: f.data["direction"] for f in findings if f.check == "alignment"}
    assert shifted == {"0000-00001": "previous", "0000-00002": "previous", "0000-00003": "previous"}


async def test_a_single_block_leaning_on_a_neighbour_is_not_a_shift() -> None:
    translations = [PARAGRAPHS[0], PARAGRAPHS[2], PARAGRAPHS[2], PARAGRAPHS[3], PARAGRAPHS[4]]
    findings = await check(*positioned([f"[pt] {t}" for t in translations]))

    assert [(f.check, f.data["kind"]) for f in findings] == [("meaning", "mismatch")]
    assert findings[0].block_id == "0000-00001"


async def test_blocks_of_another_document_or_without_position_are_not_neighbours() -> None:
    translations = [f"[pt] {t}" for t in (*PARAGRAPHS[1:3], PARAGRAPHS[2])]
    sources = PARAGRAPHS[:3]
    split = [
        *positioned(translations[:2], sources[:2], document=0),
        QAInput("0001-00000", sources[2], translations[2], (), (1, 0)),
    ]
    unpositioned = [
        QAInput(f"0000-0000{i}", s, t)
        for i, (s, t) in enumerate(zip(sources, translations, strict=True))
    ]

    for items in (split, unpositioned):
        findings = await check(*items)
        assert "alignment" not in [f.check for f in findings]


async def test_short_blocks_take_part_in_a_shift() -> None:
    sources = [*PARAGRAPHS[:2], "Captain, sail!", *PARAGRAPHS[2:4]]
    # Block 0 holds block 1's text, block 1 the short line's, the short line block 3's.
    translations = [PARAGRAPHS[1], "Captain, sail!", PARAGRAPHS[2], PARAGRAPHS[2], PARAGRAPHS[3]]
    findings = await check(*positioned([f"[pt] {t}" for t in translations], sources))

    shifted = [f.block_id for f in findings if f.check == "alignment"]
    assert shifted == ["0000-00000", "0000-00001", "0000-00002"]


async def test_a_short_block_alone_is_never_judged() -> None:
    # Too short for the meaning check, and its neighbours lean nowhere: no finding.
    sources = [PARAGRAPHS[0], "Yes.", PARAGRAPHS[1]]
    findings = await check(
        *positioned(["[pt] " + PARAGRAPHS[0], "[pt] Sim.", "[pt] " + PARAGRAPHS[1]], sources)
    )

    assert findings == []


def test_the_shift_margin_is_per_model_family() -> None:
    assert resolve_shift_margin("onnx:multilingual-e5-small@614241f6") == 0.03
    assert resolve_shift_margin("onnx:paraphrase-multilingual-minilm-l12-v2@e8f8c211") == (
        SHIFT_MARGIN
    )
    assert resolve_shift_margin("ollama:bge-m3:latest") == SHIFT_MARGIN
