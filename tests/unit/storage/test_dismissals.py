"""Repository: finding data and dismissals (E12-6)."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from openbooktranslation.qa import Finding
from openbooktranslation.storage.db import connect, text_hash
from openbooktranslation.storage.errors import UnknownBlockError
from openbooktranslation.storage.repository import ANY_CHECK, Repository

from .test_quality_repository import translate

A, B, C = "0000-00001", "0000-00002", "0001-00001"


def finding(block_id: str, check: str = "length_ratio", **data: object) -> Finding:
    return Finding.model_validate(
        {
            "block_id": block_id,
            "check": check,
            "severity": "warning",
            "message": f"{check} message",
            "data": data,
        }
    )


@pytest.fixture
async def checked(repo: Repository) -> Repository:
    """Three translated blocks: A and B with a length finding, B also a glossary one."""
    await translate(repo, {A: "Alfa.", B: "Beta ⟦1⟧negrito⟦/1⟧.", C: "Gama."})
    await repo.replace_findings(
        [A, B, C],
        [
            finding(A, ratio=0.3, min=0.5, max=2.0),
            finding(B),
            finding(B, "glossary", term="Beta", rendering="Bê"),
        ],
    )
    return repo


async def _dismissed(repo: Repository) -> dict[tuple[str, str], bool]:
    found = await repo.findings_for([A, B, C])
    return {(f.block_id, f.check): f.dismissed for records in found.values() for f in records}


def test_text_hash() -> None:
    assert text_hash(None) is None
    assert text_hash("Alfa.") == text_hash("Alfa.") != text_hash("Alfa!")
    assert len(text_hash("") or "") == 64


async def test_finding_data_round_trips(checked: Repository) -> None:
    found = await checked.findings_for([A, B])
    assert found[A][0].data == {"ratio": 0.3, "min": 0.5, "max": 2.0}
    assert found[B][1].data == {"term": "Beta", "rendering": "Bê"}
    assert found[B][0].data == {}


async def test_dismiss_and_undismiss(checked: Repository) -> None:
    assert await checked.dismiss_finding(A, "length_ratio") is True
    assert await checked.dismiss_finding(A, "length_ratio") is True  # idempotent
    assert await _dismissed(checked) == {
        (A, "length_ratio"): True,
        (B, "length_ratio"): False,
        (B, "glossary"): False,
    }
    assert await checked.undismiss_finding(A, "length_ratio") is True
    assert await checked.undismiss_finding(A, "length_ratio") is False
    assert not any((await _dismissed(checked)).values())


async def test_only_an_existing_finding_of_a_translated_block_can_be_dismissed(
    checked: Repository,
) -> None:
    assert await checked.dismiss_finding(A, "glossary") is False  # no such finding
    assert await checked.dismiss_finding(C, "length_ratio") is False
    await checked.replace_findings(["0000-00000"], [finding("0000-00000")])
    assert await checked.dismiss_finding("0000-00000", "length_ratio") is False  # no text
    with pytest.raises(UnknownBlockError):
        await checked.dismiss_finding("9999-00000", "length_ratio")
    with pytest.raises(UnknownBlockError):
        await checked.undismiss_finding("9999-00000", "length_ratio")


async def test_counts_and_filters_leave_dismissed_findings_out(checked: Repository) -> None:
    await checked.dismiss_finding(A, "length_ratio")
    await checked.dismiss_finding(B, "glossary")

    summary = await checked.finding_summary()
    assert (summary.total, summary.blocks, summary.by_check) == (1, 1, {"length_ratio": 1})
    everything = await checked.finding_summary(include_dismissed=True)
    assert (everything.total, everything.blocks) == (3, 2)
    assert (await checked.finding_summary(0)).total == 1

    items, total = await checked.findings()
    assert ([(f.block_id, f.check) for f in items], total) == ([(B, "length_ratio")], 1)
    items, total = await checked.findings(include_dismissed=True)
    assert total == 3
    assert [f.dismissed for f in items] == [True, False, True]
    assert (await checked.findings(check="glossary"))[1] == 0

    assert [b.id for b in await checked.blocks(0, check=ANY_CHECK)] == [B]
    assert [b.id for b in await checked.blocks(0, check="glossary")] == []
    assert await checked.count_blocks(0, check=ANY_CHECK) == 1
    assert await checked.count_blocks(0, check=ANY_CHECK, include_dismissed=True) == 2
    glossary = await checked.blocks(0, check="glossary", include_dismissed=True)
    assert [b.id for b in glossary] == [B]


async def test_a_dismissal_survives_a_qa_rerun(checked: Repository) -> None:
    await checked.dismiss_finding(A, "length_ratio")
    await checked.replace_findings([A], [finding(A, ratio=0.3, min=0.5, max=2.0)])
    assert (await _dismissed(checked))[(A, "length_ratio")] is True


async def test_an_edit_makes_a_dismissal_lapse(checked: Repository) -> None:
    await checked.dismiss_finding(A, "length_ratio")
    await checked.edit_translation(A, "Alfa, editado.")
    await checked.replace_findings([A], [finding(A)])  # still too short, say
    assert (await _dismissed(checked))[(A, "length_ratio")] is False


async def test_a_new_translation_makes_a_dismissal_lapse(checked: Repository) -> None:
    await checked.dismiss_finding(A, "length_ratio")
    await checked.requeue([A])
    await translate(checked, {A: "Alfa de novo."})
    await checked.replace_findings([A], [finding(A)])
    assert (await _dismissed(checked))[(A, "length_ratio")] is False


async def test_a_revision_makes_a_dismissal_lapse(checked: Repository) -> None:
    await checked.dismiss_finding(B, "glossary")
    await checked.revise_translations({B: ("Beta ⟦1⟧negrito⟦/1⟧.", "Bê.")}, "fake", "m", None)
    await checked.replace_findings([B], [finding(B, "glossary")])
    assert (await _dismissed(checked))[(B, "glossary")] is False


async def test_a_dismissal_only_holds_for_the_text_it_was_made_for(
    checked: Repository,
) -> None:
    await checked.dismiss_finding(A, "length_ratio")
    with closing(connect(checked.path)) as conn:  # a change that bypasses the repository
        conn.execute("UPDATE translations SET text = 'Outro.' WHERE block_id = ?", (A,))
    assert (await _dismissed(checked))[(A, "length_ratio")] is False
    with closing(connect(checked.path)) as conn:
        conn.execute("UPDATE translations SET text = 'Alfa.' WHERE block_id = ?", (A,))
    assert (await _dismissed(checked))[(A, "length_ratio")] is True


def test_the_hash_function_is_only_on_our_connections(checked: Repository) -> None:
    with closing(sqlite3.connect(checked.path)) as conn, pytest.raises(sqlite3.OperationalError):
        conn.execute("SELECT obt_text_hash('x')")


# ------------------------------------------------- the LLM review's false alarms


async def test_review_dismissals_record_who_and_why(checked: Repository) -> None:
    job = (await checked.create_job({})).id
    alarms = {B: ("Beta ⟦1⟧negrito⟦/1⟧.", {"glossary": "Not this sense.", "artifacts": "?"})}

    assert await checked.review_dismissals(alarms, "fake", "m", job) == [B]

    assert await _dismissed(checked) == {
        (A, "length_ratio"): False,
        (B, "length_ratio"): False,
        (B, "glossary"): True,  # artifacts: no such finding, nothing written
    }
    [glossary] = [f for f in (await checked.findings_for([B]))[B] if f.check == "glossary"]
    assert glossary.dismissal is not None
    assert glossary.dismissal.model_dump(exclude={"created_at"}) == {
        "by": "review",
        "reason": "Not this sense.",
        "engine": "fake",
        "model": "m",
        "job_id": job,
    }
    assert await checked.revised_in_job(job) == {B}
    assert await checked.revised_in_job(job + 1) == set()


async def test_review_dismissals_need_the_text_the_reviewer_saw(checked: Repository) -> None:
    await checked.edit_translation(A, "Alfa.")  # edited: the reviewer never changes those
    await checked.replace_findings([A], [finding(A)])
    alarms = {
        A: ("Alfa.", {"length_ratio": "fine"}),
        B: ("Some other text.", {"glossary": "fine"}),
    }
    assert await checked.review_dismissals(alarms, "fake", None, None) == []
    assert not any((await _dismissed(checked)).values())
    with pytest.raises(UnknownBlockError):
        await checked.review_dismissals({"9999-00000": ("x", {})}, "fake", None, None)


async def test_a_users_dismissal_is_kept_and_wins(checked: Repository) -> None:
    await checked.dismiss_finding(B, "glossary")
    alarms = {B: ("Beta ⟦1⟧negrito⟦/1⟧.", {"glossary": "fine"})}
    assert await checked.review_dismissals(alarms, "fake", "m", None) == []
    [user] = [f for f in (await checked.findings_for([B]))[B] if f.check == "glossary"]
    assert user.dismissal is not None
    assert user.dismissal.by == "user"

    await checked.undismiss_finding(B, "glossary")
    assert await checked.review_dismissals(alarms, "fake", "m", None) == [B]
    await checked.dismiss_finding(B, "glossary")  # the user confirms it: now theirs
    [mine] = [f for f in (await checked.findings_for([B]))[B] if f.check == "glossary"]
    assert mine.dismissal is not None
    assert (mine.dismissal.by, mine.dismissal.reason, mine.dismissal.model) == ("user", None, None)


async def test_a_lapsed_dismissal_is_replaced_by_the_reviews(checked: Repository) -> None:
    await checked.dismiss_finding(A, "length_ratio")
    with closing(connect(checked.path)) as conn:  # the text changed behind the repository
        conn.execute("UPDATE translations SET text = 'Alfa!' WHERE block_id = ?", (A,))
    assert await checked.review_dismissals(
        {A: ("Alfa!", {"length_ratio": "fine"})}, "fake", None, None
    ) == [A]
    [found] = (await checked.findings_for([A]))[A]
    assert found.dismissal is not None
    assert found.dismissal.by == "review"
