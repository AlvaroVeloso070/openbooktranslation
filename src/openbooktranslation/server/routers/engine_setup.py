"""Engine setup (E15, ADR 0012): install a tool, open its sign-in, download an Ollama model.

The routes that run an installer, open a terminal or start a download require an ``Origin``
header equal to the app's own origin (:func:`~openbooktranslation.server.security.
require_app_origin`): a request without one gets 403 ``forbidden_origin``, unlike the rest of
the API. An install also needs the ``recipe_id`` of the current plan (409 ``plan_changed``).

Reads (the plan, the latest install or download, their event streams) follow the usual rules:
browsers send no ``Origin`` with a same-origin ``EventSource``.

Under ``--engine-override fake`` the plan is a harmless simulation and the sign-in opens
nothing (:mod:`openbooktranslation.server.fake_setup`).
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import AsyncIterator, Callable, Sequence
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query
from fastapi.responses import StreamingResponse

from openbooktranslation.engines.errors import EngineUnavailable
from openbooktranslation.engines.install.log import TaskLog
from openbooktranslation.engines.install.plan import InstallPlan, Which, plan_install, tool_which
from openbooktranslation.engines.install.recipes import command_text, installer_env, stdin_form
from openbooktranslation.engines.install.runner import (
    InstallFinishedEvent,
    InstallLineEvent,
    InstallRun,
)
from openbooktranslation.engines.install.signin import SIGN_IN, sign_in_argv
from openbooktranslation.engines.install.start import display, start_detached, start_plan
from openbooktranslation.engines.install.terminal import open_terminal
from openbooktranslation.engines.locate import child_env, find_cli
from openbooktranslation.engines.ollama import (
    RECOMMENDED_MODEL,
    RECOMMENDED_MODEL_DESCRIPTION,
    RECOMMENDED_MODEL_SIZE,
    OllamaEngine,
    PullProgress,
)
from openbooktranslation.server.errors import ERROR_RESPONSES, ApiError, ErrorResponse
from openbooktranslation.server.model_pull import (
    ModelPull,
    Puller,
    PullFinishedEvent,
    PullManager,
    PullProgressEvent,
)
from openbooktranslation.server.schemas import (
    InstallIn,
    InstallOut,
    InstallPlanOut,
    InstallRecipeOut,
    LoginOut,
    ModelPullIn,
    ModelPullOut,
    RecommendedModelOut,
    StartOut,
)
from openbooktranslation.server.security import AppOriginDep
from openbooktranslation.server.sse import task_event_stream
from openbooktranslation.server.state import AppState, StateDep

router = APIRouter(
    tags=["engine-setup"],
    responses={
        **ERROR_RESPONSES,
        403: {"model": ErrorResponse, "description": "Missing or foreign Origin"},
    },
)

logger = logging.getLogger(__name__)

OLLAMA = "ollama"
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def setup_platform() -> str:
    """The OS the plan is made for (tests replace it)."""
    return sys.platform


def setup_which() -> Which:
    """How the plan checks that a required command exists (tests replace it)."""
    return tool_which()


def _plan(state: AppState, engine_id: str) -> tuple[InstallPlan, bool]:
    """The engine's plan, and whether it is the fake mode's simulation."""
    state.registry.get(engine_id)  # 404 engine_not_found
    if state.fake_setup is not None:
        simulated = state.fake_setup.plan(engine_id)
        if simulated is not None:
            return simulated, True
    return plan_install(engine_id, setup_platform(), setup_which()), False


def _resolve(command: Sequence[str]) -> tuple[list[str], dict[str, str]]:
    """A recipe's command with ``argv[0]`` located (``PATH``, then the standard install
    folders), and the environment to run it in."""
    first = command[0]
    if os.path.isabs(first):
        path: str | None = first
    else:
        tool = find_cli(first)
        path = None if tool is None else tool.path
    if path is None:
        raise ApiError(
            409, "plan_changed", f"`{first}` is no longer available; ask for the plan again"
        )
    return [path, *command[1:]], installer_env(command, child_env(path))


def _install_out(run: InstallRun) -> InstallOut:
    return InstallOut(
        id=run.id,
        engine=run.engine_id,
        recipe=InstallRecipeOut.of(run.recipe),
        status=run.status,
        exit_code=run.exit_code,
        message=run.message,
        tool_path=run.tool_path,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


def _sse(stream: AsyncIterator[str]) -> StreamingResponse:
    return StreamingResponse(stream, media_type="text/event-stream", headers=SSE_HEADERS)


def events_doc(description: str, *models: str) -> dict[int | str, dict[str, Any]]:
    return {
        200: {
            "description": description,
            "content": {
                "text/event-stream": {
                    "schema": {"oneOf": [{"$ref": f"#/components/schemas/{m}"} for m in models]}
                }
            },
        }
    }


def stream_task(state: AppState, log: TaskLog[Any], task_id: str, last_event_id: str | None) -> Any:
    return _sse(
        task_event_stream(
            log,
            task_id=task_id,
            last_event_id=last_event_id,
            heartbeat_interval=state.options.heartbeat_interval,
            sleep=state.sleep,
            stopping=state.stopping,
        )
    )


LastEventIdHeader = Annotated[str | None, Header(alias="Last-Event-ID")]
LastEventIdQuery = Annotated[
    str | None,
    Query(
        alias="last_event_id",
        description="Like the Last-Event-ID header, for clients that cannot set it.",
    ),
]


# ---------------------------------------------------------------- install (E15-3)


@router.get("/engines/{engine_id}/install-plan")
async def get_install_plan(engine_id: str, state: StateDep) -> InstallPlanOut:
    """How the engine's tool would be installed here: the vendor's command, its source and
    whether it runs in the app or in a terminal window; ``manual`` when nothing applies."""
    plan, simulated = _plan(state, engine_id)
    return InstallPlanOut.of(plan, simulated=simulated)


@router.post("/engines/{engine_id}/install", status_code=202, dependencies=[AppOriginDep])
async def install_engine(engine_id: str, body: InstallIn, state: StateDep) -> InstallOut:
    """Run the plan's recipe, after the user confirmed its command.

    A ``background`` recipe starts here (follow ``/install/events``); a ``terminal`` recipe
    opens a terminal window instead (``terminal_opened``, or ``not_opened`` with the command
    to copy). 409 ``plan_changed`` when ``recipe_id`` is not the current plan's,
    ``install_running`` while another install runs. Needs the app's ``Origin`` (403).
    """
    plan, _simulated = _plan(state, engine_id)
    recipe = plan.recipe
    if recipe is None or recipe.id != body.recipe_id:
        raise ApiError(409, "plan_changed", "the install plan has changed; ask for the plan again")
    busy = state.installs.current
    if busy is not None:
        raise ApiError(
            409, "install_running", f"an install is already running (for {busy.engine_id})"
        )
    # In the background, a PowerShell one-liner goes in on stdin, off the command line.
    command, stdin = (
        (list(recipe.argv), None) if recipe.mode == "terminal" else stdin_form(recipe.argv)
    )
    argv, env = _resolve(command)
    if recipe.mode == "terminal":
        started = state.installs.now()
        result = open_terminal(argv, env=env)
        state.health.invalidate(engine_id)
        return InstallOut(
            id=None,
            engine=engine_id,
            recipe=InstallRecipeOut.of(recipe),
            status="terminal_opened" if result.opened else "not_opened",
            message=(
                "Follow the terminal window, then check the engine again."
                if result.opened
                else "No terminal could be opened; run the command yourself."
            ),
            terminal=result.terminal,
            started_at=started,
            finished_at=started,
        )
    run = state.installs.start(engine_id, recipe, argv, env=env, stdin=stdin)
    return _install_out(run)


@router.get("/engines/{engine_id}/install")
async def get_install(engine_id: str, state: StateDep) -> InstallOut:
    """The engine's latest background install in this server run (404 ``install_not_found``)."""
    state.registry.get(engine_id)
    run = state.installs.latest(engine_id)
    if run is None:
        raise ApiError(404, "install_not_found", f"no install of {engine_id} in this session")
    return _install_out(run)


