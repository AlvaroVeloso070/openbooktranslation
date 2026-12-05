"""The per-engine ``cli_path`` setting over the API (E15-1): read and written with
``/api/settings``, used by health checks and jobs, and a change drops the cached health."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from openbooktranslation.engines.base import Engine, EngineHealth
from openbooktranslation.engines.codex_cli import CodexCliEngine
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.engines.registry import EngineInfo, EngineRegistry, get_engine_info
from openbooktranslation.pipeline.config import load_preset
from openbooktranslation.server import ServerOptions, create_app
from openbooktranslation.settings import Settings

from .conftest import ORIGIN, Api, client_for


async def put(api: Api, body: dict[str, Any]) -> Any:
    return await api.client.put("/api/settings", json=body, headers={"Origin": ORIGIN})


def settings_file(data_dir: Path) -> dict[str, Any]:
    return yaml.safe_load((data_dir / "settings.yaml").read_text(encoding="utf-8")) or {}


async def test_engines_list_names_the_cli_tools(api: Api) -> None:
    engines = {e["id"]: e for e in (await api.client.get("/api/engines")).json()}

    assert engines["claude-subscription"]["cli_name"] == "claude"
    assert engines["codex-cli"]["cli_name"] == "codex"
    assert engines["gemini-cli"]["cli_name"] == "gemini"
    assert engines["anthropic-api"]["cli_name"] is None
    assert engines["ollama"]["cli_name"] is None


async def test_cli_path_round_trips_and_merges_by_engine(api: Api, tmp_path: Path) -> None:
    codex = str(tmp_path / "tools" / "codex")
    gemini = str(tmp_path / "node" / "bin")

    first = await put(api, {"engines": {"codex-cli": {"cli_path": codex}}})
    second = await put(api, {"engines": {"gemini-cli": {"cli_path": gemini}}})

    assert first.status_code == 200, first.text
    assert second.json()["engines"] == {
        "codex-cli": {"cli_path": codex},
        "gemini-cli": {"cli_path": gemini},
    }
    assert settings_file(api.settings.data_dir)["engines"] == {
        "codex-cli": {"cli_path": codex},
        "gemini-cli": {"cli_path": gemini},
    }
    assert (await api.client.get("/api/settings")).json()["engines"] == second.json()["engines"]


async def test_cli_path_is_reset_by_null_or_empty(api: Api, tmp_path: Path) -> None:
    path = str(tmp_path / "codex")
    await put(api, {"engines": {"codex-cli": {"cli_path": path}, "gemini-cli": {"cli_path": path}}})

    response = await put(api, {"engines": {"codex-cli": None, "gemini-cli": {"cli_path": "  "}}})

    assert response.json()["engines"] == {}
    assert "engines" not in settings_file(api.settings.data_dir)


async def test_engines_null_resets_every_engine(api: Api, tmp_path: Path) -> None:
    await put(api, {"engines": {"codex-cli": {"cli_path": str(tmp_path / "codex")}}})

    response = await put(api, {"engines": None})

    assert response.json()["engines"] == {}


async def test_left_out_engines_keep_their_path(api: Api, tmp_path: Path) -> None:
    path = str(tmp_path / "codex")
    await put(api, {"engines": {"codex-cli": {"cli_path": path}}})

    response = await put(api, {"max_upload_mb": 10})

    assert response.json()["engines"] == {"codex-cli": {"cli_path": path}}


async def test_invalid_cli_paths_are_a_422_with_field_paths(api: Api) -> None:
    cases = [
        ({"codex-cli": {"cli_path": "relative/codex"}}, "engines.codex-cli.cli_path"),
        ({"anthropic-api": {"cli_path": "/usr/bin/x"}}, "engines"),
        ({"nope": {"cli_path": "/usr/bin/x"}}, "engines"),
    ]
    for engines, path in cases:
        response = await put(api, {"engines": engines})

        assert response.status_code == 422, engines
        paths = [field["path"] for field in response.json()["error"]["fields"]]
        assert path in paths, (engines, paths)
    assert not (api.settings.data_dir / "settings.yaml").exists()


def recording_registry(created: list[dict[str, Any]]) -> EngineRegistry:
    """The real codex-cli metadata, with a factory that records its options."""

    def factory(**options: Any) -> Engine:
        created.append(options)
        return FakeEngine(health=EngineHealth.ok())

    info = get_engine_info("codex-cli")
    return EngineRegistry(
        [
            EngineInfo(
                id=info.id,
                display_name=info.display_name,
                subscription_based=info.subscription_based,
                setup_hint=info.setup_hint,
                capabilities=info.capabilities,
                factory=factory,
                cli_name=info.cli_name,
            )
        ]
    )


async def test_health_checks_use_the_cli_path_and_a_change_drops_the_cache(
    data_dir: Path, tmp_path: Path
) -> None:
    created: list[dict[str, Any]] = []
    app = create_app(
        Settings(data_dir=data_dir),
        engine_registry=recording_registry(created),
        options=ServerOptions(static_dir=None),
    )
    path = str(tmp_path / "codex")
    async with client_for(app) as client:
        assert (await client.get("/api/engines/codex-cli/health")).status_code == 200
        assert (await client.get("/api/engines/codex-cli/health")).json()["cached"] is True
        response = await client.put(
            "/api/settings",
            json={"engines": {"codex-cli": {"cli_path": path}}},
            headers={"Origin": ORIGIN},
        )
        assert response.status_code == 200
        after = (await client.get("/api/engines/codex-cli/health")).json()
        # an unrelated change keeps the cache
        await client.put("/api/settings", json={"max_upload_mb": 9}, headers={"Origin": ORIGIN})
        kept = (await client.get("/api/engines/codex-cli/health")).json()

    assert created == [{}, {"cli_path": path}]
    assert after["cached"] is False
    assert kept["cached"] is True


async def test_jobs_build_engines_with_the_current_cli_path(data_dir: Path, tmp_path: Path) -> None:
    app = create_app(Settings(data_dir=data_dir), options=ServerOptions(static_dir=None))
    state = app.state.obt
    config = load_preset("fast", target_language="de").model_copy(deep=True)
    config.engine.id = "codex-cli"
    path = str(tmp_path / "codex")
    factory = state.manager._engine_factory  # the factory create_app built

    before = factory(config)
    async with client_for(app) as client:
        await client.put(
            "/api/settings",
            json={"engines": {"codex-cli": {"cli_path": path}}},
            headers={"Origin": ORIGIN},
        )
    after = factory(config)

    assert isinstance(before, CodexCliEngine)
    assert before.cli_path is None
    assert isinstance(after, CodexCliEngine)
    assert after.cli_path == path
