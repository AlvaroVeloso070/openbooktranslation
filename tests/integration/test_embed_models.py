"""Real in-process embedding models (E17), opt-in: ``OBT_EMBED_TESTS=1 uv run pytest -m embed``.

Each registry model is downloaded once into the user's models folder (about 130 MB each).
"""

from __future__ import annotations

import pytest

from openbooktranslation.embeddings.base import cosine
from openbooktranslation.embeddings.onnx import ONNX_MODELS, OnnxEmbedder
from openbooktranslation.pipeline.config import MeaningCheckConfig
from openbooktranslation.qa import QAInput
from openbooktranslation.qa.meaning import check_meaning, resolve_threshold

pytestmark = pytest.mark.embed

SOURCE = (
    "Marta kept her grandmother's letters in a tin box under the bed. "
    "She had never dared to read the last one."
)
FAITHFUL = (
    "Marta guardava as cartas da avó numa caixa de lata debaixo da cama. "
    "Nunca tivera coragem de ler a última."
)
OMITTED = "Marta guardava as cartas da avó numa caixa de lata debaixo da cama."


@pytest.mark.parametrize("name", sorted(ONNX_MODELS))
async def test_a_translation_is_closer_than_an_unrelated_sentence(name: str) -> None:
    embedder = OnnxEmbedder(name)

    english, portuguese, unrelated = await embedder.embed(
        [
            "The train stopped in the middle of the plain.",
            "O trem parou no meio da planície.",
            "As crianças patinavam no rio gelado.",
        ]
    )

    # Judged against the model's own bounds: E5 puts everything in a narrow, high band.
    assert cosine(english, portuguese) >= resolve_threshold(embedder.model_id, MeaningCheckConfig())
    assert cosine(english, unrelated) < cosine(english, portuguese)


@pytest.mark.parametrize("name", sorted(ONNX_MODELS))
async def test_the_meaning_check_flags_a_real_omission(name: str) -> None:
    embedder = OnnxEmbedder(name)
    items = [
        QAInput("0000-00001", SOURCE, FAITHFUL),
        QAInput("0000-00002", SOURCE, OMITTED),
    ]

    findings = await check_meaning(items, embedder, MeaningCheckConfig())

    assert [(f.block_id, f.data["kind"]) for f in findings] == [("0000-00002", "omission")]
