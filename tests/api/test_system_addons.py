"""One-click add-ons and restart (ADR 0019): ``GET /api/system/addons``, ``POST
/api/system/addons/{name}/install`` and ``POST /api/system/restart``. The UI never asks the
user to run a command: these start the update helper and stop the server."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from openbooktranslation import addons, desktop, updates
from openbooktranslation.addons import Addon, Receipt, Requirement
from openbooktranslation.server import ServerOptions, create_app
from openbooktranslation.settings import load_settings
from openbooktranslation.updates import InstallInfo, UpdateOutcome

from .conftest import ORIGIN, Api, client_for
from .test_jobs import Gate, start

RECEIPT = Receipt(main=Requirement("openbooktranslation", ("pdf",)), python="3.12")


@pytest.fixture
def missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Neither add-on is installed."""
    for name, addon in list(addons.ADDONS.items()):
        monkeypatch.setitem(addons.ADDONS, name, Addon(addon.name, addon.size, lambda: False))


@pytest.fixture
def launcher(api: Api, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> desktop.Launcher:
    """A server started by obt, with its launcher found."""
    obt = desktop.Launcher(tmp_path / "bin" / "obt")
    monkeypatch.setattr(desktop, "find_launcher", lambda: obt)
    api.app.state.obt.quit = lambda: None
    return obt


@pytest.fixture
def installer(api: Api, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Pretend the app was installed by the installer script, with a plain uv receipt."""
    uv = tmp_path / "uv-bin" / "uv"
    uv.parent.mkdir(parents=True)
    uv.write_text("", encoding="utf-8")
    info = InstallInfo(method="uv-tool", uv_path=str(uv), installed_at=datetime.now(UTC))
    updates.write_install_info(api.settings.data_dir, info)
    monkeypatch.setattr(updates, "detect_install_method", lambda _data_dir: "uv-tool")
    monkeypatch.setattr(addons, "read_receipt", lambda: RECEIPT)
    return uv


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        addons, "start_addon_install", lambda name, **kwargs: calls.append((name, kwargs))
    )
    monkeypatch.setattr(addons, "start_restart", lambda **kwargs: calls.append(("restart", kwargs)))
    return calls


async def install(api: Api, name: str = "embed") -> Any:
    return await api.client.post(f"/api/system/addons/{name}/install", headers={"Origin": ORIGIN})


async def restart(api: Api) -> Any:
    return await api.client.post("/api/system/restart", headers={"Origin": ORIGIN})


def code(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


# ---------------------------------------------------------------- GET /api/system/addons


async def test_a_server_not_started_by_obt_can_do_neither(api: Api, missing: None) -> None:
    body = (await api.client.get("/api/system/addons")).json()

    assert body == {
        "can_install": False,
        "can_restart": False,
        "addons": [
            {"name": "embed", "installed": False, "size": 155 * 1024 * 1024},
            {"name": "pdf", "installed": False, "size": 1024 * 1024 * 1024},
        ],
    }


async def test_an_installer_install_can_do_both(
    api: Api, missing: None, launcher: desktop.Launcher, installer: Path
) -> None:
    body = (await api.client.get("/api/system/addons")).json()

    assert (body["can_install"], body["can_restart"]) == (True, True)


async def test_another_install_can_restart_but_not_install(
    api: Api, missing: None, launcher: desktop.Launcher
) -> None:
    body = (await api.client.get("/api/system/addons")).json()

    assert (body["can_install"], body["can_restart"]) == (False, True)


async def test_without_the_launcher_nothing_restarts(
    api: Api, missing: None, installer: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.app.state.obt.quit = lambda: None

    def gone() -> desktop.Launcher:
        raise desktop.LauncherNotFound("no obt here")

    monkeypatch.setattr(desktop, "find_launcher", gone)

    body = (await api.client.get("/api/system/addons")).json()

    assert (body["can_install"], body["can_restart"]) == (False, False)


# ---------------------------------------------------------------- installing one


async def test_install_starts_the_helper_and_quits(
    api: Api,
    missing: None,
    launcher: desktop.Launcher,
    installer: Path,
    started: list[tuple[str, dict[str, Any]]],
) -> None:
    stopped = asyncio.Event()
    api.app.state.obt.quit = stopped.set

    response = await install(api)

    assert (response.status_code, response.json()) == (202, {"status": "restarting"})
    ((name, call),) = started
    assert name == "embed"
    assert call["uv_path"] == str(installer)
    assert call["receipt"] == RECEIPT
    assert call["relaunch"] == [str(launcher.path), "launch"]
    assert call["data_dir"] == api.settings.data_dir
    await asyncio.wait_for(stopped.wait(), 5)


async def test_an_unknown_addon(api: Api) -> None:
    assert code(await install(api, "torch")) == (404, "unknown_addon")


async def test_an_installed_addon(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(addons.ADDONS, "embed", Addon("embed", 1, lambda: True))

    assert code(await install(api)) == (409, "addon_installed")


async def test_only_installer_installs_add_addons(
    api: Api, missing: None, launcher: desktop.Launcher, started: list[Any]
) -> None:
    response = await install(api)

    assert code(response) == (400, "install_not_supported")
    assert "uv" not in response.json()["error"]["message"]  # never a command to run
    assert started == []


async def test_a_receipt_that_cannot_be_rebuilt(
    api: Api,
    missing: None,
    launcher: desktop.Launcher,
    installer: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(addons, "read_receipt", lambda: None)

    assert code(await install(api)) == (400, "install_not_supported")


async def test_install_needs_a_server_that_can_stop(
    api: Api, missing: None, installer: Path, started: list[Any]
) -> None:
    assert code(await install(api)) == (409, "quit_unavailable")
    assert started == []


async def test_install_needs_the_launcher(
    api: Api, missing: None, installer: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.app.state.obt.quit = lambda: None

    def gone() -> desktop.Launcher:
        raise desktop.LauncherNotFound("no obt here")

    monkeypatch.setattr(desktop, "find_launcher", gone)

    assert code(await install(api)) == (400, "install_not_supported")


async def test_install_refuses_while_a_job_runs(
    api: Api, tmp_path: Path, missing: None, launcher: desktop.Launcher, installer: Path
) -> None:
    project = await api.import_md(tmp_path)
    gate = Gate()
    api.engine.hook = gate
    await start(api, project)
    await asyncio.wait_for(gate.reached.wait(), 10)

    assert code(await install(api)) == (409, "job_running")
    gate.opened.set()
    await asyncio.wait_for(api.manager.wait(project), 10)


@pytest.mark.parametrize("busy", ["embedding_downloads", "pulls", "installs"])
async def test_install_and_restart_refuse_while_a_download_or_install_runs(
    api: Api,
    missing: None,
    launcher: desktop.Launcher,
    installer: Path,
    started: list[Any],
    monkeypatch: pytest.MonkeyPatch,
    busy: str,
) -> None:
    monkeypatch.setattr(api.app.state.obt, busy, SimpleNamespace(current=object()))

    assert code(await install(api)) == (409, "busy")
    assert code(await restart(api)) == (409, "busy")
    assert started == []


async def test_install_from_another_site_is_refused(api: Api, started: list[Any]) -> None:
    response = await api.client.post(
        "/api/system/addons/embed/install", headers={"Origin": "https://evil.example"}
    )

    assert response.status_code == 403
    assert started == []


# ---------------------------------------------------------------- restart


async def test_restart_starts_the_helper_and_quits(
    api: Api, launcher: desktop.Launcher, started: list[tuple[str, dict[str, Any]]]
) -> None:
    stopped = asyncio.Event()
    api.app.state.obt.quit = stopped.set

    response = await restart(api)

    assert (response.status_code, response.json()) == (202, {"status": "restarting"})
    ((name, call),) = started
    assert name == "restart"
    assert call["relaunch"] == [str(launcher.path), "launch"]
    assert call["data_dir"] == api.settings.data_dir
    await asyncio.wait_for(stopped.wait(), 5)


async def test_restart_needs_a_server_that_can_stop(api: Api) -> None:
    assert code(await restart(api)) == (409, "quit_unavailable")


async def test_restart_needs_the_launcher(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    api.app.state.obt.quit = lambda: None

    def gone() -> desktop.Launcher:
        raise desktop.LauncherNotFound("no obt here")

    monkeypatch.setattr(desktop, "find_launcher", gone)

    assert code(await restart(api)) == (400, "restart_not_supported")


async def test_restart_from_another_site_is_refused(api: Api) -> None:
    api.app.state.obt.quit = lambda: None
    response = await api.client.post(
        "/api/system/restart", headers={"Origin": "https://evil.example"}
    )

    assert response.status_code == 403


# ---------------------------------------------------------------- the outcome after the restart


async def test_the_outcome_of_an_addon_install(data_dir: Path) -> None:
    outcome = UpdateOutcome(
        ok=True,
        old_version="0.3.0",
        new_version="0.3.0",
        error=None,
        at=datetime(2026, 12, 8, tzinfo=UTC),
        action="addon",
        addon="embed",
    )
    app = create_app(
        load_settings(data_dir), options=ServerOptions(static_dir=None, after_update=outcome)
    )
    async with client_for(app) as client:
        body = (await client.get("/api/system/update")).json()

    assert body["after_update"]["action"] == "addon"
    assert body["after_update"]["addon"] == "embed"
