"""Analyze stage: sampling, glossary merging, prompts (pure parts)."""

from __future__ import annotations

import json

from hypothesis import given
from hypothesis import strategies as st

from openbooktranslation.model import Block, BlockKind, Book, Document, make_block_id
from openbooktranslation.pipeline.glossary import GlossaryEntry, merge_glossary
from openbooktranslation.pipeline.prompts import render_analyze_system, render_translate_system
from openbooktranslation.pipeline.stages.analyze import (
    MAX_TERMS,
    AnalysisResult,
    render_analyze_user,
    sample_blocks,
    to_entries,
)

from .test_prompts import assert_snapshot


def block(doc: int, seq: int, tokens: int, kind: BlockKind = "paragraph") -> Block:
    return Block(
        id=make_block_id(doc, seq),
        document_href=f"d{doc}.xhtml",
        seq=seq,
        locator=f"/p[{seq + 1}]",
        kind=kind,
        source=f"text {doc}.{seq}",
        tokens=tokens,
    )


def chapter(doc: int, kinds: list[BlockKind], tokens: int = 100) -> list[Block]:
    return [block(doc, seq, tokens, kind) for seq, kind in enumerate(kinds)]


# ---------------------------------------------------------------- sampling


def test_sampling_takes_the_opening_blocks_and_every_heading() -> None:
    doc = chapter(0, ["heading", "paragraph", "paragraph", "paragraph", "heading", "paragraph"])

    picked = sample_blocks([doc], sample_tokens=250, max_total_tokens=10_000)

    assert [b.id for b in picked] == ["0000-00000", "0000-00001", "0000-00004"]


def test_the_first_block_is_always_taken() -> None:
    doc = chapter(0, ["paragraph", "paragraph"], tokens=5000)

    assert [b.id for b in sample_blocks([doc], sample_tokens=100, max_total_tokens=200)] == [
        "0000-00000"
    ]


def test_the_total_budget_is_shared_between_documents() -> None:
    documents = [chapter(doc, ["paragraph"] * 5) for doc in range(4)]

    picked = sample_blocks(documents, sample_tokens=500, max_total_tokens=800)

    # 800 / 4 documents = 200 tokens each: two blocks of 100 per document.
    assert [b.id for b in picked] == [
        make_block_id(doc, seq) for doc in range(4) for seq in range(2)
    ]


def test_empty_documents_are_skipped() -> None:
    documents = [[], chapter(1, ["heading", "paragraph"]), []]

    picked = sample_blocks(documents, sample_tokens=50, max_total_tokens=1000)

    assert [b.id for b in picked] == ["0001-00000"]
    assert sample_blocks([[], []], sample_tokens=50, max_total_tokens=1000) == []


@given(
    st.lists(
        st.lists(
            st.tuples(st.integers(1, 400), st.sampled_from(["heading", "paragraph"])),
            max_size=12,
        ),
        max_size=6,
    ),
    st.integers(50, 2000),
    st.integers(100, 5000),
)
def test_sampling_is_deterministic_ordered_and_keeps_headings(
    spec: list[list[tuple[int, str]]], sample_tokens: int, max_total: int
) -> None:
    documents = [
        [block(doc, seq, tokens, kind) for seq, (tokens, kind) in enumerate(blocks)]  # type: ignore[arg-type]
        for doc, blocks in enumerate(spec)
    ]
    first = sample_blocks(documents, sample_tokens=sample_tokens, max_total_tokens=max_total)
    second = sample_blocks(documents, sample_tokens=sample_tokens, max_total_tokens=max_total)

    assert first == second
    order = [(b.document_href, b.seq) for b in first]
    assert order == sorted(order, key=lambda item: (int(item[0][1:-6]), item[1]))
    headings = {b.id for doc in documents for b in doc if b.kind == "heading"}
    assert headings <= {b.id for b in first}
    for doc in documents:
        if doc:
            assert doc[0] in first


