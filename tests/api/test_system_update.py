"""Quit and the update routes (E14-1, E14-4): ``POST /api/system/quit``, ``GET
/api/system/update`` (PyPI only on ``?check=1`` or ``auto`` + 24 h), ``POST
/api/system/update/apply``, and ``updates.auto`` through ``/api/settings``."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
import yaml

from openbooktranslation import desktop, updates
from openbooktranslation.server import ServerOptions, create_app
from openbooktranslation.settings import load_settings
from openbooktranslation.updates import InstallInfo, UpdateOutcome

from .conftest import ORIGIN, Api, client_for
from .test_jobs import Gate, start

MAKE_CLIENT = updates.make_client


class FakePyPI:
    def __init__(self, latest: str = "99.0.0", status: int = 200) -> None:
        self.latest, self.status = latest, status
        self.requests: list[httpx2.Request] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(self.status, json={"info": {"version": self.latest}, "releases": {}})

    def client(self, timeout: float = 3.0) -> httpx2.AsyncClient:
        return MAKE_CLIENT(timeout, transport=httpx2.MockTransport(self.handle))


@pytest.fixture
def pypi(monkeypatch: pytest.MonkeyPatch) -> FakePyPI:
    fake = FakePyPI()
    monkeypatch.setattr(updates, "make_client", fake.client)
    return fake


@pytest.fixture
def uv_tool(api: Api, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Pretend the app was installed by the installer script."""
    uv = tmp_path / "bin" / "uv"
    uv.parent.mkdir(parents=True)
    uv.write_text("", encoding="utf-8")
    info = InstallInfo(method="uv-tool", uv_path=str(uv), installed_at=datetime.now(UTC))
    updates.write_install_info(api.settings.data_dir, info)
    monkeypatch.setattr(updates, "detect_install_method", lambda _data_dir: "uv-tool")
    return uv


def write_settings(api: Api, text: str) -> None:
    (api.settings.data_dir / "settings.yaml").write_text(text, encoding="utf-8")
    api.app.state.obt.settings = load_settings(api.settings.data_dir)


async def status(api: Api, query: str = "") -> dict[str, Any]:
    response = await api.client.get(f"/api/system/update{query}")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


# ---------------------------------------------------------------- quit


async def test_quit_needs_a_server_that_can_stop(api: Api) -> None:
    response = await api.client.post("/api/system/quit", headers={"Origin": ORIGIN})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "quit_unavailable"


async def test_quit_stops_the_server_after_answering(api: Api) -> None:
    stopped = asyncio.Event()
    api.app.state.obt.quit = stopped.set

    response = await api.client.post("/api/system/quit", headers={"Origin": ORIGIN})

    assert (response.status_code, response.json()) == (202, {"status": "stopping"})
    assert not stopped.is_set()  # not before the answer has left
    await asyncio.wait_for(stopped.wait(), 5)


async def test_quit_from_another_site_is_refused(api: Api) -> None:
    api.app.state.obt.quit = lambda: None

    response = await api.client.post("/api/system/quit", headers={"Origin": "https://evil.example"})

    assert response.status_code == 403


# ---------------------------------------------------------------- GET /api/system/update


async def test_status_without_a_check_asks_nobody(api: Api, pypi: FakePyPI) -> None:
    body = await status(api)

    assert body["checked"] is False
    assert body["latest"] is None
    assert body["auto"] is None
    assert body["last_check"] is None
    assert body["can_apply"] is False
    assert body["method"] in ("editable", "other")
    assert body["command"]
    assert body["after_update"] is None
    assert pypi.requests == []


async def test_check_now_asks_pypi_and_records_the_time(api: Api, pypi: FakePyPI) -> None:
    body = await status(api, "?check=1")

    assert (body["checked"], body["latest"], body["error"]) == (True, "99.0.0", None)
    assert len(pypi.requests) == 1
    assert body["last_check"] is not None
    saved = yaml.safe_load((api.settings.data_dir / "settings.yaml").read_text("utf-8"))
    assert "last_check" in saved["updates"]
    assert "auto" not in saved["updates"]  # still not asked
    # The result is remembered for this run, without asking again.
    again = await status(api)
    assert (again["checked"], again["latest"]) == (False, "99.0.0")
    assert len(pypi.requests) == 1


async def test_check_now_works_whatever_auto_says(api: Api, pypi: FakePyPI) -> None:
    write_settings(api, "updates:\n  auto: false\n")

    assert (await status(api, "?check=1"))["checked"] is True
    assert len(pypi.requests) == 1


async def test_a_failed_check_now_says_why(api: Api, pypi: FakePyPI) -> None:
    pypi.status = 503

    body = await status(api, "?check=1")

    assert body["checked"] is True
    assert body["latest"] is None
    assert body["error"] == "PyPI answered with HTTP 503"


async def test_up_to_date(api: Api, pypi: FakePyPI) -> None:
    pypi.latest = "0.0.1"

    body = await status(api, "?check=1")

    assert (body["latest"], body["error"], body["can_apply"]) == (None, None, False)