@router.get(
    "/engines/{engine_id}/install/events",
    response_class=StreamingResponse,
    responses=events_doc(
        "Server-sent events of the engine's latest install: `line` events (InstallLineEvent) "
        "with the installer's output, then one `finished` (InstallFinishedEvent). `id` is "
        "`<install id>-<seq>`; `Last-Event-ID` resumes. `: heartbeat` comments every 15 s.",
        "InstallLineEvent",
        "InstallFinishedEvent",
    ),
)
async def install_events(
    engine_id: str,
    state: StateDep,
    last_event_id: LastEventIdHeader = None,
    last_event_id_query: LastEventIdQuery = None,
) -> StreamingResponse:
    """The output of the engine's latest install (``text/event-stream``)."""
    state.registry.get(engine_id)
    run = state.installs.latest(engine_id)
    if run is None:
        raise ApiError(404, "install_not_found", f"no install of {engine_id} in this session")
    return stream_task(state, run.log, run.id, last_event_id or last_event_id_query)


@router.delete("/engines/{engine_id}/install", dependencies=[AppOriginDep])
async def cancel_install(engine_id: str, state: StateDep) -> InstallOut:
    """Stop the engine's running install (409 ``install_not_running``)."""
    state.registry.get(engine_id)
    run = await state.installs.cancel(engine_id)
    if run is None:
        raise ApiError(409, "install_not_running", f"no install of {engine_id} is running")
    return _install_out(run)