# ---------------------------------------------------------------- glossary merge


def test_merging_keeps_user_entries_and_marks_new_ones() -> None:
    user = [
        GlossaryEntry(term="Fox", translation="Raposa", note="mine"),
        GlossaryEntry(term="Grapes", translation="Uvas", source="analyze"),
    ]
    proposed = [
        GlossaryEntry(term="fox", translation="Zorro", kind="name"),
        GlossaryEntry(term="Hare", translation="Lebre", kind="name"),
        GlossaryEntry(term="HARE", translation="Coelho", kind="name"),
        GlossaryEntry(term="Vineyard", translation="Vinhedo", kind="place"),
    ]

    merged, added = merge_glossary(user, proposed)

    assert merged[:2] == user
    assert [(e.term, e.translation, e.source) for e in added] == [
        ("Hare", "Lebre", "analyze"),
        ("Vineyard", "Vinhedo", "analyze"),
    ]
    assert merged[2:] == added


def test_proposed_terms_become_analyze_entries() -> None:
    result = AnalysisResult.model_validate(
        {
            "terms": [
                {"term": f" T{i} ", "translation": "x", "kind": "term"}
                for i in range(MAX_TERMS + 5)
            ],
            "style_notes": "",
        }
    )

    entries = to_entries(result)

    assert len(entries) == MAX_TERMS
    assert (entries[0].term, entries[0].kind, entries[0].source, entries[0].note) == (
        "T0",
        "term",
        "analyze",
        "",
    )


def test_glossary_file_format_is_unchanged_for_user_entries() -> None:
    entry = GlossaryEntry(term="Fox", translation="Raposa")
    analyzed = GlossaryEntry(term="Hare", translation="Lebre", kind="name", source="analyze")

    assert entry.model_dump(exclude_defaults=True) == {"term": "Fox", "translation": "Raposa"}
    assert analyzed.model_dump(exclude_defaults=True) == {
        "term": "Hare",
        "translation": "Lebre",
        "kind": "name",
        "source": "analyze",
    }


# ---------------------------------------------------------------- prompts


def test_analyze_prompt_snapshot() -> None:
    text = render_analyze_system(
        source_language="en", target_language="pt-BR", style_prompt="Keep it archaic."
    )

    assert_snapshot("analyze.txt", text)
    assert '"kind": "name"' in text
    assert "Keep it archaic." in text
    assert "known_terms" in text


def test_analyze_prompt_without_source_language() -> None:
    text = render_analyze_system(source_language="auto", target_language="de", max_terms=7)

    assert "from its original language into de" in text
    assert "at most 7 terms" in text
    assert "style instructions" not in text


def test_style_notes_reach_the_translate_prompt() -> None:
    notes = "A wry, old-fashioned narrator; keep the formal 'o senhor'."
    text = render_translate_system(
        source_language="en", target_language="pt-BR", style_notes=f"  {notes}\n"
    )

    assert_snapshot("translate_style_notes.txt", text)
    assert f"Style notes from an analysis of the whole book:\n{notes}\n" in text


def test_analyze_user_message_groups_samples_by_chapter() -> None:
    first = [block(0, 0, 10, "heading"), block(0, 1, 10)]
    second = [block(1, 0, 10)]
    book = Book(
        format="epub",
        title="T",
        documents=[
            Document(index=0, href="d0.xhtml", title="One", blocks=first),
            Document(index=1, href="d1.xhtml", title=None, blocks=second),
        ],
    )
    samples = [*first, second[0].model_copy(update={"source": "⟦1⟧Bold⟦/1⟧  text\n here"})]

    payload = json.loads(render_analyze_user(book, samples, ["Fox"]))

    assert payload == {
        "known_terms": ["Fox"],
        "chapters": [
            {"title": "One", "text": ["text 0.0", "text 0.1"]},
            {"title": "", "text": ["Bold text here"]},
        ],
    }
