"""Repository: QA findings, review revisions and the analysis timestamp (E07)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from openbooktranslation.qa import Finding
from openbooktranslation.storage.errors import UnknownBlockError
from openbooktranslation.storage.repository import (
    ANY_CHECK,
    Repository,
    RevisionNote,
    TranslationStatus,
    merge_revision_notes,
)

S = TranslationStatus


def finding(block_id: str, check: str = "length_ratio", severity: str = "warning") -> Finding:
    return Finding.model_validate(
        {"block_id": block_id, "check": check, "severity": severity, "message": f"{check} m"}
    )


async def translate(repo: Repository, texts: dict[str, str]) -> int:
    job = (await repo.create_job({"engine": "fake"})).id
    await repo.mark_in_progress(list(texts), job)
    await repo.save_translations(texts, "fake", "m", job)
    return job


# ---------------------------------------------------------------- findings


async def test_replace_findings_replaces_only_the_checked_blocks(repo: Repository) -> None:
    await repo.replace_findings(
        ["0000-00001", "0000-00002"],
        [finding("0000-00001"), finding("0000-00002", "glossary"), finding("0000-00002")],
    )
    await repo.replace_findings(["0000-00002", "0001-00001"], [finding("0001-00001", "artifacts")])

    by_block = await repo.findings_for(["0000-00001", "0000-00002", "0001-00001", "0001-00002"])

    assert {key: [f.check for f in value] for key, value in by_block.items()} == {
        "0000-00001": ["length_ratio"],
        "0001-00001": ["artifacts"],
    }
    assert by_block["0001-00001"][0].document_idx == 1


async def test_replace_findings_rejects_findings_of_unchecked_blocks(repo: Repository) -> None:
    with pytest.raises(ValueError, match="not checked"):
        await repo.replace_findings(["0000-00001"], [finding("0000-00002")])


async def test_replace_findings_rejects_unknown_blocks(repo: Repository) -> None:
    with pytest.raises(UnknownBlockError):
        await repo.replace_findings(["9999-00000"], [])


async def test_findings_listing_filters_and_paginates(repo: Repository) -> None:
    await repo.replace_findings(
        ["0000-00001", "0000-00002", "0001-00001"],
        [
            finding("0001-00001", "artifacts", "error"),
            finding("0000-00002", "glossary"),
            finding("0000-00001"),
            finding("0000-00002"),
        ],
    )

    items, total = await repo.findings()
    assert total == 4
    assert [(f.block_id, f.check) for f in items] == [
        ("0000-00001", "length_ratio"),
        ("0000-00002", "glossary"),
        ("0000-00002", "length_ratio"),
        ("0001-00001", "artifacts"),
    ]
    page, total = await repo.findings(offset=1, limit=2)
    assert total == 4
    assert [f.block_id for f in page] == ["0000-00002", "0000-00002"]
    assert (await repo.findings(document_idx=1))[1] == 1
    assert (await repo.findings(check="length_ratio"))[1] == 2
    errors, count = await repo.findings(severity="error")
    assert count == 1
    assert errors[0].message == "artifacts m"


async def test_finding_summary(repo: Repository) -> None:
    await repo.replace_findings(
        ["0000-00001", "0000-00002", "0001-00001"],
        [
            finding("0000-00001"),
            finding("0000-00002"),
            finding("0000-00002", "glossary"),
            finding("0001-00001", "artifacts", "error"),
        ],
    )

    overall = await repo.finding_summary()
    first = await repo.finding_summary(0)

    assert (overall.total, overall.blocks) == (4, 3)
    assert overall.by_severity == {"warning": 3, "error": 1}
    assert first.by_check == {"length_ratio": 2, "glossary": 1}
    assert (await repo.finding_summary(5)).total == 0


async def test_block_listing_filters_by_check(repo: Repository) -> None:
    await repo.replace_findings(
        ["0000-00001", "0000-00002"],
        [finding("0000-00001"), finding("0000-00002", "glossary")],
    )

    any_check = await repo.blocks(0, check=ANY_CHECK)
    glossary = await repo.blocks(0, check="glossary")

    assert [b.id for b in any_check] == ["0000-00001", "0000-00002"]
    assert [b.id for b in glossary] == ["0000-00002"]
    assert await repo.count_blocks(0, check=ANY_CHECK) == 2
    assert await repo.count_blocks(0, S.PENDING, check="glossary") == 1
    assert await repo.count_blocks(0, S.DONE, check="glossary") == 0
    assert await repo.count_blocks(0) == 3


async def test_new_translations_and_edits_drop_stale_findings(repo: Repository) -> None:
    await repo.replace_findings(
        ["0000-00001", "0000-00002"], [finding("0000-00001"), finding("0000-00002")]
    )

    await translate(repo, {"0000-00001": "Alfa."})
    await repo.edit_translation("0000-00002", "Beta ⟦1⟧negrito⟦/1⟧.")

    assert await repo.findings_for(["0000-00001", "0000-00002"]) == {}


async def test_translated_blocks(repo: Repository) -> None:
    await translate(repo, {"0000-00001": "Alfa.", "0001-00001": "Gama."})
    await repo.edit_translation("0001-00002", "Delta!")

    everything = await repo.translated_blocks()
    second = await repo.translated_blocks(scope=[1])
    chosen = await repo.translated_blocks(block_ids=["0001-00002", "0000-00000"])

    assert [b.id for b in everything] == ["0000-00001", "0001-00001", "0001-00002"]
    assert [b.id for b in second] == ["0001-00001", "0001-00002"]
    assert [b.id for b in chosen] == ["0001-00002"]


# ---------------------------------------------------------------- revisions


async def test_revise_translations_records_revisions(repo: Repository) -> None:
    job = await translate(repo, {"0000-00001": "Alfa.", "0000-00002": "Beta ⟦1⟧b⟦/1⟧."})
    await repo.replace_findings(["0000-00001"], [finding("0000-00001")])

    revised = await repo.revise_translations(
        {"0000-00001": ("Alfa.", "Alfa!"), "0000-00002": ("stale text", "Beta!")},
        "fake",
        "m2",
        job,
    )

    assert revised == ["0000-00001"]
    block = await repo.get_block("0000-00001")
    assert (block.translation, block.status, block.model) == ("Alfa!", S.DONE, "m2")
    assert (await repo.get_block("0000-00002")).translation == "Beta ⟦1⟧b⟦/1⟧."
    assert await repo.findings_for(["0000-00001"]) == {}
    revisions = await repo.revisions_for(["0000-00001", "0000-00002"])
    assert list(revisions) == ["0000-00001"]
    [revision] = revisions["0000-00001"]
    assert (revision.old_text, revision.new_text, revision.job_id) == ("Alfa.", "Alfa!", job)
    assert await repo.revised_in_job(job) == {"0000-00001"}
    assert await repo.revised_in_job(job + 1) == set()


async def test_revisions_never_touch_edited_blocks(repo: Repository) -> None:
    await repo.edit_translation("0000-00001", "Mine.")

    revised = await repo.revise_translations(
        {"0000-00001": ("Mine.", "Theirs.")}, "fake", None, None
    )

    assert revised == []
    block = await repo.get_block("0000-00001")
    assert (block.translation, block.status) == ("Mine.", S.EDITED)
    assert await repo.revisions_for(["0000-00001"]) == {}


async def test_revisions_are_listed_newest_first(repo: Repository) -> None:
    await translate(repo, {"0000-00001": "a"})
    await repo.revise_translations({"0000-00001": ("a", "b")}, "fake", None, None)
    await repo.revise_translations({"0000-00001": ("b", "c")}, "fake", None, None)

    revisions = (await repo.revisions_for(["0000-00001"]))["0000-00001"]

    assert [(r.old_text, r.new_text) for r in revisions] == [("b", "c"), ("a", "b")]
    assert await repo.blocks(0, revised=True) == [await repo.get_block("0000-00001")]
    assert len(await repo.blocks(0, revised=False)) == 2
    assert await repo.count_blocks(0, revised=True) == 1


async def test_a_revision_records_why_it_was_made(repo: Repository) -> None:
    """E18-3: the category, severity and reason of the edits a revision applied."""
    await translate(repo, {"0000-00001": "a", "0000-00002": "x"})
    notes = {
        "0000-00001": [
            RevisionNote(category="grammar", severity="minor", reason="Concordância."),
            RevisionNote(category="omission", severity="critical", reason="Falta uma frase."),
            RevisionNote(category="grammar", severity="major", reason="Concordância."),
        ]
    }

    await repo.revise_translations(
        {"0000-00001": ("a", "b"), "0000-00002": ("x", "y")}, "fake", None, None, notes
    )

    revisions = await repo.revisions_for(["0000-00001", "0000-00002"])
    [revision] = revisions["0000-00001"]
    assert (revision.category, revision.severity) == ("grammar, omission", "critical")
    assert revision.reason == "Concordância.\nFalta uma frase."
    [plain] = revisions["0000-00002"]  # no notes: nothing recorded
    assert (plain.category, plain.severity, plain.reason) == (None, None, None)


def test_merging_revision_notes() -> None:
    assert merge_revision_notes([]) == (None, None, None)
    one = RevisionNote(category="addition", severity="major")
    assert merge_revision_notes([one]) == ("addition", "major", None)
    odd = RevisionNote(category="", severity="unheard-of", reason="r")
    assert merge_revision_notes([odd, one]) == ("addition", "major", "r")


async def test_revise_unknown_block(repo: Repository) -> None:
    with pytest.raises(UnknownBlockError):
        await repo.revise_translations({"9999-00000": ("a", "b")}, "fake", None, None)


# ---------------------------------------------------------------- analysis


async def test_analyzed_at_round_trip(repo: Repository) -> None:
    assert (await repo.project_info()).analyzed_at is None
    when = datetime(2026, 12, 4, 10, 30, tzinfo=UTC)

    await repo.set_analyzed_at(when)
    assert (await repo.project_info()).analyzed_at == when

    await repo.set_analyzed_at(None)
    assert (await repo.project_info()).analyzed_at is None