# ---------------------------------------------------------------- sign in (E15-4)


@router.post("/engines/{engine_id}/login", dependencies=[AppOriginDep])
async def login_engine(engine_id: str, state: StateDep) -> LoginOut:
    """Open a terminal window running the vendor's sign-in (``claude``, then ``/login``;
    ``codex login``; ``gemini``) with the located tool.

    The app never reads the window's output nor types into it: poll
    ``GET /api/engines/{id}/health`` to learn the result. ``opened: false`` means no terminal
    could be opened: show ``command`` to copy. 400 ``login_not_supported`` for engines without
    a sign-in command; 409 ``engine_not_installed`` when the tool is not found.
    """
    info = state.registry.get(engine_id)
    entry = SIGN_IN.get(engine_id)
    if entry is None or info.cli_name is None:
        raise ApiError(400, "login_not_supported", f"{engine_id} has no sign-in command to open")
    fake = state.fake_setup
    if fake is not None and fake.simulates(engine_id):
        path = fake.tool_path(engine_id)
        if path is None:
            raise ApiError(409, "engine_not_installed", f"`{info.cli_name}` is not installed")
        fake.signed_in(engine_id)
        state.health.invalidate(engine_id)
        return LoginOut(
            engine=engine_id,
            opened=True,
            command=command_text([path, *entry.args], windows=sys.platform == "win32"),
            terminal="fake",
            instructions=entry.instructions,
        )
    tool = find_cli(info.cli_name, state.settings.cli_path(engine_id))
    if tool is None:
        raise ApiError(
            409,
            "engine_not_installed",
            f"`{info.cli_name}` was not found; install it first (or set its location)",
        )
    argv = sign_in_argv(engine_id, tool.path) or [tool.path]
    result = open_terminal(argv, env=child_env(tool.path))
    state.health.invalidate(engine_id)
    return LoginOut(
        engine=engine_id,
        opened=result.opened,
        command=result.command,
        terminal=result.terminal,
        instructions=entry.instructions,
    )


# ---------------------------------------------------------------- start Ollama


@router.post("/engines/{engine_id}/start", dependencies=[AppOriginDep])
async def start_engine(engine_id: str, state: StateDep) -> StartOut:
    """Start Ollama when it is installed but not running: its own app where there is one,
    else ``ollama serve``, detached (it keeps running when this app stops).

    Only when the user asks. Poll ``GET /api/engines/ollama/health?fresh=true`` for the
    result. ``started: false`` with a ``command`` when the user has to start it (Ollama's Linux
    service needs ``sudo``) or it could not start. 400 ``start_not_supported`` for other
    engines; 409 ``engine_not_installed`` when ``ollama`` is not found, ``not_local`` when
    ``OLLAMA_HOST`` points to another computer. Needs the app's ``Origin`` (403).
    """
    state.registry.get(engine_id)  # 404 engine_not_found
    if engine_id != OLLAMA:
        raise ApiError(400, "start_not_supported", f"{engine_id} has nothing to start")
    fake = state.fake_setup
    if fake is not None and fake.simulates(engine_id):
        return StartOut(
            engine=engine_id,
            started=False,
            command="ollama serve",
            message="Fake mode: nothing is started.",
        )
    engine = ollama_engine(state)
    if not engine.is_local:
        raise ApiError(
            409,
            "not_local",
            f"Ollama is set to {engine.base_url} (OLLAMA_HOST), not this computer; start it there",
        )
    path = engine.command_path()
    if path is None:
        raise ApiError(409, "engine_not_installed", "`ollama` was not found; install it first")
    platform = setup_platform()
    plan = start_plan(path, platform)
    command = display(plan, platform)
    if not plan.argv:
        return StartOut(
            engine=engine_id,
            started=False,
            command=command,
            message="Ollama runs as a system service here. Start it in a terminal with this "
            "command (it asks for your password).",
        )
    try:
        start_detached(plan.argv, platform)
    except OSError as exc:
        return StartOut(
            engine=engine_id,
            started=False,
            command=command,
            message=f"Could not start Ollama: {exc.strerror or exc}. Start it yourself, "
            "e.g. with this command.",
        )
    logger.info("started Ollama on request: %s", command)
    state.health.invalidate(engine_id)
    return StartOut(engine=engine_id, started=True, command=command, message="Ollama is starting.")


