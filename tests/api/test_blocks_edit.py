"""Manual edits (placeholder validation, ``edited`` wins) and single-block retranslation."""

from __future__ import annotations

import asyncio
from pathlib import Path

from openbooktranslation.engines.base import TranslationRequest
from openbooktranslation.engines.errors import AuthRequired, EngineUnavailable, RateLimited
from openbooktranslation.storage.project import Project

from .conftest import Api, wait_until_idle

BOLD = "0000-00001"  # "Alpha ⟦1⟧bold⟦/1⟧ word."
PLAIN = "0000-00002"  # "Beta paragraph."


def block_url(project: Project, block_id: str) -> str:
    return f"/api/projects/{project.slug}/blocks/{block_id}"


# ---------------------------------------------------------------- PATCH


async def test_a_valid_edit_sets_edited(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.patch(
        block_url(project, BOLD), json={"text": "Alfa palavra ⟦1⟧negrito⟦/1⟧."}
    )

    assert response.status_code == 200
    body = response.json()
    assert (body["status"], body["translation"]) == ("edited", "Alfa palavra ⟦1⟧negrito⟦/1⟧.")
    record = await project.repo.get_translation(BOLD)
    assert (record.status, record.text) == ("edited", "Alfa palavra ⟦1⟧negrito⟦/1⟧.")


async def test_broken_placeholders_are_a_422_with_problems(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.patch(block_url(project, BOLD), json={"text": "Alfa negrito."})

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_placeholders"
    # The opening and the closing placeholder of span 1 are both missing.
    assert {(p["kind"], p["n"]) for p in error["problems"]} == {("missing", 1)}
    assert (await project.repo.get_translation(BOLD)).status == "pending"


async def test_unknown_placeholders_are_refused_too(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.patch(block_url(project, PLAIN), json={"text": "Beta ⟦3/⟧."})

    assert response.status_code == 422
    assert response.json()["error"]["problems"][0]["kind"] == "unknown"


async def test_an_edit_body_is_validated(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    missing = await api.client.patch(block_url(project, PLAIN), json={})
    extra = await api.client.patch(block_url(project, PLAIN), json={"text": "x", "status": "done"})
    unknown = await api.client.patch(block_url(project, "9999-00000"), json={"text": "x"})

    assert (missing.status_code, extra.status_code, unknown.status_code) == (422, 422, 404)
    assert [f["path"] for f in missing.json()["error"]["fields"]] == ["text"]


async def test_an_edited_block_is_untouched_by_a_later_job(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    await api.client.patch(block_url(project, PLAIN), json={"text": "Meu parágrafo."})

    await api.client.post(f"/api/projects/{project.slug}/jobs")
    await wait_until_idle(api, project)

    record = await project.repo.get_translation(PLAIN)
    assert (record.status, record.text) == ("edited", "Meu parágrafo.")
    assert PLAIN not in api.engine.sent_ids()
    assert (await project.repo.get_translation(BOLD)).text == "[xx] Alpha ⟦1⟧bold⟦/1⟧ word."


async def test_an_edit_during_a_job_wins(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    release = asyncio.Event()
    reached = asyncio.Event()

    async def hold(call: int, _req: TranslationRequest) -> None:
        if call == 1:
            reached.set()
            await release.wait()

    api.engine.hook = hold
    await api.client.post(f"/api/projects/{project.slug}/jobs")
    await reached.wait()

    response = await api.client.patch(block_url(project, PLAIN), json={"text": "À mão."})
    release.set()
    await wait_until_idle(api, project)

    assert response.status_code == 200
    assert (await project.repo.get_translation(PLAIN)).text == "À mão."


# ---------------------------------------------------------------- retranslate


async def translate_all(api: Api, project: Project) -> None:
    await api.client.post(f"/api/projects/{project.slug}/jobs")
    await wait_until_idle(api, project)


async def test_retranslate_returns_the_new_translation(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    await translate_all(api, project)
    api.engine.prefix = "[v2] "
    calls_before = len(api.engine.log)

    response = await api.client.post(f"{block_url(project, BOLD)}/retranslate")

    assert response.status_code == 200
    body = response.json()
    assert body["block"]["status"] == "done"
    assert body["block"]["translation"] == "[v2] Alpha ⟦1⟧bold⟦/1⟧ word."
    assert body["block"]["attempts"] == 2
    assert body["job"]["status"] == "completed"
    assert body["job"]["blocks"] == [BOLD]
    assert body["job"]["scope"] == [0]
    # Exactly one request, with only that block; the neighbours are untouched.
    assert [req.block_ids for req in api.engine.log[calls_before:]] == [[BOLD]]
    assert (await project.repo.get_translation(PLAIN)).text == "[xx] Beta paragraph."


async def test_retranslate_of_a_pending_block_works_too(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.post(f"{block_url(project, PLAIN)}/retranslate", json={})

    assert response.status_code == 200
    assert response.json()["block"]["translation"] == "[xx] Beta paragraph."
    assert (await project.repo.progress()).overall.pending == 6


async def test_retranslate_is_a_409_while_a_job_runs(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    release = asyncio.Event()

    async def hold(_call: int, _req: TranslationRequest) -> None:
        await release.wait()

    api.engine.hook = hold
    await api.client.post(f"/api/projects/{project.slug}/jobs")

    response = await api.client.post(f"{block_url(project, BOLD)}/retranslate")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "job_running"
    release.set()
    await wait_until_idle(api, project)


async def test_a_job_start_is_a_409_while_retranslating(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    release = asyncio.Event()
    reached = asyncio.Event()

    async def hold(_call: int, _req: TranslationRequest) -> None:
        reached.set()
        await release.wait()

    api.engine.hook = hold
    retranslate = asyncio.create_task(api.client.post(f"{block_url(project, BOLD)}/retranslate"))
    await reached.wait()

    response = await api.client.post(f"/api/projects/{project.slug}/jobs")
    release.set()

    assert response.status_code == 409
    assert (await asyncio.wait_for(retranslate, 10)).status_code == 200


async def test_an_edited_block_needs_force(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    await api.client.patch(block_url(project, PLAIN), json={"text": "Meu texto."})

    refused = await api.client.post(f"{block_url(project, PLAIN)}/retranslate")
    record = await project.repo.get_translation(PLAIN)
    sent_before_force = list(api.engine.log)
    forced = await api.client.post(f"{block_url(project, PLAIN)}/retranslate", json={"force": True})

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "block_edited"
    assert (record.status, record.text) == ("edited", "Meu texto.")
    assert sent_before_force == []  # nothing was sent for the refused request
    assert forced.status_code == 200
    assert forced.json()["block"]["status"] == "done"
    assert forced.json()["block"]["translation"] == "[xx] Beta paragraph."


async def test_an_engine_failure_is_a_502_and_the_block_is_failed(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)
    await translate_all(api, project)

    async def fail(_call: int, _req: TranslationRequest) -> None:
        raise EngineUnavailable("the engine crashed")

    api.engine.hook = fail

    response = await api.client.post(f"{block_url(project, BOLD)}/retranslate")

    assert response.status_code == 502
    assert response.json()["error"] == {
        "code": "translation_failed",
        "message": "the engine crashed",
    }
    record = await project.repo.get_translation(BOLD)
    assert (record.status, record.error) == ("failed", "the engine crashed")
    # The previous text is kept until a new translation replaces it.
    assert record.text == "[xx] Alpha ⟦1⟧bold⟦/1⟧ word."


async def test_a_rate_limit_is_a_429_and_the_block_goes_back_to_pending(
    api: Api, tmp_path: Path
) -> None:
    project = await api.import_md(tmp_path)

    async def limited(_call: int, _req: TranslationRequest) -> None:
        raise RateLimited("usage limit reached", retry_after=90.4)

    api.engine.hook = limited

    response = await api.client.post(f"{block_url(project, BOLD)}/retranslate")

    assert response.status_code == 429
    assert response.json()["error"]["code"] == "rate_limited"
    assert response.headers["retry-after"] == "90"
    assert (await project.repo.get_translation(BOLD)).status == "pending"
    [job] = await project.repo.jobs()
    assert job.status == "failed"
    # The failed retranslation is not a paused job that a resume would pick up.
    assert not api.manager.is_running(project)


async def test_an_auth_error_is_a_503_with_the_hint(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    async def logged_out(_call: int, _req: TranslationRequest) -> None:
        raise AuthRequired("not logged in", hint="run `claude`, then /login")

    api.engine.hook = logged_out

    response = await api.client.post(f"{block_url(project, BOLD)}/retranslate")

    assert response.status_code == 503
    assert response.json()["error"] == {
        "code": "auth_required",
        "message": "not logged in",
        "hint": "run `claude`, then /login",
    }


async def test_retranslate_of_an_unknown_block_is_a_404(api: Api, tmp_path: Path) -> None:
    project = await api.import_md(tmp_path)

    response = await api.client.post(f"{block_url(project, '9999-00000')}/retranslate")

    assert response.status_code == 404
    assert await project.repo.jobs() == []
    # The project lock was released: a job can start.
    assert (await api.client.post(f"/api/projects/{project.slug}/jobs")).status_code == 201
    await wait_until_idle(api, project)
