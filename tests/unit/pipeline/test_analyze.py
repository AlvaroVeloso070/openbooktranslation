"""Analyze stage: sampling, glossary merging, prompts (pure parts)."""

from __future__ import annotations

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from openbooktranslation.model import Block, BlockKind, Book, Document, InlineSpan, make_block_id
from openbooktranslation.pipeline.glossary import GlossaryEntry, merge_glossary
from openbooktranslation.pipeline.prompts import render_analyze_system, render_translate_system
from openbooktranslation.pipeline.stages.analyze import (
    MAX_TERMS,
    MAX_TOTAL_TERMS,
    AnalysisResult,
    batch_samples,
    cap_proposals,
    is_navigation,
    reading_sections,
    render_analyze_user,
    sample_blocks,
    to_entries,
)

from .test_prompts import assert_snapshot

XHTML = "{http://www.w3.org/1999/xhtml}"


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


# ---------------------------------------------------------------- reading sections

LINK = InlineSpan(n=1, tag=f"{XHTML}a", attrs={"href": "ch1.xhtml#c1"})
INNER = InlineSpan(n=2, tag=f"{XHTML}span")
BR = InlineSpan(n=3, tag=f"{XHTML}br", void=True)


def rich(source: str, spans: list[InlineSpan], kind: BlockKind = "paragraph") -> Block:
    return Block(
        id="0001-00000",
        document_href="d1.xhtml",
        seq=0,
        locator="/p[1]",
        kind=kind,
        source=source,
        spans=spans,
        tokens=5,
    )


@pytest.mark.parametrize(
    ("source", "spans", "kind", "expected"),
    [
        ("Chapter 1", [], "toc_label", True),
        ("⟦1⟧Chapter 1⟦/1⟧", [LINK], "list_item", True),
        ("⟦1⟧⟦2⟧Chapter I—The house⟦/2⟧⟦/1⟧⟦3/⟧ — ", [LINK, INNER, BR], "other", True),
        ("See ⟦1⟧chapter 1⟦/1⟧ for more.", [LINK], "paragraph", False),
        ("⟦1⟧Chapter 1⟦/1⟧", [LINK.model_copy(update={"attrs": {"id": "c1"}})], "paragraph", False),
        ("⟦1⟧⟦/1⟧ ", [LINK], "paragraph", False),
        ("Plain text.", [], "paragraph", False),
        ("⟦1⟧Chapter ⟦1", [LINK], "paragraph", False),
    ],
    ids=[
        "toc-label",
        "link-only",
        "nested-link-with-break",
        "text-outside-the-link",
        "anchor-without-href",
        "empty-link",
        "no-links",
        "stray-bracket",
    ],
)
def test_navigation_blocks_are_those_made_only_of_links(
    source: str, spans: list[InlineSpan], kind: BlockKind, expected: bool
) -> None:
    assert is_navigation(rich(source, spans, kind)) is expected


def test_sections_leave_out_navigation_and_split_documents_at_headings() -> None:
    toc = [
        *chapter(0, ["heading"]),
        block(0, 1, 5, "toc_label"),
        block(0, 2, 5, "toc_label"),
        block(0, 3, 5),  # prose next to the entries: the document is kept
    ]
    book = chapter(1, ["heading", "heading", "paragraph", "paragraph", "heading", "paragraph"])
    plain = chapter(2, ["paragraph", "paragraph"])

    sections = reading_sections([toc, [], book, plain])

    assert [[b.id for b in section] for section in sections] == [
        ["0000-00000", "0000-00003"],
        ["0001-00000", "0001-00001", "0001-00002", "0001-00003"],
        ["0001-00004", "0001-00005"],
        ["0002-00000", "0002-00001"],
    ]


def test_a_navigation_only_document_has_no_section() -> None:
    assert reading_sections([[block(0, 0, 5, "toc_label")]]) == []
    nav = [block(0, 0, 5, "heading"), block(0, 1, 5, "toc_label")]  # "Contents" + entries
    assert reading_sections([nav]) == []
    assert reading_sections([[block(0, 0, 5, "heading")]]) == [[block(0, 0, 5, "heading")]]


# ---------------------------------------------------------------- batching


def ids(batches: list[list[Block]]) -> list[list[str]]:
    return [[b.id for b in batch] for batch in batches]


def test_without_a_batch_size_the_sample_is_one_batch() -> None:
    samples = [*chapter(0, ["heading", "paragraph"]), *chapter(1, ["paragraph"])]

    assert ids(batch_samples(samples, None)) == [[b.id for b in samples]]
    assert batch_samples([], None) == []
    assert batch_samples([], 500) == []


def test_whole_chapters_are_grouped_while_they_fit() -> None:
    samples = [block(doc, seq, 100) for doc in range(4) for seq in range(2)]  # 200 per chapter

    batches = batch_samples(samples, 450)

    assert ids(batches) == [
        [make_block_id(doc, seq) for doc in (0, 1) for seq in range(2)],
        [make_block_id(doc, seq) for doc in (2, 3) for seq in range(2)],
    ]