# ---------------------------------------------------------------- Ollama models (E15-5)


def ollama_engine(state: AppState) -> OllamaEngine:
    """The Ollama engine of the app's registry (tests register one with a mocked transport)."""
    engine = state.registry.create(OLLAMA)
    if not isinstance(engine, OllamaEngine):  # pragma: no cover - a misconfigured registry
        raise ApiError(500, "internal_error", "the ollama engine is not an OllamaEngine")
    return engine


def _pulls(state: AppState) -> PullManager:
    if state.pulls is None:  # pragma: no cover - create_app always sets it
        raise ApiError(500, "internal_error", "model downloads are not set up")
    return state.pulls


def pull_out(pull: ModelPull) -> ModelPullOut:
    return ModelPullOut(
        id=pull.id,
        name=pull.name,
        status=pull.status,
        message=pull.message,
        started_at=pull.started_at,
        finished_at=pull.finished_at,
    )


@router.get("/engines/ollama/models/recommended")
async def recommended_model(state: StateDep) -> RecommendedModelOut:
    """The small model the app offers to download first, and whether Ollama has it."""
    installed: bool | None
    fake = state.fake_setup
    if fake is not None:
        installed = fake.stages.get(OLLAMA) == "ready"
    else:
        try:
            names = await ollama_engine(state).installed_models()
        except EngineUnavailable:
            installed = None
        else:
            installed = any(n in (RECOMMENDED_MODEL, f"{RECOMMENDED_MODEL}:latest") for n in names)
    return RecommendedModelOut(
        name=RECOMMENDED_MODEL,
        size=RECOMMENDED_MODEL_SIZE,
        description=RECOMMENDED_MODEL_DESCRIPTION,
        installed=installed,
    )


@router.post("/engines/ollama/models/pull", status_code=202, dependencies=[AppOriginDep])
async def pull_model(body: ModelPullIn, state: StateDep) -> ModelPullOut:
    """Download a model into Ollama (follow ``/pull/events``). 409 ``pull_running`` while
    another download runs. Needs the app's ``Origin`` (403)."""
    pulls = _pulls(state)
    busy = pulls.current
    if busy is not None:
        raise ApiError(409, "pull_running", f"{busy.name} is already downloading")
    return pull_out(pulls.start(body.name))


@router.get("/engines/ollama/models/pull")
async def get_model_pull(state: StateDep) -> ModelPullOut:
    """The latest model download in this server run (404 ``pull_not_found``)."""
    pull = _pulls(state).latest
    if pull is None:
        raise ApiError(404, "pull_not_found", "no model download in this session")
    return pull_out(pull)


@router.get(
    "/engines/ollama/models/pull/events",
    response_class=StreamingResponse,
    responses=events_doc(
        "Server-sent events of the latest model download: `progress` events "
        "(PullProgressEvent), then one `finished` (PullFinishedEvent). `id` is "
        "`<download id>-<seq>`; `Last-Event-ID` resumes. `: heartbeat` comments every 15 s.",
        "PullProgressEvent",
        "PullFinishedEvent",
    ),
)
async def model_pull_events(
    state: StateDep,
    last_event_id: LastEventIdHeader = None,
    last_event_id_query: LastEventIdQuery = None,
) -> StreamingResponse:
    """The progress of the latest model download (``text/event-stream``)."""
    pull = _pulls(state).latest
    if pull is None:
        raise ApiError(404, "pull_not_found", "no model download in this session")
    return stream_task(state, pull.log, pull.id, last_event_id or last_event_id_query)


@router.delete("/engines/ollama/models/pull", dependencies=[AppOriginDep])
async def cancel_model_pull(state: StateDep) -> ModelPullOut:
    """Stop the running model download (409 ``pull_not_running``)."""
    pull = await _pulls(state).cancel()
    if pull is None:
        raise ApiError(409, "pull_not_running", "no model download is running")
    return pull_out(pull)


def default_puller(state: AppState) -> Callable[[], Puller]:
    """What downloads a model: the fake mode's simulation, else the Ollama engine."""

    def puller() -> Puller:
        fake = state.fake_setup
        if fake is not None:
            return fake.pull

        def pull(name: str) -> AsyncIterator[PullProgress]:
            return ollama_engine(state).pull_model(name)

        return pull

    return puller


SSE_MODELS = (InstallLineEvent, InstallFinishedEvent, PullProgressEvent, PullFinishedEvent)
"""Models only referenced by the SSE routes' documentation; added to the OpenAPI schema."""
