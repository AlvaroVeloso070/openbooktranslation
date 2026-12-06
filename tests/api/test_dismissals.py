"""Findings for readers, with data, and dismissals (E12-6)."""

from __future__ import annotations

from pathlib import Path

import pytest

from openbooktranslation.storage.project import Project

from .conftest import Api
from .test_quality import GAMMA, JSONISH, PLAIN, configure, flag_gamma, translate_all, url

DISMISSAL = f"/blocks/{GAMMA}/dismissals/artifacts"


@pytest.fixture
async def flagged(api: Api, tmp_path: Path) -> Project:
    """GAMMA has an artifacts finding (leaked JSON)."""
    project = await api.import_md(tmp_path)
    await flag_gamma(api, project)
    response = await api.client.post(url(project, "/qa"))
    assert response.json()["findings"] == 1
    return project


async def counts(api: Api, project: Project) -> dict[str, int]:
    blocks = (await api.client.get(url(project, "/documents/0/blocks?check=any"))).json()
    every = (
        await api.client.get(url(project, "/documents/0/blocks?check=any&include_dismissed=true"))
    ).json()
    findings = (await api.client.get(url(project, "/findings"))).json()
    all_findings = (await api.client.get(url(project, "/findings?include_dismissed=true"))).json()
    details = (await api.client.get(url(project))).json()
    return {
        "blocks": blocks["total"],
        "blocks_all": every["total"],
        "findings": findings["total"],
        "summary": findings["summary"]["total"],
        "findings_all": all_findings["total"],
        "summary_all": all_findings["summary"]["total"],
        "project": details["findings"]["total"],
    }


async def test_a_finding_has_a_reader_message_and_data(api: Api, flagged: Project) -> None:
    [finding] = (await api.client.get(url(flagged, f"/blocks/{GAMMA}"))).json()["findings"]

    assert finding["message"] == (
        "The translation contains JSON, which the original does not have."
    )
    assert finding["data"] == {"match": '{"text":'}
    assert finding["dismissed"] is False


async def test_dismiss_and_undo(api: Api, flagged: Project) -> None:
    before = await counts(api, flagged)

    dismissed = await api.client.put(url(flagged, DISMISSAL))

    assert dismissed.status_code == 200, dismissed.text
    block = dismissed.json()
    assert block["id"] == GAMMA
    assert [(f["check"], f["dismissed"]) for f in block["findings"]] == [("artifacts", True)]
    assert (await api.client.put(url(flagged, DISMISSAL))).status_code == 200  # idempotent
    assert before == dict.fromkeys(before, 1)
    assert await counts(api, flagged) == {
        "blocks": 0,
        "blocks_all": 1,
        "findings": 0,
        "summary": 0,
        "findings_all": 1,
        "summary_all": 1,
        "project": 0,
    }
    page = (await api.client.get(url(flagged, "/findings?include_dismissed=true"))).json()
    assert page["items"][0]["dismissed"] is True

    restored = await api.client.delete(url(flagged, DISMISSAL))

    assert restored.status_code == 200
    assert restored.json()["findings"][0]["dismissed"] is False
    assert await counts(api, flagged) == before
    assert (await api.client.delete(url(flagged, DISMISSAL))).status_code == 200


async def test_a_dismissal_survives_a_qa_rerun(api: Api, flagged: Project) -> None:
    await api.client.put(url(flagged, DISMISSAL))

    rerun = (await api.client.post(url(flagged, "/qa"))).json()

    assert (rerun["checked"], rerun["findings"], rerun["flagged"]) == (7, 0, 0)
    assert rerun["summary"]["total"] == 0
    block = (await api.client.get(url(flagged, f"/blocks/{GAMMA}"))).json()
    assert block["findings"][0]["dismissed"] is True


async def test_an_edit_makes_the_dismissal_lapse(api: Api, flagged: Project) -> None:
    configure(flagged, review={"enabled": True, "llm_pass": False})
    await api.client.put(url(flagged, DISMISSAL))

    # The same text again is still an edit: the finding is back.
    edited = await api.client.patch(url(flagged, f"/blocks/{GAMMA}"), json={"text": JSONISH})

    assert [(f["check"], f["dismissed"]) for f in edited.json()["findings"]] == [
        ("artifacts", False)
    ]


async def test_a_retranslation_makes_the_dismissal_lapse(api: Api, flagged: Project) -> None:
    configure(flagged, review={"enabled": True, "llm_pass": False})
    await api.client.put(url(flagged, DISMISSAL))
    api.engine.prefix = '{"x": 1} '

    response = await api.client.post(
        url(flagged, f"/blocks/{GAMMA}/retranslate"), json={"force": True}
    )

    assert response.status_code == 200, response.text
    findings = response.json()["block"]["findings"]
    assert [(f["check"], f["dismissed"]) for f in findings] == [("artifacts", False)]


async def test_dismissal_errors(api: Api, flagged: Project) -> None:
    no_finding = await api.client.put(url(flagged, f"/blocks/{PLAIN}/dismissals/artifacts"))
    unknown_block = await api.client.put(url(flagged, "/blocks/9999-00000/dismissals/artifacts"))
    unknown_check = await api.client.put(url(flagged, f"/blocks/{GAMMA}/dismissals/nope"))
    undo_unknown = await api.client.delete(url(flagged, "/blocks/9999-00000/dismissals/glossary"))

    assert (no_finding.status_code, no_finding.json()["error"]["code"]) == (
        404,
        "finding_not_found",
    )
    assert unknown_block.json()["error"]["code"] == "block_not_found"
    assert unknown_check.status_code == 422
    assert undo_unknown.status_code == 404


async def test_a_finding_says_who_marked_it_as_fine(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    await translate_all(api, project)
    await api.client.put(
        url(project, "/glossary"), json={"entries": [{"term": "Beta", "translation": "Bê"}]}
    )
    await api.client.post(url(project, "/qa"))
    block = (await api.client.get(url(project, f"/blocks/{PLAIN}"))).json()
    [finding] = block["findings"]
    assert (finding["check"], finding["dismissal"]) == ("glossary", None)

    alarms = {PLAIN: (block["translation"], {"glossary": "Here it is a common noun."})}
    assert await project.repo.review_dismissals(alarms, "fake", "m", None) == [PLAIN]

    [finding] = (await api.client.get(url(project, f"/blocks/{PLAIN}"))).json()["findings"]
    assert finding["dismissed"] is True
    dismissal = finding["dismissal"]
    assert dismissal.pop("created_at")
    assert dismissal == {
        "by": "review",
        "reason": "Here it is a common noun.",
        "engine": "fake",
        "model": "m",
        "job_id": None,
    }
    mine = await api.client.put(url(project, f"/blocks/{PLAIN}/dismissals/glossary"))
    [finding] = mine.json()["findings"]
    assert (finding["dismissal"]["by"], finding["dismissal"]["reason"]) == ("user", None)