def test_everything_in_one_batch_when_it_fits() -> None:
    samples = [block(doc, 0, 100) for doc in range(3)]

    assert ids(batch_samples(samples, 300)) == [[b.id for b in samples]]


def test_an_oversized_chapter_is_split_between_its_blocks() -> None:
    samples = [block(0, 0, 100), *(block(1, seq, 100) for seq in range(5)), block(2, 0, 100)]

    batches = batch_samples(samples, 250)

    assert ids(batches) == [
        ["0000-00000"],
        ["0001-00000", "0001-00001"],
        ["0001-00002", "0001-00003"],
        ["0001-00004", "0002-00000"],  # the next chapter fills the rest of the last batch
    ]


def test_a_block_larger_than_the_budget_is_a_batch_of_its_own() -> None:
    samples = [block(0, 0, 50), block(1, 0, 900), block(2, 0, 50)]

    assert ids(batch_samples(samples, 100)) == [["0000-00000"], ["0001-00000"], ["0002-00000"]]


@given(
    st.lists(st.lists(st.integers(1, 400), min_size=1, max_size=8), max_size=8),
    st.integers(1, 2000),
)
def test_batching_keeps_every_block_in_order_within_the_budget(
    spec: list[list[int]], batch_tokens: int
) -> None:
    samples = [
        block(doc, seq, tokens)
        for doc, sizes in enumerate(spec)
        for seq, tokens in enumerate(sizes)
    ]

    batches = batch_samples(samples, batch_tokens)

    assert batches == batch_samples(samples, batch_tokens)
    assert [b for batch in batches for b in batch] == samples
    for batch in batches:
        assert batch
        assert len(batch) == 1 or sum(b.tokens for b in batch) <= batch_tokens
    for doc, sizes in enumerate(spec):
        if sum(sizes) <= batch_tokens:  # a chapter that fits is never split
            assert (
                sum(any(b.document_href == f"d{doc}.xhtml" for b in batch) for batch in batches)
                == 1
            )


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

    entries = to_entries(result, "pt-BR")

    assert len(entries) == MAX_TERMS
    assert (entries[0].term, entries[0].kind, entries[0].source, entries[0].note) == (
        "T0",
        "term",
        "analyze",
        "",
    )


def test_proposed_renderings_become_base_forms_and_the_note_keeps_the_proposal() -> None:
    result = AnalysisResult.model_validate(
        {
            "terms": [
                {
                    "term": "Anderer",
                    "translation": "O Outro",
                    "note": "The stranger.",
                    "kind": "name",
                },
                {"term": "Peiper", "translation": "Padre Peiper", "kind": "name"},
                {"term": "Die Keinauge", "translation": "A Sem-Olhos", "kind": "name"},
                {"term": "Amelia", "translation": "Amelia", "kind": "name"},
            ],
            "style_notes": "",
        }
    )

    entries = to_entries(result, "pt-BR")

    assert [(e.term, e.translation) for e in entries] == [
        ("Anderer", "Outro"),
        ("Peiper", "Peiper"),
        ("Die Keinauge", "A Sem-Olhos"),
        ("Amelia", "Amelia"),
    ]
    assert entries[0].note == (
        "The stranger. Proposed as \u201cO Outro\u201d: add articles or titles only where the "
        "sentence or the original calls for them."
    )
    assert entries[1].note.startswith("Proposed as \u201cPadre Peiper\u201d")
    assert entries[2].note == entries[3].note == ""


@pytest.mark.parametrize(
    ("value", "expected"), [("dashes", "dashes"), ("quotes", "quotes"), ("none", None), (3, None)]
)
def test_the_dialogue_style_is_read_leniently(value: object, expected: str | None) -> None:
    result = AnalysisResult.model_validate({"terms": [], "style_notes": "", "dialogue": value})

    assert result.dialogue == expected
    assert AnalysisResult.model_validate({"terms": []}).dialogue is None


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


# ---------------------------------------------------------------- capping (E18-2)


def entries(*spec: tuple[str, str]) -> list[GlossaryEntry]:
    return [
        GlossaryEntry(term=term, translation=term, kind=kind)  # type: ignore[arg-type]
        for term, kind in spec
    ]


def test_proposals_within_the_cap_are_unchanged() -> None:
    items = entries(("A", "name"), ("b", "term"))

    assert cap_proposals(items, 2) == items
    assert MAX_TOTAL_TERMS == 400


def test_the_cap_cuts_terms_from_the_end_first_and_keeps_the_order() -> None:
    items = entries(("A", "name"), ("b", "term"), ("C", "place"), ("d", "term"), ("E", "name"))

    assert [e.term for e in cap_proposals(items, 3)] == ["A", "C", "E"]
    assert [e.term for e in cap_proposals(items, 4)] == ["A", "b", "C", "E"]


def test_the_cap_cuts_names_from_the_end_when_terms_are_not_enough() -> None:
    items = entries(("A", "name"), ("b", "term"), ("C", "place"), ("D", "name"))

    assert [e.term for e in cap_proposals(items, 2)] == ["A", "C"]
