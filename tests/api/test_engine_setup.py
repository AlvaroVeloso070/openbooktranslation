"""Engine setup over the API (E15-3/4/5): install plans, installs with their event stream,
sign-in windows, Ollama model downloads, and the stricter ``Origin`` rule of ADR 0012.

Installers are fake (``python -c`` recipes swapped into the plan), terminals are recorded
instead of opened, and Ollama is a mocked transport. The credential guard is on throughout.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import shlex
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from openbooktranslation.engines import credentials
from openbooktranslation.engines import ollama as ollama_module
from openbooktranslation.engines.install import plan as plan_module
from openbooktranslation.engines.install.plan import InstallPlan
from openbooktranslation.engines.install.recipes import InstallRecipe
from openbooktranslation.engines.install.runner import InstallRun, InstallRunner
from openbooktranslation.engines.install.start import start_plan
from openbooktranslation.engines.install.terminal import TerminalResult
from openbooktranslation.engines.locate import LocatedTool, find_cli
from openbooktranslation.engines.ollama import RECOMMENDED_MODEL, OllamaEngine
from openbooktranslation.engines.registry import EngineInfo, EngineRegistry, list_engines
from openbooktranslation.server import ServerOptions, create_app
from openbooktranslation.server import app as app_module
from openbooktranslation.server.fake_setup import FakeSetup
from openbooktranslation.server.routers import engine_setup
from openbooktranslation.settings import EngineSettings, Settings
from tests.credential_guard import install_credential_guard
from tests.helpers.ollama_mock import PULL_EVENTS, OllamaMock, pull_response, tags_response

from .conftest import BASE_URL, ORIGIN, FakeSleep, parse_sse

WITH_ORIGIN = {"Origin": ORIGIN}
FOREIGN = {"Origin": "http://evil.example"}


def fake_recipe(engine_id: str, tool: str, code: str, *, mode: str = "background") -> InstallRecipe:
    return InstallRecipe(
        id=f"{engine_id}.linux.script",
        engine_id=engine_id,
        tool=tool,
        vendor="Test vendor",
        os="linux",
        method="script",
        argv=(sys.executable, "-c", code),
        documented_command="curl -fsSL https://example.com/install.sh | sh",
        requires=(),
        mode=mode,  # type: ignore[arg-type]
        source_url="https://example.com/docs",
    )


def executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def off_path_find_cli(name: str, override: str | None = None) -> LocatedTool | None:
    return find_cli(name, override, which=lambda _name: None)


PRINT_LINES = "print('downloading', flush=True)\nprint('installed', flush=True)\n"
SLOW = "import time\nprint('started', flush=True)\ntime.sleep(60)\n"


@dataclass
class Terminals:
    opened: list[tuple[list[str], dict[str, str] | None]] = field(default_factory=list)
    result: bool = True

    def __call__(self, argv: list[str], *, env: dict[str, str] | None = None) -> TerminalResult:
        self.opened.append((list(argv), env))
        name = "xterm" if self.result else None
        return TerminalResult(opened=self.result, command=" ".join(argv), terminal=name)


@dataclass
class Setup:
    client: httpx.AsyncClient
    app: FastAPI
    settings: Settings
    terminals: Terminals
    recipes: dict[str, tuple[InstallRecipe, ...]]
    ollama: OllamaMock


@pytest.fixture(autouse=True)
def credential_guard(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    return install_credential_guard(monkeypatch)


@pytest.fixture
def recipes() -> dict[str, tuple[InstallRecipe, ...]]:
    return {
        "claude-subscription": (fake_recipe("claude-subscription", "claude", PRINT_LINES),),
        "codex-cli": (fake_recipe("codex-cli", "codex", SLOW),),
        "ollama": (fake_recipe("ollama", "ollama", PRINT_LINES, mode="terminal"),),
    }


@pytest.fixture
def ollama_mock() -> OllamaMock:
    return OllamaMock(pull=pull_response(PULL_EVENTS), tags=tags_response([RECOMMENDED_MODEL]))


def registry_with(mock: OllamaMock) -> EngineRegistry:
    infos: list[EngineInfo] = []
    for info in list_engines():
        if info.id == "ollama":

            def factory(**_options: Any) -> OllamaEngine:
                return OllamaEngine(transport=mock.transport, env={})

            info = dataclasses.replace(info, factory=factory)
        infos.append(info)
    return EngineRegistry(infos)


@pytest.fixture
async def setup(
    settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    recipes: dict[str, tuple[InstallRecipe, ...]],
    ollama_mock: OllamaMock,
) -> AsyncIterator[Setup]:
    def plan(engine_id: str, platform: str, which: Any) -> InstallPlan:
        return plan_module.plan_install(engine_id, platform, which, recipes=recipes)

    terminals = Terminals()
    monkeypatch.setattr(engine_setup, "plan_install", plan)
    monkeypatch.setattr(engine_setup, "setup_platform", lambda: "linux")
    monkeypatch.setattr(engine_setup, "setup_which", lambda: lambda _name: None)
    monkeypatch.setattr(engine_setup, "open_terminal", terminals)
    # Tools are found only where a test puts them (not on the developer's PATH).
    monkeypatch.setattr(engine_setup, "find_cli", off_path_find_cli)
    monkeypatch.setattr(app_module, "find_cli", off_path_find_cli)
    app = create_app(
        settings,
        engine_registry=registry_with(ollama_mock),
        options=ServerOptions(static_dir=None),
        sleep=FakeSleep(),
        install_runner=InstallRunner(cwd=tmp_path, timeout=30),
    )
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url=BASE_URL) as client,
    ):
        yield Setup(client, app, settings, terminals, recipes, ollama_mock)


async def wait_install(setup: Setup, engine_id: str) -> dict[str, Any]:
    for _ in range(600):
        body = (await setup.client.get(f"/api/engines/{engine_id}/install")).json()
        if body["status"] != "running":
            return body
        await asyncio.sleep(0.05)
    raise AssertionError("the install did not finish")  # pragma: no cover


# ---------------------------------------------------------------- the plan


async def test_the_plan_shows_the_command_its_source_and_mode(setup: Setup) -> None:
    response = await setup.client.get("/api/engines/claude-subscription/install-plan")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "recipe"
    assert body["simulated"] is False
    recipe = body["recipe"]
    assert recipe["id"] == "claude-subscription.linux.script"
    assert recipe["mode"] == "background"
    assert recipe["source_url"] == "https://example.com/docs"
    assert recipe["vendor"] == "Test vendor"
    # a Linux recipe's command is quoted for a POSIX shell (whatever OS shows it)
    assert shlex.split(recipe["command"])[0] == sys.executable
    assert body["next_recipe"] is None


async def test_engines_without_a_tool_need_nothing_and_unknown_engines_are_404(
    setup: Setup,
) -> None:
    api = await setup.client.get("/api/engines/anthropic-api/install-plan")
    unknown = await setup.client.get("/api/engines/nope/install-plan")

    assert api.json()["status"] == "not_needed"
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "engine_not_found"


async def test_the_real_plan_is_used_by_default(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    present = {"bash", "curl"}
    monkeypatch.setattr(engine_setup, "setup_platform", lambda: "linux")
    monkeypatch.setattr(
        engine_setup,
        "setup_which",
        lambda: lambda name: f"/usr/bin/{name}" if name in present else None,
    )
    app = create_app(settings, options=ServerOptions(static_dir=None))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=BASE_URL
    ) as client:
        claude = (await client.get("/api/engines/claude-subscription/install-plan")).json()
        gemini = (await client.get("/api/engines/gemini-cli/install-plan")).json()

    assert claude["recipe"]["command"] == "bash -c 'curl -fsSL https://claude.ai/install.sh | bash'"
    assert claude["recipe"]["source_url"] == "https://code.claude.com/docs/en/setup"
    assert gemini["status"] == "manual"
    assert gemini["manual_url"] == "https://nodejs.org/en/download"


def test_the_default_platform_and_which() -> None:
    assert engine_setup.setup_platform() == sys.platform
    assert engine_setup.setup_which()("no-such-tool-for-obt") is None


# ---------------------------------------------------------------- the Origin rule


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/engines/claude-subscription/install", {"recipe_id": "x"}),
        ("DELETE", "/api/engines/claude-subscription/install", None),
        ("POST", "/api/engines/codex-cli/login", None),
        ("POST", "/api/engines/ollama/models/pull", {"name": "gemma3:4b"}),
        ("DELETE", "/api/engines/ollama/models/pull", None),
    ],
)
@pytest.mark.parametrize(
    "headers", [{}, FOREIGN, {"Origin": "null"}], ids=["none", "foreign", "null"]
)
async def test_setup_actions_need_the_apps_own_origin(
    setup: Setup, method: str, path: str, body: dict[str, str] | None, headers: dict[str, str]
) -> None:
    response = await setup.client.request(method, path, json=body, headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden_origin"
    assert setup.terminals.opened == []


async def test_other_routes_keep_allowing_requests_without_origin(setup: Setup) -> None:
    response = await setup.client.put("/api/settings", json={"max_upload_mb": 100})

    assert response.status_code == 200


# ---------------------------------------------------------------- install


async def test_an_install_streams_its_output_and_drops_the_cached_health(setup: Setup) -> None:
    first = await setup.client.get("/api/engines/claude-subscription/health")
    again = await setup.client.get("/api/engines/claude-subscription/health")
    assert first.json()["cached"] is False
    assert again.json()["cached"] is True

    started = await setup.client.post(
        "/api/engines/claude-subscription/install",
        json={"recipe_id": "claude-subscription.linux.script"},
        headers=WITH_ORIGIN,
    )

    assert started.status_code == 202, started.text
    body = started.json()
    assert body["status"] == "running"
    assert body["recipe"]["id"] == "claude-subscription.linux.script"
    events = parse_sse(
        (await setup.client.get("/api/engines/claude-subscription/install/events")).text
    )
    lines = [m for m in events if m.get("event") == "line"]
    finished = [m for m in events if m.get("event") == "finished"]
    assert [m["data"] for m in lines] == [
        '{"type":"line","seq":1,"text":"downloading"}',
        '{"type":"line","seq":2,"text":"installed"}',
    ]
    assert lines[0]["id"] == f"{body['id']}-1"
    assert len(finished) == 1
    assert '"status":"succeeded"' in finished[0]["data"]
    assert '"exit_code":0' in finished[0]["data"]
    assert events[0]["retry"] == "3000"

    done = await wait_install(setup, "claude-subscription")
    assert done["status"] == "succeeded"
    assert done["exit_code"] == 0
    assert done["finished_at"] is not None
    after = await setup.client.get("/api/engines/claude-subscription/health")
    assert after.json()["cached"] is False


async def test_the_event_stream_resumes_after_last_event_id(setup: Setup) -> None:
    started = await setup.client.post(
        "/api/engines/claude-subscription/install",
        json={"recipe_id": "claude-subscription.linux.script"},
        headers=WITH_ORIGIN,
    )
    install_id = started.json()["id"]
    await wait_install(setup, "claude-subscription")

    header = await setup.client.get(
        "/api/engines/claude-subscription/install/events",
        headers={"Last-Event-ID": f"{install_id}-1"},
    )
    query = await setup.client.get(
        f"/api/engines/claude-subscription/install/events?last_event_id={install_id}-2"
    )
    foreign = await setup.client.get(
        "/api/engines/claude-subscription/install/events", headers={"Last-Event-ID": "other-2"}
    )

    assert [m["id"] for m in parse_sse(header.text)] == [f"{install_id}-2", f"{install_id}-3"]
    assert [m["id"] for m in parse_sse(query.text)] == [f"{install_id}-3"]
    assert len(parse_sse(foreign.text)) == 3


async def test_a_stale_recipe_id_is_refused(setup: Setup) -> None:
    response = await setup.client.post(
        "/api/engines/claude-subscription/install",
        json={"recipe_id": "claude-subscription.linux.brew"},
        headers=WITH_ORIGIN,
    )
    manual = await setup.client.post(
        "/api/engines/anthropic-api/install", json={"recipe_id": "anything"}, headers=WITH_ORIGIN
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "plan_changed"
    assert manual.status_code == 409
    assert manual.json()["error"]["code"] == "plan_changed"


async def test_the_body_must_be_json_with_a_recipe_id(setup: Setup) -> None:
    missing = await setup.client.post(
        "/api/engines/claude-subscription/install", json={}, headers=WITH_ORIGIN
    )
    form = await setup.client.post(
        "/api/engines/claude-subscription/install",
        data={"recipe_id": "claude-subscription.linux.script"},
        headers=WITH_ORIGIN,
    )

    assert missing.status_code == 422
    assert form.status_code == 422


async def test_one_install_at_a_time_and_cancel(setup: Setup) -> None:
    slow = await setup.client.post(
        "/api/engines/codex-cli/install",
        json={"recipe_id": "codex-cli.linux.script"},
        headers=WITH_ORIGIN,
    )
    assert slow.status_code == 202
    busy = await setup.client.post(
        "/api/engines/claude-subscription/install",
        json={"recipe_id": "claude-subscription.linux.script"},
        headers=WITH_ORIGIN,
    )
    assert busy.status_code == 409
    assert busy.json()["error"]["code"] == "install_running"

    not_this = await setup.client.delete(
        "/api/engines/claude-subscription/install", headers=WITH_ORIGIN
    )
    cancelled = await setup.client.delete("/api/engines/codex-cli/install", headers=WITH_ORIGIN)
    again = await setup.client.delete("/api/engines/codex-cli/install", headers=WITH_ORIGIN)

    assert not_this.status_code == 409
    assert not_this.json()["error"]["code"] == "install_not_running"
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert again.status_code == 409
    events = parse_sse((await setup.client.get("/api/engines/codex-cli/install/events")).text)
    assert events[-1]["event"] == "finished"
    assert '"status":"cancelled"' in events[-1]["data"]


async def test_no_install_yet_is_404(setup: Setup) -> None:
    status = await setup.client.get("/api/engines/claude-subscription/install")
    events = await setup.client.get("/api/engines/claude-subscription/install/events")

    assert status.status_code == 404
    assert status.json()["error"]["code"] == "install_not_found"
    assert events.status_code == 404


async def test_a_terminal_recipe_opens_a_window_instead(setup: Setup) -> None:
    response = await setup.client.post(
        "/api/engines/ollama/install",
        json={"recipe_id": "ollama.linux.script"},
        headers=WITH_ORIGIN,
    )

    assert response.status_code == 202
    body = response.json()
    assert body["id"] is None
    assert body["status"] == "terminal_opened"
    assert body["terminal"] == "xterm"
    argv, env = setup.terminals.opened[0]
    assert argv == list(setup.recipes["ollama"][0].argv)
    assert env is not None
    assert "PATH" in env


async def test_a_powershell_one_liner_goes_in_on_stdin(
    setup: Setup, recipes: dict[str, tuple[InstallRecipe, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Microsoft Defender blocks `powershell -Command "irm … | iex"` on the command line
    # ("Could not start powershell.exe: Access denied"), so the one-liner goes in on stdin.
    one_liner = "irm https://ollama.com/install.ps1 | iex"
    recipes["ollama"] = (
        fake_recipe("ollama", "ollama", "").model_copy(
            update={"argv": ("powershell", "-NoProfile", "-Command", one_liner)}
        ),
    )
    powershell = r"C:\WINDOWS\System32\WindowsPowerShell\v1.0\powershell.EXE"
    monkeypatch.setattr(
        engine_setup,
        "find_cli",
        lambda name, *_a: LocatedTool(powershell, "path") if name == "powershell" else None,
    )
    # Set by PowerShell 7 for every program it starts; Windows PowerShell must not see it.
    monkeypatch.setenv("PSModulePath", "C:/Program Files/PowerShell/7/Modules")
    started: list[tuple[list[str], str | None]] = []
    envs: list[dict[str, str]] = []
    real_start = InstallRunner.start

    def start(
        self: InstallRunner, engine_id: str, recipe: InstallRecipe, argv: list[str], **kw: Any
    ) -> InstallRun:
        started.append((list(argv), kw.get("stdin")))
        envs.append(kw["env"])
        echo = [sys.executable, "-c", "import sys\nprint(sys.stdin.read().strip())"]
        return real_start(self, engine_id, recipe, echo, **kw)

    monkeypatch.setattr(InstallRunner, "start", start)

    response = await setup.client.post(
        "/api/engines/ollama/install",
        json={"recipe_id": "ollama.linux.script"},
        headers=WITH_ORIGIN,
    )

    assert response.status_code == 202, response.text
    assert response.json()["recipe"]["command"].endswith(f"-Command '{one_liner}'")
    assert started == [([powershell, "-NoProfile", "-Command", "-"], one_liner + "\n")]
    assert not any(key.upper() == "PSMODULEPATH" for key in envs[0])
    assert "PATH" in {key.upper() for key in envs[0]}
    assert (await wait_install(setup, "ollama"))["status"] == "succeeded"
    events = parse_sse((await setup.client.get("/api/engines/ollama/install/events")).text)
    assert f'"text":"{one_liner}"' in events[0]["data"]


async def test_a_terminal_recipe_without_a_terminal_says_copy_the_command(setup: Setup) -> None:
    setup.terminals.result = False

    response = await setup.client.post(
        "/api/engines/ollama/install",
        json={"recipe_id": "ollama.linux.script"},
        headers=WITH_ORIGIN,
    )

    assert response.json()["status"] == "not_opened"


async def test_a_vanished_requirement_means_the_plan_changed(
    setup: Setup, recipes: dict[str, tuple[InstallRecipe, ...]]
) -> None:
    recipes["claude-subscription"] = (
        fake_recipe("claude-subscription", "claude", "").model_copy(
            update={"argv": ("obt-no-such-shell", "-c", "true")}
        ),
    )

    response = await setup.client.post(
        "/api/engines/claude-subscription/install",
        json={"recipe_id": "claude-subscription.linux.script"},
        headers=WITH_ORIGIN,
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "plan_changed"


def test_after_an_install_the_tool_is_located_again(data_dir: Path, tmp_path: Path) -> None:
    tool = executable(tmp_path / "bin" / "claude")
    settings = Settings(
        data_dir=data_dir, engines={"claude-subscription": EngineSettings(cli_path=str(tool))}
    )
    state = create_app(settings, options=ServerOptions(static_dir=None)).state.obt
    run = InstallRun(
        id="x",
        engine_id="claude-subscription",
        recipe=fake_recipe("claude-subscription", "claude", ""),
        started_at=state.installs.now(),
    )

    assert app_module.install_finished(state, run) == str(tool)
    # A prerequisite is not the engine's tool: the engine's cli_path does not apply to it.
    node_run = dataclasses.replace(run, recipe=fake_recipe("node", "obt-missing-tool", ""))
    assert app_module.install_finished(state, node_run) is None


# ---------------------------------------------------------------- sign in


async def test_login_opens_the_vendor_sign_in_with_the_located_tool(
    setup: Setup, tmp_path: Path, credential_guard: list[str]
) -> None:
    codex = executable(tmp_path / "tools" / "codex")
    put = await setup.client.put(
        "/api/settings",
        json={"engines": {"codex-cli": {"cli_path": str(codex)}}},
        headers=WITH_ORIGIN,
    )
    assert put.status_code == 200

    response = await setup.client.post("/api/engines/codex-cli/login", headers=WITH_ORIGIN)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["opened"] is True
    assert body["terminal"] == "xterm"
    assert body["command"] == f"{codex} login"
    assert "ChatGPT" in body["instructions"]
    argv, env = setup.terminals.opened[0]
    assert argv == [str(codex), "login"]
    assert env is not None
    assert env["PATH"].split(os.pathsep)[0] == str(codex.parent)
    assert credential_guard == []


async def test_login_without_the_tool_is_409(setup: Setup) -> None:
    response = await setup.client.post(
        "/api/engines/claude-subscription/login", headers=WITH_ORIGIN
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "engine_not_installed"
    assert setup.terminals.opened == []


@pytest.mark.parametrize("engine", ["ollama", "anthropic-api", "fake"])
async def test_login_is_only_for_engines_with_a_sign_in_command(setup: Setup, engine: str) -> None:
    response = await setup.client.post(f"/api/engines/{engine}/login", headers=WITH_ORIGIN)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "login_not_supported"


async def test_login_when_no_terminal_opens_returns_the_command(
    setup: Setup, tmp_path: Path
) -> None:
    claude = executable(tmp_path / "tools" / "claude")
    await setup.client.put(
        "/api/settings",
        json={"engines": {"claude-subscription": {"cli_path": str(claude)}}},
        headers=WITH_ORIGIN,
    )
    setup.terminals.result = False

    body = (
        await setup.client.post("/api/engines/claude-subscription/login", headers=WITH_ORIGIN)
    ).json()

    assert body["opened"] is False
    assert body["command"] == str(claude)
    assert "/login" in body["instructions"]


# ---------------------------------------------------------------- Ollama models


async def test_a_model_download_streams_progress_and_drops_the_cached_health(setup: Setup) -> None:
    await setup.client.get("/api/engines/ollama/health")
    assert (await setup.client.get("/api/engines/ollama/health")).json()["cached"] is True

    started = await setup.client.post(
        "/api/engines/ollama/models/pull", json={"name": "gemma3:4b"}, headers=WITH_ORIGIN
    )

    assert started.status_code == 202, started.text
    assert started.json()["name"] == "gemma3:4b"
    events = parse_sse((await setup.client.get("/api/engines/ollama/models/pull/events")).text)
    progress = [m for m in events if m.get("event") == "progress"]
    assert '"status":"pulling manifest"' in progress[0]["data"]
    assert any('"completed":3338801664' in m["data"] for m in progress)
    assert '"status":"success"' in progress[-1]["data"]
    assert events[-1]["event"] == "finished"
    assert '"status":"succeeded"' in events[-1]["data"]
    status = (await setup.client.get("/api/engines/ollama/models/pull")).json()
    assert status["status"] == "succeeded"
    assert (await setup.client.get("/api/engines/ollama/health")).json()["cached"] is False
    pulls = [r for r in setup.ollama.requests if r.url.path == "/api/pull"]
    assert [json.loads(r.content) for r in pulls] == [{"model": "gemma3:4b", "stream": True}]


async def test_a_failed_download_reports_ollamas_error(setup: Setup) -> None:
    setup.ollama.answers["/api/pull"] = pull_response([{"error": "file does not exist"}])

    await setup.client.post(
        "/api/engines/ollama/models/pull", json={"name": "nope"}, headers=WITH_ORIGIN
    )
    events = parse_sse((await setup.client.get("/api/engines/ollama/models/pull/events")).text)

    assert events[-1]["event"] == "finished"
    assert '"status":"failed"' in events[-1]["data"]
    assert "file does not exist" in events[-1]["data"]


async def test_one_download_at_a_time_and_cancel(setup: Setup) -> None:
    setup.ollama.answers["/api/pull"] = OllamaMock.hang

    first = await setup.client.post(
        "/api/engines/ollama/models/pull", json={"name": "gemma3:4b"}, headers=WITH_ORIGIN
    )
    second = await setup.client.post(
        "/api/engines/ollama/models/pull", json={"name": "qwen3:8b"}, headers=WITH_ORIGIN
    )
    cancelled = await setup.client.delete("/api/engines/ollama/models/pull", headers=WITH_ORIGIN)
    again = await setup.client.delete("/api/engines/ollama/models/pull", headers=WITH_ORIGIN)

    assert first.status_code == 202
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "pull_running"
    assert cancelled.json()["status"] == "cancelled"
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "pull_not_running"


async def test_model_names_are_validated(setup: Setup) -> None:
    response = await setup.client.post(
        "/api/engines/ollama/models/pull", json={"name": "rm -rf /"}, headers=WITH_ORIGIN
    )

    assert response.status_code == 422


async def test_no_download_yet_is_404(setup: Setup) -> None:
    status = await setup.client.get("/api/engines/ollama/models/pull")
    events = await setup.client.get("/api/engines/ollama/models/pull/events")

    assert status.json()["error"]["code"] == "pull_not_found"
    assert events.status_code == 404


async def test_the_recommended_model(setup: Setup) -> None:
    body = (await setup.client.get("/api/engines/ollama/models/recommended")).json()

    assert body["name"] == RECOMMENDED_MODEL
    assert body["installed"] is True
    assert body["size"]

    setup.ollama.answers["/api/tags"] = OllamaMock.refused
    unknown = (await setup.client.get("/api/engines/ollama/models/recommended")).json()
    assert unknown["installed"] is None


# ---------------------------------------------------------------- fake mode


@pytest.fixture
def fast_fake_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        app_module, "FakeSetup", lambda: FakeSetup(line_delay=0.01, pull_delay=0.01)
    )


@pytest.fixture
async def fake_client(
    settings: Settings, fast_fake_setup: None
) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(
        settings,
        options=ServerOptions(static_dir=None, engine_override="fake"),
        sleep=FakeSleep(),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE_URL) as client,
    ):
        yield client


async def health(client: httpx.AsyncClient, engine: str) -> str:
    return (await client.get(f"/api/engines/{engine}/health")).json()["status"]


async def test_fake_mode_simulates_install_then_sign_in(fake_client: httpx.AsyncClient) -> None:
    client = fake_client
    assert await health(client, "claude-subscription") == "not_installed"
    early = await client.post("/api/engines/claude-subscription/login", headers=WITH_ORIGIN)
    assert early.status_code == 409

    plan = (await client.get("/api/engines/claude-subscription/install-plan")).json()
    assert plan["simulated"] is True
    assert plan["recipe"]["id"] == "fake.claude-subscription"
    assert plan["recipe"]["mode"] == "background"
    started = await client.post(
        "/api/engines/claude-subscription/install",
        json={"recipe_id": plan["recipe"]["id"]},
        headers=WITH_ORIGIN,
    )
    assert started.status_code == 202
    events = parse_sse((await client.get("/api/engines/claude-subscription/install/events")).text)
    assert [m["event"] for m in events] == ["line"] * 6 + ["finished"]
    assert "/fake/bin/claude" in events[-1]["data"]
    assert await health(client, "claude-subscription") == "auth_required"

    login = (
        await client.post("/api/engines/claude-subscription/login", headers=WITH_ORIGIN)
    ).json()
    assert login["opened"] is True
    assert login["terminal"] == "fake"
    assert login["command"] == "/fake/bin/claude"
    assert await health(client, "claude-subscription") == "ok"


async def test_fake_mode_simulates_ollama_and_its_model(fake_client: httpx.AsyncClient) -> None:
    client = fake_client
    plan = (await client.get("/api/engines/ollama/install-plan")).json()
    await client.post(
        "/api/engines/ollama/install", json={"recipe_id": plan["recipe"]["id"]}, headers=WITH_ORIGIN
    )
    await client.get("/api/engines/ollama/install/events")
    assert await health(client, "ollama") == "error"
    assert (await client.get("/api/engines/ollama/models/recommended")).json()["installed"] is False

    await client.post(
        "/api/engines/ollama/models/pull", json={"name": RECOMMENDED_MODEL}, headers=WITH_ORIGIN
    )
    events = parse_sse((await client.get("/api/engines/ollama/models/pull/events")).text)

    assert events[-1]["event"] == "finished"
    assert '"status":"succeeded"' in events[-1]["data"]
    assert await health(client, "ollama") == "ok"
    assert (await client.get("/api/engines/ollama/models/recommended")).json()["installed"] is True


async def test_fake_mode_reports_configured_from_the_simulation(
    fake_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    async def configured() -> dict[str, bool | None]:
        engines = (await fake_client.get("/api/engines")).json()
        return {engine["id"]: engine["configured"] for engine in engines}

    assert await configured() == {
        "claude-subscription": False,
        "anthropic-api": False,
        "codex-cli": False,
        "gemini-cli": False,
        "ollama": False,
        "fake": True,
    }
    plan = (await fake_client.get("/api/engines/codex-cli/install-plan")).json()
    await fake_client.post(
        "/api/engines/codex-cli/install",
        json={"recipe_id": plan["recipe"]["id"]},
        headers=WITH_ORIGIN,
    )
    await fake_client.get("/api/engines/codex-cli/install/events")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-e2e-not-a-real-key-0000")

    after = await configured()
    # Installed counts as set up; the sign-in is the health check's to tell.
    assert (after["codex-cli"], after["anthropic-api"]) == (True, True)
    assert await health(fake_client, "codex-cli") == "auth_required"


async def test_fake_mode_leaves_other_engines_alone(fake_client: httpx.AsyncClient) -> None:
    api = (await fake_client.get("/api/engines/anthropic-api/install-plan")).json()

    assert api["status"] == "not_needed"
    assert api["simulated"] is False
    assert await health(fake_client, "fake") == "ok"


async def test_fake_mode_answers_the_api_key_health_without_the_api(
    fake_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    body = (await fake_client.get("/api/engines/anthropic-api/health")).json()
    assert (body["status"], body["message"]) == (
        "auth_required",
        "Fake mode: no Anthropic API key is set.",
    )

    credentials.save_api_key("anthropic-api", "sk-ant-api03-e2e-not-a-real-key-0000")
    try:
        saved = (await fake_client.get("/api/engines/anthropic-api/health?fresh=true")).json()
    finally:
        credentials.delete_api_key("anthropic-api")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-e2e-not-a-real-key-0000")
    env = (await fake_client.get("/api/engines/anthropic-api/health?fresh=true")).json()

    assert (saved["status"], env["status"]) == ("ok", "ok")


async def test_without_fake_mode_there_is_no_simulation(setup: Setup) -> None:
    state = setup.app.state.obt
    assert state.fake_setup is None
    plan = (await setup.client.get("/api/engines/claude-subscription/install-plan")).json()
    assert not plan["recipe"]["id"].startswith("fake.")


async def test_shutdown_stops_a_running_install_and_download(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, recipes: dict[str, Any]
) -> None:
    monkeypatch.setattr(
        engine_setup,
        "plan_install",
        lambda engine_id, platform, which: plan_module.plan_install(
            engine_id, platform, which, recipes=recipes
        ),
    )
    # The fake recipes are Linux ones: plan for Linux whatever OS runs the test.
    monkeypatch.setattr(engine_setup, "setup_platform", lambda: "linux")
    monkeypatch.setattr(engine_setup, "setup_which", lambda: lambda _name: None)
    mock = OllamaMock(pull=OllamaMock.hang)
    app = create_app(
        settings,
        engine_registry=registry_with(mock),
        options=ServerOptions(static_dir=None),
        install_runner=InstallRunner(cwd=tmp_path),
    )
    state = app.state.obt
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE_URL) as client,
    ):
        started = await client.post(
            "/api/engines/codex-cli/install",
            json={"recipe_id": "codex-cli.linux.script"},
            headers=WITH_ORIGIN,
        )
        pulled = await client.post(
            "/api/engines/ollama/models/pull", json={"name": "gemma3:4b"}, headers=WITH_ORIGIN
        )
        assert started.status_code == 202, started.text
        assert pulled.status_code == 202, pulled.text
        install = state.installs.latest("codex-cli")
        pull = state.pulls.latest

    assert install.status == "cancelled"
    assert pull.status == "cancelled"


async def test_the_pull_manager_tolerates_a_failing_hook() -> None:
    from openbooktranslation.server.model_pull import PullManager

    async def pull(_name: str) -> AsyncIterator[Any]:
        from openbooktranslation.engines.ollama import PullProgress

        yield PullProgress(status="success")

    def broken(_pull: object) -> None:
        raise RuntimeError("boom")

    manager = PullManager(lambda: pull, on_finished=broken)
    started = manager.start("gemma3:4b")
    await manager.wait(started)

    assert started.status == "succeeded"


async def test_progress_reports_are_thinned_out() -> None:
    from openbooktranslation.engines.ollama import PullProgress
    from openbooktranslation.server.model_pull import PullManager, PullProgressEvent

    async def pull(_name: str) -> AsyncIterator[PullProgress]:
        yield PullProgress(status="pulling manifest")
        for done in range(1, 101):
            yield PullProgress(status="pulling abc", digest="sha256:abc", total=100, completed=done)
        yield PullProgress(status="success")

    manager = PullManager(lambda: pull, monotonic=lambda: 0.0)
    started = manager.start("m")
    await manager.wait(started)

    progress = [e for e in started.log.events() if isinstance(e, PullProgressEvent)]
    # The first report of each status, the completed part, and success.
    assert [(e.status, e.completed) for e in progress] == [
        ("pulling manifest", None),
        ("pulling abc", 1),
        ("pulling abc", 100),
        ("success", None),
    ]


# ---------------------------------------------------------------- start Ollama


@dataclass
class Starts:
    calls: list[tuple[tuple[str, ...], str]] = field(default_factory=list)
    error: OSError | None = None

    def __call__(self, argv: tuple[str, ...], platform: str, **_kw: Any) -> None:
        self.calls.append((argv, platform))
        if self.error is not None:
            raise self.error


@pytest.fixture
def starts(monkeypatch: pytest.MonkeyPatch) -> Starts:
    starts = Starts()
    monkeypatch.setattr(engine_setup, "start_detached", starts)
    # No systemd service, whatever the machine running the tests has.
    monkeypatch.setattr(
        engine_setup,
        "start_plan",
        lambda path, platform: start_plan(path, platform, exists=no_file),
    )
    return starts


def no_file(_path: str) -> bool:
    return False


def installed_ollama(monkeypatch: pytest.MonkeyPatch, path: str = "/usr/local/bin/ollama") -> None:
    monkeypatch.setattr(ollama_module, "find_ollama", lambda env=None: path)


async def test_an_installed_but_stopped_ollama_can_be_started(
    setup: Setup, starts: Starts, monkeypatch: pytest.MonkeyPatch
) -> None:
    installed_ollama(monkeypatch)
    setup.ollama.answers["/api/tags"] = OllamaMock.refused

    before = (await setup.client.get("/api/engines/ollama/health")).json()
    response = await setup.client.post("/api/engines/ollama/start", headers=WITH_ORIGIN)

    assert (before["status"], before["can_start"]) == ("error", True)
    assert "installed (/usr/local/bin/ollama) but not running" in before["message"]
    assert response.status_code == 200, response.text
    assert response.json() == {
        "engine": "ollama",
        "started": True,
        "command": "/usr/local/bin/ollama serve",
        "message": "Ollama is starting.",
    }
    assert starts.calls == [(("/usr/local/bin/ollama", "serve"), "linux")]
    setup.ollama.answers["/api/tags"] = tags_response([RECOMMENDED_MODEL])
    after = (await setup.client.get("/api/engines/ollama/health")).json()
    assert (after["status"], after["can_start"], after["cached"]) == ("ok", False, False)


async def test_ollama_as_a_linux_service_needs_the_user(
    setup: Setup, starts: Starts, monkeypatch: pytest.MonkeyPatch
) -> None:
    installed_ollama(monkeypatch)
    monkeypatch.setattr(
        engine_setup,
        "start_plan",
        lambda path, platform: start_plan(
            path, platform, exists=lambda p: p == "/etc/systemd/system/ollama.service"
        ),
    )

    body = (await setup.client.post("/api/engines/ollama/start", headers=WITH_ORIGIN)).json()

    assert body["started"] is False
    assert body["command"] == "sudo systemctl start ollama"
    assert "system service" in body["message"]
    assert starts.calls == []


async def test_a_start_that_fails_gives_the_command(
    setup: Setup, starts: Starts, monkeypatch: pytest.MonkeyPatch
) -> None:
    installed_ollama(monkeypatch)
    starts.error = PermissionError(13, "Access denied")

    body = (await setup.client.post("/api/engines/ollama/start", headers=WITH_ORIGIN)).json()

    assert body["started"] is False
    assert body["command"] == "/usr/local/bin/ollama serve"
    assert body["message"].startswith("Could not start Ollama: Access denied.")


async def test_start_refusals(
    setup: Setup, starts: Starts, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = await setup.client.post("/api/engines/ollama/start", headers=WITH_ORIGIN)
    other = await setup.client.post("/api/engines/claude-subscription/start", headers=WITH_ORIGIN)
    unknown = await setup.client.post("/api/engines/nope/start", headers=WITH_ORIGIN)
    foreign = await setup.client.post("/api/engines/ollama/start", headers=FOREIGN)
    installed_ollama(monkeypatch)
    monkeypatch.setattr(OllamaEngine, "is_local", property(lambda _self: False))
    remote = await setup.client.post("/api/engines/ollama/start", headers=WITH_ORIGIN)

    assert (missing.status_code, missing.json()["error"]["code"]) == (409, "engine_not_installed")
    assert (other.status_code, other.json()["error"]["code"]) == (400, "start_not_supported")
    assert unknown.status_code == 404
    assert foreign.status_code == 403
    assert (remote.status_code, remote.json()["error"]["code"]) == (409, "not_local")
    assert starts.calls == []


async def test_fake_mode_starts_nothing(fake_client: httpx.AsyncClient) -> None:
    body = (await fake_client.post("/api/engines/ollama/start", headers=WITH_ORIGIN)).json()

    assert body["started"] is False
    assert body["message"] == "Fake mode: nothing is started."
