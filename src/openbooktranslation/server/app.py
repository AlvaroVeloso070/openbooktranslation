"""The FastAPI application: routes under ``/api``, local security, the static UI.

:func:`create_app` builds a self-contained app; tests inject fakes (an engine registry, a job
manager, a fake ``sleep`` for SSE heartbeats). ``obt serve`` runs it with uvicorn.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.telemetry import TelemetryConfig

from openbooktranslation import __version__
from openbooktranslation.engines import ollama
from openbooktranslation.engines.install.runner import InstallRun, InstallRunner
from openbooktranslation.engines.locate import find_cli
from openbooktranslation.engines.registry import EngineRegistry
from openbooktranslation.pipeline.events import EventBus
from openbooktranslation.pipeline.jobs import JobManager, settings_engine_factory
from openbooktranslation.server.errors import ApiError, install_error_handlers
from openbooktranslation.server.fake_script import override_factory
from openbooktranslation.server.fake_setup import FakeSetup
from openbooktranslation.server.health import HealthCache
from openbooktranslation.server.model_pull import PullManager
from openbooktranslation.server.routers import (
    blocks,
    config,
    engine_setup,
    exports,
    jobs,
    metadata,
    projects,
    quality,
    system,
)
from openbooktranslation.server.routers import credentials as credentials_router
from openbooktranslation.server.routers import embeddings as embeddings_router
from openbooktranslation.server.routers import settings as settings_router
from openbooktranslation.server.security import (
    LocalSecurityMiddleware,
    content_security_policy,
    inline_script_hashes,
)
from openbooktranslation.server.sse import SleepFn
from openbooktranslation.server.state import EVENT_HISTORY, AppState, ServerOptions
from openbooktranslation.settings import Settings
from openbooktranslation.storage.project import ProjectStore

logger = logging.getLogger(__name__)

API_PREFIX = "/api"
UPLOAD_SLACK_BYTES = 1024 * 1024
"""Allowance for the multipart framing and form fields on top of the file size limit."""
UI_NOT_BUILT = (
    "The web UI is not built. Run `pnpm -C web install && pnpm -C web build`, then restart "
    "`obt serve`. The API is available under /api."
)


# FastAPI's native OpenTelemetry support stays off: no telemetry, and no exporter set up from
# the environment (FASTAPI_OTEL_AUTO_CONFIGURE). Leaving it on also broke every request with
# opentelemetry-api 1.46, which FastAPI 0.165 mistakes for a configured provider.
NO_TELEMETRY: TelemetryConfig = {
    "tracing": False,
    "metrics": False,
    "logs": False,
    "operation_spans": False,
    "auto_configure": False,
}


def create_app(
    settings: Settings,
    *,
    engine_registry: EngineRegistry | None = None,
    job_manager: JobManager | None = None,
    options: ServerOptions | None = None,
    sleep: SleepFn = asyncio.sleep,
    health_cache: HealthCache | None = None,
    install_runner: InstallRunner | None = None,
) -> FastAPI:
    """Build the app.

    Without ``job_manager``, one is created with its own :class:`EventBus` (keeping a ring
    buffer of recent events for SSE replays); ``options.engine_override`` (``fake``) replaces
    the configured engine of every job. ``sleep`` paces the SSE heartbeats (tests pass a fake
    clock). ``install_runner`` runs engine installs (tests shrink its timeout). Raises
    :class:`~openbooktranslation.server.fake_script.FakeScriptError` for an invalid engine
    override.
    """
    opts = options or ServerOptions()
    registry = engine_registry or EngineRegistry()

    # Read at every use: the engines' cli_path can change through PUT /api/settings.
    def cli_path_for(engine_id: str) -> str | None:
        return state.settings.cli_path(engine_id)

    def engine_options(engine_id: str) -> dict[str, Any]:
        cli_path = cli_path_for(engine_id)
        return {} if cli_path is None else {"cli_path": cli_path}

    if job_manager is None:
        factory = override_factory(opts.engine_override) or settings_engine_factory(cli_path_for)
        job_manager = JobManager(
            EventBus(history_size=EVENT_HISTORY),
            engine_factory=factory,
            auto_resume=opts.auto_resume,
        )
    # Engine setup (E15): simulated under --engine-override fake, real otherwise.
    fake_setup = FakeSetup() if opts.engine_override == "fake" else None
    state = AppState(
        settings=settings,
        options=opts,
        store=ProjectStore(settings.data_dir),
        manager=job_manager,
        registry=registry,
        health=health_cache
        or HealthCache(
            registry,
            ttl=opts.health_ttl,
            engine_options=engine_options,
            override=None if fake_setup is None else fake_setup.health,
            configured_override=None if fake_setup is None else fake_setup.configured,
        ),
        run_id=secrets.token_hex(4),
        sleep=sleep,
        installs=install_runner or InstallRunner(),
        fake_setup=fake_setup,
        latest_version=opts.latest_version,
    )

    def on_install_finished(run: InstallRun) -> str | None:
        return install_finished(state, run)

    state.installs.on_finished = on_install_finished
    state.pulls = PullManager(
        engine_setup.default_puller(state),
        on_finished=lambda _pull: state.health.invalidate(engine_setup.OLLAMA),
    )
    state.embedding_downloads = PullManager(embeddings_router.default_puller(state))

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        yield
        await state.installs.shutdown()
        if state.pulls is not None:
            await state.pulls.shutdown()
        if state.embedding_downloads is not None:
            await state.embedding_downloads.shutdown()
        await state.manager.shutdown()
        # Free the memory of the models Ollama loaded for us (Ollama itself keeps running).
        await ollama.release_loaded_models()

    app = FastAPI(
        title="OpenBookTranslation",
        version=__version__,
        summary="Local API of the OpenBookTranslation web UI.",
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=None,  # Swagger UI loads scripts from a CDN: not for a local-only app
        redoc_url=None,
        lifespan=lifespan,
        # Operation ids are the route function names: readable names in the generated client.
        generate_unique_id_function=lambda route: route.name,
        telemetry=NO_TELEMETRY,
    )
    app.state.obt = state
    install_error_handlers(app)
    for module in (
        system,
        engine_setup,
        credentials_router,
        settings_router,
        embeddings_router,
        projects,
        blocks,
        config,
        jobs,
        exports,
        metadata,
        quality,
    ):
        app.include_router(module.router, prefix=API_PREFIX)

    index = None if opts.static_dir is None else opts.static_dir / "index.html"
    _mount_ui(app, opts.static_dir)

    def max_body_bytes() -> int:
        # Read on every request: max_upload_mb can change through PUT /api/settings.
        limit = opts.max_upload_bytes or state.settings.max_upload_mb * 1024 * 1024
        return limit + UPLOAD_SLACK_BYTES

    app.add_middleware(
        LocalSecurityMiddleware,
        bind_host=settings.host,
        max_body_bytes=max_body_bytes,
        csp=content_security_policy(inline_script_hashes(index)),
    )
    app.openapi = lambda: _openapi(app)
    return app


def install_finished(state: AppState, run: InstallRun) -> str | None:
    """After an install: drop the engine's cached health and locate the tool again (in fake
    mode, advance the simulation). Returns where the tool is now."""
    fake = state.fake_setup
    if fake is not None and fake.simulates(run.engine_id):
        if run.status == "succeeded":
            fake.installed(run.engine_id)
        state.health.invalidate(run.engine_id)
        return fake.tool_path(run.engine_id)
    state.health.invalidate(run.engine_id)
    # A prerequisite (Node.js) is not the engine's tool: the engine's cli_path does not apply.
    own_tool = run.recipe.engine_id == run.engine_id
    tool = find_cli(run.recipe.tool, state.settings.cli_path(run.engine_id) if own_tool else None)
    return None if tool is None else tool.path


def _openapi(app: FastAPI) -> dict[str, Any]:
    """The OpenAPI schema, plus the SSE message models (only named in a description)."""
    if app.openapi_schema is None:
        schema = get_openapi(
            title=app.title,
            version=app.version,
            summary=app.summary,
            routes=app.routes,
        )
        components: dict[str, Any] = schema.setdefault("components", {}).setdefault("schemas", {})
        for model in (*jobs.SSE_MODELS, *engine_setup.SSE_MODELS):
            model_schema = model.model_json_schema(ref_template="#/components/schemas/{model}")
            for name, definition in model_schema.pop("$defs", {}).items():
                components.setdefault(name, definition)
            components[model.__name__] = model_schema
        app.openapi_schema = schema
    return app.openapi_schema


def _mount_ui(app: FastAPI, static_dir: Path | None) -> None:
    """Serve the built SPA (with ``index.html`` as the fallback for client-side routes), or a
    JSON hint when it is not built."""

    @app.get("/{path:path}", include_in_schema=False)
    def ui(path: str) -> Response:
        if path == "api" or path.startswith("api/"):
            raise ApiError(404, "not_found", f"no such API route: /{path}")
        index = None if static_dir is None else static_dir / "index.html"
        if static_dir is None or index is None or not index.is_file():
            return JSONResponse({"message": UI_NOT_BUILT})
        root = static_dir.resolve()
        if path:
            candidate = (root / path).resolve()
            if candidate.is_relative_to(root) and candidate.is_file():
                immutable = path.startswith("_app/immutable/")
                cache = "public, max-age=31536000, immutable" if immutable else "no-cache"
                return FileResponse(candidate, headers={"Cache-Control": cache})
            if path.startswith("_app/"):
                raise ApiError(404, "not_found", f"no such file: /{path}")
        return FileResponse(index, media_type="text/html", headers={"Cache-Control": "no-cache"})
