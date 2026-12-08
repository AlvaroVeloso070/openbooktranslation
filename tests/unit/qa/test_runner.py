"""Running every QA check."""

from __future__ import annotations

from openbooktranslation.model import InlineSpan
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.qa import (
    CHECK_NAMES,
    CHECKS,
    EMBEDDING_CHECKS,
    QAContext,
    QAInput,
    plain_text,
    run_checks,
)


def test_every_check_is_registered_in_order() -> None:
    # The embedding checks (E17) run over a batch, outside ``run_checks``.
    assert tuple(CHECKS) + EMBEDDING_CHECKS == CHECK_NAMES


def test_run_checks_reports_findings_block_by_block() -> None:
    context = QAContext(
        target_language="pt-BR",
        source_language="en",
        glossary=[GlossaryEntry(term="Grimwood", translation="Bosque Sombrio")],
    )
    good = QAInput("0000-00000", "Grimwood was dark.", "O Bosque Sombrio era escuro.")
    bad = QAInput(
        "0000-00001",
        "In ⟦1⟧Grimwood⟦/1⟧ the old fox slept all winter long.",
        '{"text": "Em"}',
        (InlineSpan(n=1, tag="em"),),
    )

    findings = run_checks([good, bad], context)

    assert {f.block_id for f in findings} == {"0000-00001"}
    assert [f.check for f in findings] == ["placeholders", "length_ratio", "glossary", "artifacts"]


def test_run_checks_without_items() -> None:
    assert run_checks([], QAContext(target_language="de")) == []


def test_plain_text() -> None:
    assert plain_text("  ⟦1⟧a⟦/1⟧\n\tb ⟦⟦c⟧⟧ ") == "a b ⟦c⟧"