async def test_auto_checks_once_a_day_and_silently(api: Api, pypi: FakePyPI) -> None:
    write_settings(api, "updates:\n  auto: true\n")
    pypi.status = 500

    first = await status(api)
    assert (first["checked"], first["error"]) == (True, None)  # silent failure

    second = await status(api)
    assert second["checked"] is False  # within 24 h
    assert len(pypi.requests) == 1

    stale = (datetime.now(UTC) - timedelta(hours=25)).isoformat()
    write_settings(api, f"updates:\n  auto: true\n  last_check: '{stale}'\n")
    assert (await status(api))["checked"] is True
    assert len(pypi.requests) == 2


async def test_an_unwritable_settings_file_does_not_break_the_check(
    api: Api, pypi: FakePyPI
) -> None:
    (api.settings.data_dir / "settings.yaml").write_text("not: [valid", encoding="utf-8")

    body = await status(api, "?check=1")

    assert (body["checked"], body["latest"]) == (True, "99.0.0")


async def test_installer_installs_can_apply(api: Api, pypi: FakePyPI, uv_tool: Path) -> None:
    body = await status(api, "?check=1")

    assert body["method"] == "uv-tool"
    assert body["can_apply"] is True
    assert body["command"] == "uv tool upgrade openbooktranslation"


async def test_the_outcome_of_the_last_update(settings_dir: Path) -> None:
    outcome = UpdateOutcome(
        ok=False,
        old_version="0.1.0",
        new_version=None,
        error="network unreachable",
        at=datetime(2026, 12, 5, tzinfo=UTC),
    )
    app = create_app(
        load_settings(settings_dir), options=ServerOptions(static_dir=None, after_update=outcome)
    )
    async with client_for(app) as client:
        body = (await client.get("/api/system/update")).json()

    assert body["after_update"] == {
        "ok": False,
        "old_version": "0.1.0",
        "new_version": None,
        "error": "network unreachable",
        "at": "2026-12-05T00:00:00Z",
        "action": "update",
        "addon": None,
    }


@pytest.fixture
def settings_dir(data_dir: Path) -> Path:
    return data_dir


# ---------------------------------------------------------------- POST /api/system/update/apply


async def apply(api: Api) -> Any:
    return await api.client.post("/api/system/update/apply", headers={"Origin": ORIGIN})


async def test_apply_is_only_for_installer_installs(api: Api) -> None:
    response = await apply(api)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "update_not_supported"
    assert "run: " in response.json()["error"]["message"]


async def test_apply_refuses_while_a_job_runs(api: Api, tmp_path: Path, uv_tool: Path) -> None:
    api.app.state.obt.quit = lambda: None
    project = await api.import_md(tmp_path)
    gate = Gate()
    api.engine.hook = gate
    await start(api, project)
    await asyncio.wait_for(gate.reached.wait(), 10)

    response = await apply(api)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "job_running"
    gate.opened.set()
    await asyncio.wait_for(api.manager.wait(project), 10)


async def test_apply_needs_a_server_that_can_stop(api: Api, uv_tool: Path) -> None:
    response = await apply(api)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "quit_unavailable"


async def test_apply_needs_the_launcher(
    api: Api, uv_tool: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.app.state.obt.quit = lambda: None

    def missing() -> desktop.Launcher:
        raise desktop.LauncherNotFound("no obt here")

    monkeypatch.setattr(desktop, "find_launcher", missing)

    response = await apply(api)

    assert (response.status_code, response.json()["error"]["message"]) == (400, "no obt here")


async def test_apply_starts_the_helper_and_quits(
    api: Api, uv_tool: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stopped = asyncio.Event()
    api.app.state.obt.quit = stopped.set
    obt = desktop.Launcher(tmp_path / "bin" / "obt")
    monkeypatch.setattr(desktop, "find_launcher", lambda: obt)
    started: list[dict[str, Any]] = []
    monkeypatch.setattr(updates, "apply_update", lambda **kwargs: started.append(kwargs))

    response = await apply(api)

    assert (response.status_code, response.json()) == (202, {"status": "restarting"})
    (call,) = started
    assert call["uv_path"] == str(uv_tool)
    assert call["relaunch"] == [str(obt.path), "launch"]
    assert call["data_dir"] == api.settings.data_dir
    await asyncio.wait_for(stopped.wait(), 5)


# ---------------------------------------------------------------- updates.auto in the settings


async def put(api: Api, body: dict[str, Any]) -> Any:
    return await api.client.put("/api/settings", json=body, headers={"Origin": ORIGIN})


async def test_updates_auto_through_the_settings(api: Api, pypi: FakePyPI) -> None:
    await status(api, "?check=1")  # writes last_check

    response = await put(api, {"updates": {"auto": True}})

    assert response.status_code == 200
    assert response.json()["updates"]["auto"] is True
    saved = yaml.safe_load((api.settings.data_dir / "settings.yaml").read_text("utf-8"))
    assert saved["updates"]["auto"] is True
    assert "last_check" in saved["updates"]  # kept
    assert (await status(api))["auto"] is True

    other = await put(api, {"max_upload_mb": 10})  # keys left out keep their value
    assert other.json()["updates"]["auto"] is True

    reset = await put(api, {"updates": None})
    assert reset.json()["updates"]["auto"] is None
    assert reset.json()["updates"]["last_check"] is not None

    off = await put(api, {"updates": {"auto": False}})
    assert off.json()["updates"]["auto"] is False
