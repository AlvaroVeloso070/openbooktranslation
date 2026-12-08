"""The app factory: errors, static UI, lifespan, health, engines, presets, OpenAPI export."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from openbooktranslation import __version__
from openbooktranslation.engines import ollama
from openbooktranslation.engines.base import EngineHealth, HealthStatus
from openbooktranslation.engines.fake import FakeEngine
from openbooktranslation.engines.registry import EngineInfo, EngineRegistry, get_engine_info
from openbooktranslation.pipeline.config import PipelineConfig
from openbooktranslation.pipeline.jobs import JobManager
from openbooktranslation.server import ServerOptions, create_app
from openbooktranslation.server.app import UI_NOT_BUILT
from openbooktranslation.server.health import HealthCache
from openbooktranslation.server.openapi import (
    EXPORTED_VERSION,
    OPENAPI_PATH,
    main,
    openapi_schema,
    render,
)
from openbooktranslation.settings import Settings

from .conftest import Api, client_for

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------- basics


async def test_health_reports_the_version(api: Api) -> None:
    response = await api.client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "version": __version__,
        "engine_override": None,
        "app_window": False,
    }


async def test_health_tells_the_ui_it_runs_in_the_app_window(settings: Settings) -> None:
    """``obt launch`` with the app window (ADR 0018): the UI then asks before the window
    closes while a translation runs."""
    app = create_app(settings, options=ServerOptions(static_dir=None, app_window=True))

    async with client_for(app) as client:
        response = await client.get("/api/health")

    assert response.json()["app_window"] is True


async def test_fastapi_native_telemetry_is_off(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No telemetry: even when OpenTelemetry providers look configured (as FastAPI 0.165 wrongly
    # concluded with opentelemetry-api 1.46, which then failed every request), and with the
    # auto-configure switch set, FastAPI's telemetry wrapper never runs.
    monkeypatch.setenv("FASTAPI_OTEL_AUTO_CONFIGURE", "true")
    monkeypatch.setattr("fastapi.telemetry._asgi._unconfigured", lambda _provider: False)

    async def telemetry_wrapper(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("FastAPI telemetry must stay off")

    monkeypatch.setattr(
        "fastapi.telemetry._asgi.NativeTelemetry.__call__", telemetry_wrapper, raising=True
    )
    app = create_app(settings, options=ServerOptions(static_dir=None))

    async with client_for(app) as client:
        response = await client.get("/api/health")

    assert response.status_code == 200


async def test_an_unknown_api_route_is_a_json_404(api: Api) -> None:
    for path in ("/api/nope", "/api"):
        response = await api.client.get(path)
        assert response.status_code == 404
        assert response.json()["error"]["code"] in ("not_found",)


async def test_a_wrong_method_uses_the_error_format(api: Api) -> None:
    response = await api.client.delete("/api/health")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"


async def test_unexpected_errors_are_500_without_details(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(settings, options=ServerOptions(static_dir=None))

    async def boom() -> list[str]:
        raise RuntimeError("secret internals")

    monkeypatch.setattr(app.state.obt.store, "list_projects", boom)
    async with client_for(app, raise_app_exceptions=False) as client:
        response = await client.get("/api/projects")

    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "internal_error", "message": "internal error; see the server log"}
    }


async def test_the_lifespan_shuts_the_job_manager_down(settings: Settings) -> None:
    manager = JobManager()
    calls: list[str] = []

    async def shutdown() -> None:
        calls.append("shutdown")

    manager.shutdown = shutdown  # type: ignore[method-assign]
    app = create_app(settings, job_manager=manager, options=ServerOptions(static_dir=None))

    async with app.router.lifespan_context(app):
        assert calls == []
    assert calls == ["shutdown"]


async def test_the_lifespan_unloads_the_ollama_models_after_the_jobs_stop(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = JobManager()
    calls: list[str] = []

    async def shutdown() -> None:
        calls.append("jobs stopped")

    async def release() -> None:
        calls.append("ollama models unloaded")

    manager.shutdown = shutdown  # type: ignore[method-assign]
    monkeypatch.setattr(ollama, "release_loaded_models", release)
    app = create_app(settings, job_manager=manager, options=ServerOptions(static_dir=None))

    async with app.router.lifespan_context(app):
        assert calls == []
    assert calls == ["jobs stopped", "ollama models unloaded"]


def test_an_invalid_engine_override_is_refused(settings: Settings) -> None:
    from openbooktranslation.server.fake_script import FakeScriptError

    with pytest.raises(FakeScriptError, match="only accepts fake"):
        create_app(settings, options=ServerOptions(engine_override="claude-subscription"))


# ---------------------------------------------------------------- static UI


async def test_without_a_built_ui_the_root_explains_how_to_build_it(api: Api) -> None:
    response = await api.client.get("/")

    assert response.status_code == 200
    assert response.json() == {"message": UI_NOT_BUILT}
    assert "pnpm -C web build" in UI_NOT_BUILT


@pytest.fixture
def static_dir(tmp_path: Path) -> Path:
    root = tmp_path / "static"
    (root / "_app" / "immutable").mkdir(parents=True)
    (root / "index.html").write_text(
        "<!doctype html><html><body><script>start()</script></body></html>", encoding="utf-8"
    )
    (root / "_app" / "immutable" / "app.js").write_text("console.log(1)", encoding="utf-8")
    (root / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("outside", encoding="utf-8")
    return root


async def test_the_built_ui_is_served_with_an_spa_fallback(
    settings: Settings, static_dir: Path
) -> None:
    app = create_app(settings, options=ServerOptions(static_dir=static_dir))
    async with client_for(app) as client:
        index = await client.get("/")
        route = await client.get("/projects/some-book/review")
        asset = await client.get("/_app/immutable/app.js")
        icon = await client.get("/favicon.svg")
        missing_asset = await client.get("/_app/immutable/missing.js")
        traversal = await client.get("/..%2Fsecret.txt")

    assert index.status_code == 200
    assert index.headers["content-type"].startswith("text/html")
    assert "start()" in index.text
    assert route.text == index.text
    # The inline boot script is allowed by its hash, not by 'unsafe-inline'.
    assert "'sha256-" in index.headers["content-security-policy"]
    assert asset.text == "console.log(1)"
    assert "immutable" in asset.headers["cache-control"]
    assert icon.headers["cache-control"] == "no-cache"
    assert missing_asset.status_code == 404
    assert "outside" not in traversal.text


# ---------------------------------------------------------------- presets and schema


async def test_presets_come_without_languages(api: Api) -> None:
    response = await api.client.get("/api/presets")

    assert response.status_code == 200
    presets = {preset["name"]: preset["config"] for preset in response.json()}
    assert set(presets) == {"fast", "quality"}
    assert presets["fast"]["engine"]["effort"] == "low"
    assert presets["quality"]["engine"]["effort"] == "high"
    assert "target_language" not in presets["fast"]
    # Applying a preset to a project means: preset + the project's languages.
    PipelineConfig.model_validate({**presets["quality"], "target_language": "pt-BR"})


async def test_the_pipeline_json_schema_is_served(api: Api) -> None:
    response = await api.client.get("/api/schema/pipeline")

    assert response.status_code == 200
    schema = response.json()
    assert schema == PipelineConfig.model_json_schema()
    assert "target_language" in schema["required"]


# ---------------------------------------------------------------- engines


async def test_engines_are_listed_with_capabilities_and_hints(api: Api) -> None:
    response = await api.client.get("/api/engines")

    assert response.status_code == 200
    engines = {engine["id"]: engine for engine in response.json()}
    assert list(engines) == [
        "claude-subscription",
        "anthropic-api",
        "codex-cli",
        "gemini-cli",
        "ollama",
        "fake",
    ]
    assert engines["claude-subscription"]["subscription_based"] is True
    assert engines["ollama"]["capabilities"]["structured_output"] is True
    assert "/login" in engines["claude-subscription"]["setup_hint"]
    assert engines["fake"]["capabilities"]["structured_output"] is True


class CountingEngine(FakeEngine):
    calls = 0

    async def health(self) -> EngineHealth:
        type(self).calls += 1
        return await super().health()


def _registry(health: EngineHealth, engine_id: str = "probe") -> EngineRegistry:
    CountingEngine.calls = 0
    base = get_engine_info("claude-subscription")
    info = EngineInfo(
        id=engine_id,
        display_name="Probe",
        subscription_based=True,
        setup_hint="Install the probe CLI, then log in.",
        capabilities=base.capabilities,
        factory=lambda **_: CountingEngine(health=health),
    )
    return EngineRegistry([info])


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_engine_health_is_cached_for_30_seconds(settings: Settings) -> None:
    registry = _registry(EngineHealth.ok("ready"))
    clock = Clock()
    cache = HealthCache(registry, monotonic=clock, now=lambda: datetime(2026, 12, 4, tzinfo=UTC))
    app = create_app(
        settings,
        engine_registry=registry,
        health_cache=cache,
        options=ServerOptions(static_dir=None),
    )
    async with client_for(app) as client:
        first = (await client.get("/api/engines/probe/health")).json()
        clock.now += 29
        second = (await client.get("/api/engines/probe/health")).json()
        clock.now += 2
        third = (await client.get("/api/engines/probe/health")).json()

    assert CountingEngine.calls == 2
    assert (first["cached"], second["cached"], third["cached"]) == (False, True, False)
    assert first["status"] == "ok"
    assert first["message"] == "ready"
    assert first["hint"] is None
    assert first["checked_at"] == "2026-12-04T00:00:00Z"


async def test_a_fresh_health_check_skips_the_cache(settings: Settings) -> None:
    # The web UI asks `fresh=true` every 5 s while it waits for a sign-in (E15-4).
    registry = _registry(EngineHealth.ok("ready"))
    cache = HealthCache(registry, monotonic=Clock())
    app = create_app(
        settings,
        engine_registry=registry,
        health_cache=cache,
        options=ServerOptions(static_dir=None),
    )
    async with client_for(app) as client:
        first = (await client.get("/api/engines/probe/health")).json()
        fresh = (await client.get("/api/engines/probe/health?fresh=true")).json()
        cached = (await client.get("/api/engines/probe/health")).json()

    assert CountingEngine.calls == 2
    assert (first["cached"], fresh["cached"], cached["cached"]) == (False, False, True)


async def test_concurrent_fresh_checks_share_one_probe() -> None:
    gate = asyncio.Event()

    class SlowEngine(CountingEngine):
        async def health(self) -> EngineHealth:
            await gate.wait()
            return await super().health()

    base = get_engine_info("claude-subscription")
    info = EngineInfo(
        id="slow",
        display_name="Slow",
        subscription_based=True,
        setup_hint="",
        capabilities=base.capabilities,
        factory=lambda **_: SlowEngine(health=EngineHealth.ok("ready")),
    )
    SlowEngine.calls = 0
    clock = Clock()
    cache = HealthCache(EngineRegistry([info]), monotonic=clock)
    first = asyncio.ensure_future(cache.check("slow", fresh=True))
    await asyncio.sleep(0)
    second = asyncio.ensure_future(cache.check("slow", fresh=True))
    await asyncio.sleep(0)
    clock.now += 1  # the probe ends after the second check was asked
    gate.set()
    results = await asyncio.gather(first, second)

    assert SlowEngine.calls == 1
    assert [r.cached for r in results] == [False, True]


async def test_a_not_installed_engine_surfaces_its_setup_hint(settings: Settings) -> None:
    health = EngineHealth(status=HealthStatus.NOT_INSTALLED, message="probe not found on PATH")
    app = create_app(
        settings, engine_registry=_registry(health), options=ServerOptions(static_dir=None)
    )
    async with client_for(app) as client:
        response = await client.get("/api/engines/probe/health")

    body = response.json()
    assert body["status"] == "not_installed"
    assert body["message"] == "probe not found on PATH"
    assert body["hint"] == "Install the probe CLI, then log in."


async def test_the_engine_hint_wins_over_the_setup_hint(settings: Settings) -> None:
    health = EngineHealth(status=HealthStatus.AUTH_REQUIRED, hint="run `probe login`")
    app = create_app(
        settings, engine_registry=_registry(health), options=ServerOptions(static_dir=None)
    )
    async with client_for(app) as client:
        body = (await client.get("/api/engines/probe/health")).json()

    assert (body["status"], body["hint"]) == ("auth_required", "run `probe login`")


async def test_a_crashing_health_check_is_reported_as_an_error(settings: Settings) -> None:
    def broken(**_options: object) -> FakeEngine:
        raise RuntimeError("cannot start")

    info = EngineInfo(
        id="broken",
        display_name="Broken",
        subscription_based=False,
        setup_hint="Reinstall it.",
        capabilities=get_engine_info("fake").capabilities,
        factory=broken,
    )
    app = create_app(
        settings, engine_registry=EngineRegistry([info]), options=ServerOptions(static_dir=None)
    )
    async with client_for(app) as client:
        body = (await client.get("/api/engines/broken/health")).json()

    assert body["status"] == "error"
    assert body["message"] == "RuntimeError: cannot start"
    assert body["hint"] == "Reinstall it."


async def test_a_slow_health_check_times_out(settings: Settings) -> None:
    import asyncio

    class Slow(FakeEngine):
        async def health(self) -> EngineHealth:
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

    info = EngineInfo(
        id="slow",
        display_name="Slow",
        subscription_based=False,
        setup_hint="Wait.",
        capabilities=get_engine_info("fake").capabilities,
        factory=lambda **_: Slow(),
    )
    registry = EngineRegistry([info])
    cache = HealthCache(registry, timeout=0.01)
    app = create_app(
        settings, engine_registry=registry, health_cache=cache, options=ServerOptions()
    )
    async with client_for(app) as client:
        body = (await client.get("/api/engines/slow/health")).json()

    assert (body["status"], body["message"]) == ("error", "health check timed out")


async def test_an_unknown_engine_is_a_404(api: Api) -> None:
    response = await api.client.get("/api/engines/nope/health")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "engine_not_found"


async def test_listing_engines_never_runs_a_health_check(settings: Settings) -> None:
    registry = _registry(EngineHealth.ok())
    app = create_app(settings, engine_registry=registry, options=ServerOptions(static_dir=None))
    async with client_for(app) as client:
        await client.get("/api/engines")
        await client.get("/api/health")

    assert CountingEngine.calls == 0


# ---------------------------------------------------------------- OpenAPI


def test_the_openapi_schema_generates() -> None:
    schema = openapi_schema()

    assert schema["info"]["title"] == "OpenBookTranslation"
    paths = schema["paths"]
    assert "/api/projects/{slug}/jobs/{job_id}/events" in paths
    assert paths["/api/projects"]["post"]["operationId"] == "import_project"
    components = schema["components"]["schemas"]
    for name in ("ErrorResponse", "JobSnapshot", "JobEvent", "PipelineConfig", "BlockOut"):
        assert name in components


async def test_the_exported_schema_does_not_carry_the_app_version(api: Api) -> None:
    # The version changes with every commit (hatch-vcs); the checked-in file must not.
    assert openapi_schema()["info"]["version"] == EXPORTED_VERSION

    served = await api.client.get("/api/openapi.json")
    assert served.json()["info"]["version"] == __version__


def test_the_exported_openapi_file_is_up_to_date() -> None:
    exported = REPO_ROOT / OPENAPI_PATH
    expected = render(openapi_schema())

    assert exported.is_file(), f"missing {OPENAPI_PATH}"
    assert exported.read_text(encoding="utf-8") == expected, (
        f"{OPENAPI_PATH} is out of date; regenerate it with "
        "`uv run python -m openbooktranslation.server.openapi`"
    )


def test_the_export_command_writes_the_file(tmp_path: Path) -> None:
    out = tmp_path / "nested" / "openapi.json"

    assert main([str(out)]) == 0

    assert json.loads(out.read_text(encoding="utf-8"))["openapi"].startswith("3.")
