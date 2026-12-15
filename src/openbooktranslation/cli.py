"""The ``obt`` command-line interface."""

from __future__ import annotations

import asyncio
import getpass
import os
import platform
import shutil
import subprocess
import sys
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer
from pydantic import ValidationError
from rich.console import Console
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
)

from openbooktranslation import __version__
from openbooktranslation.embeddings import onnx as onnx_embeddings
from openbooktranslation.embeddings.errors import EmbeddingModelError
from openbooktranslation.engines import credentials
from openbooktranslation.engines.base import EngineHealth, HealthStatus
from openbooktranslation.engines.credentials import (
    CredentialNotSupported,
    InvalidApiKey,
    KeychainError,
    KeychainUnavailable,
)
from openbooktranslation.engines.errors import AuthRequired, EngineError, RateLimited
from openbooktranslation.engines.install.plan import InstallPlan, plan_install, tool_which
from openbooktranslation.engines.install.recipes import command_text, installer_env, stdin_form
from openbooktranslation.engines.install.signin import SIGN_IN, sign_in_argv
from openbooktranslation.engines.install.terminal import open_terminal
from openbooktranslation.engines.locate import child_env, find_cli
from openbooktranslation.engines.registry import EngineInfo, create_engine, list_engines
from openbooktranslation.formats.base import detect_format
from openbooktranslation.formats.errors import BookError
from openbooktranslation.formats.pdf import pdf_reader, require_pdf_support
from openbooktranslation.logging import configure_logging
from openbooktranslation.pipeline.config import (
    ConfigError,
    OutputFormat,
    PipelineConfig,
    UnknownPresetError,
    format_validation_error,
    is_language_tag,
    valid_output_formats,
)
from openbooktranslation.pipeline.events import Event, EventBus, Subscription
from openbooktranslation.pipeline.jobs import (
    JobAlreadyRunning,
    JobManager,
    settings_engine_factory,
)
from openbooktranslation.pipeline.stages.analyze import AnalysisOutcome
from openbooktranslation.pipeline.stages.metadata import (
    ExportMetadata,
    MetadataEditedError,
    export_metadata,
    normalize_metadata,
)
from openbooktranslation.pipeline.stages.rebuild import (
    CoverError,
    ExportError,
    ExportReport,
    export,
    output_path,
    remove_cover,
    set_cover,
)
from openbooktranslation.pipeline.stages.review import QASummary
from openbooktranslation.settings import Settings, SettingsError, load_settings
from openbooktranslation.storage.errors import ProjectLockedError, ProjectNotFoundError
from openbooktranslation.storage.paths import InvalidSlugError
from openbooktranslation.storage.project import DEFAULT_PRESET, Project, ProjectStore
from openbooktranslation.storage.repository import (
    FindingRecord,
    FindingSummary,
    JobRecord,
    JobStatus,
)

EXIT_FAILURE = 1
EXIT_USAGE = 2
EX_TEMPFAIL = 75
"""``translate`` paused on a rate or usage limit: try again later (sysexits.h)."""
EX_NOPERM = 77
"""``translate`` paused because the engine needs the user to sign in (sysexits.h)."""
EXIT_INTERRUPTED = 130
HEALTH_TIMEOUT_SECONDS = 120.0
OUTPUT_FORMAT_CHOICES = ("epub", "bilingual-epub", "md", "txt", "docx", "pdf")
FORMAT_HELP = (
    "Output format: the source's (epub, md, txt, docx); EPUB books also bilingual-epub, DOCX"
    " books also epub, and every book also pdf (page size: output.pdf in pipeline.yaml)."
)

app = typer.Typer(
    name="obt",
    help="OpenBookTranslation: translate whole books with LLMs you already have access to.",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)
projects_app = typer.Typer(
    help="List, show and delete projects.", no_args_is_help=True, add_completion=False
)
app.add_typer(projects_app, name="projects")
engines_app = typer.Typer(
    help=(
        "Engine setup: install an engine's tool, open its sign-in, and keep the Anthropic API "
        "key in the OS keychain."
    ),
    no_args_is_help=True,
    add_completion=False,
)
key_app = typer.Typer(
    help="Save, remove or check an API key kept in the OS keychain.",
    no_args_is_help=True,
    add_completion=False,
)
engines_app.add_typer(key_app, name="key")
app.add_typer(engines_app, name="engines")
embeddings_app = typer.Typer(
    help=(
        "Embedding models for the meaning check, similar passages and diverse sampling "
        "(embeddings.provider: onnx)."
    ),
    no_args_is_help=True,
    add_completion=False,
)
app.add_typer(embeddings_app, name="embeddings")


@dataclass(frozen=True)
class CliState:
    data_dir: Path | None = None

    def settings(self, *, host: str | None = None, port: int | None = None) -> Settings:
        try:
            return load_settings(self.data_dir, host=host, port=port)
        except SettingsError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=1) from exc


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"obt {__version__}")
        raise typer.Exit


@app.callback()
def main(
    ctx: typer.Context,
    data_dir: Annotated[
        Path | None,
        typer.Option(
            "--data-dir",
            help="Data directory (default: $OBT_DATA_DIR, then the per-user data directory).",
            file_okay=False,
            show_default=False,
        ),
    ] = None,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            help="Show the version and exit.",
            callback=_version_callback,
            is_eager=True,
        ),
    ] = False,
) -> None:
    """OpenBookTranslation: translate whole books with LLMs you already have access to."""
    ctx.obj = CliState(data_dir=data_dir)


def _state(ctx: typer.Context) -> CliState:
    return ctx.ensure_object(CliState)


def _fail(message: str, code: int = EXIT_FAILURE) -> NoReturn:
    typer.echo(f"Error: {message}", err=True)
    raise typer.Exit(code=code)


def _run[T](coro: Coroutine[Any, Any, T]) -> T:
    """Run a coroutine, turning the expected errors into clean messages and exit codes."""
    try:
        return asyncio.run(coro)
    except (ProjectNotFoundError, ProjectLockedError) as exc:
        _fail(str(exc))
    except InvalidSlugError as exc:
        _fail(str(exc), EXIT_USAGE)
    except (ConfigError, BookError, ExportError) as exc:
        _fail(str(exc))


# ---------------------------------------------------------------- version / doctor


@app.command()
def version() -> None:
    """Show the version."""
    typer.echo(f"obt {__version__}")


async def _check_engine(engine_id: str, cli_path: str | None = None) -> EngineHealth:
    try:
        options: dict[str, Any] = {} if cli_path is None else {"cli_path": cli_path}
        engine = create_engine(engine_id, **options)
        return await asyncio.wait_for(engine.health(), HEALTH_TIMEOUT_SECONDS)
    except TimeoutError:
        return EngineHealth(status=HealthStatus.ERROR, message="health check timed out")
    except Exception as exc:
        return EngineHealth(status=HealthStatus.ERROR, message=f"{type(exc).__name__}: {exc}")


async def _check_engines(engine_ids: list[str], settings: Settings) -> list[EngineHealth]:
    return [
        await _check_engine(engine_id, settings.cli_path(engine_id)) for engine_id in engine_ids
    ]


def _tool_lines(infos: list[EngineInfo], settings: Settings) -> list[str]:
    """Where each command-line engine's tool was found (ADR 0012), and from where."""
    lines: list[str] = []
    for info in infos:
        if info.cli_name is None:
            continue
        override = settings.cli_path(info.id)
        tool = find_cli(info.cli_name, override, which=shutil.which)
        if tool is not None:
            lines.append(f"{info.cli_name} CLI: found at {tool.path} ({tool.source_label})")
        else:
            lines.append(
                f"{info.cli_name} CLI: not found on PATH or in the standard install folders "
                f"(needed for the {info.id} engine)"
            )
        if override is not None and (tool is None or tool.source != "settings"):
            lines.append(f"  the configured path {override} is not an executable file or folder")
    return lines


@app.command()
def doctor(
    ctx: typer.Context,
    engine: Annotated[
        str | None,
        typer.Option("--engine", help="Only check this engine.", show_default=False),
    ] = None,
) -> None:
    """Check the local environment: Python, data directory and the health of every engine.

    The claude-subscription and gemini-cli checks send one tiny request; codex-cli only asks
    `codex login status`; ollama lists the installed models.
    """
    settings = _state(ctx).settings()
    infos = list_engines()
    if engine is not None:
        infos = [info for info in infos if info.id == engine]
        if not infos:
            known = ", ".join(info.id for info in list_engines())
            _fail(f"unknown engine {engine!r}; known engines: {known}", EXIT_USAGE)

    typer.echo(f"obt {__version__}")
    typer.echo(f"Python: {platform.python_version()} ({sys.executable})")
    exists = "exists" if settings.data_dir.is_dir() else "will be created on first use"
    typer.echo(f"Data dir: {settings.data_dir} ({exists})")
    for line in _tool_lines(infos, settings):
        typer.echo(line)

    typer.echo("Engines:")
    healths = asyncio.run(_check_engines([i.id for i in infos], settings))
    for info, health in zip(infos, healths, strict=True):
        line = f"  {info.id} ({info.display_name}): {health.status.value}"
        if health.message:
            line += f": {health.message}"
        typer.echo(line)
        if health.status is not HealthStatus.OK:
            typer.echo(f"    hint: {health.hint or info.setup_hint}")
        if health.status is HealthStatus.NOT_INSTALLED:
            line = _install_line(_install_plan(info.id))
            if line is not None:
                typer.echo(f"    install: {line}")
        if credentials.supports_keychain(info.id):
            typer.echo(f"    credentials: {_credential_source(info.id)}")


# ---------------------------------------------------------------- engines key (E12, ADR 0010)


def _credential_source(engine_id: str) -> str:
    """Where the engine's credentials come from, in words (never the key)."""
    status = credentials.credential_status(engine_id)
    variable = credentials.ENVIRONMENT_VARIABLES[engine_id]
    if status.source == "environment":
        text = f"{variable} in the environment"
        if status.stored:
            text += " (it wins over the key saved in the keychain)"
        return text
    if status.source == "keychain":
        return f"the key saved in the keychain ({status.backend})"
    keychain = (
        f"keychain: {status.backend}" if status.keychain_available else "no keychain available"
    )
    return f"none saved; the SDK resolves its own (e.g. `ant auth login`) [{keychain}]"


def _key_engine(engine_id: str) -> None:
    known = [info.id for info in list_engines()]
    if engine_id not in known:
        _fail(f"unknown engine {engine_id!r}; known engines: {', '.join(known)}", EXIT_USAGE)
    if not credentials.supports_keychain(engine_id):
        _fail(str(CredentialNotSupported(engine_id)), EXIT_USAGE)


KeyEngine = Annotated[
    str, typer.Argument(help="The engine (only anthropic-api keeps a key in the keychain).")
]


@key_app.command("set")
def key_set(
    ctx: typer.Context,
    engine: KeyEngine = "anthropic-api",
    stdin: Annotated[
        bool,
        typer.Option("--stdin", help="Read the key from standard input instead of a prompt."),
    ] = False,
) -> None:
    """Save an API key in the OS keychain.

    The key is typed at a hidden prompt (or piped with --stdin), never given as an argument,
    so it stays out of the shell history. ANTHROPIC_API_KEY, when set, still wins.
    """
    _key_engine(engine)
    settings = _state(ctx).settings()
    configure_logging(settings.log_level, settings.data_dir)
    key = sys.stdin.readline() if stdin else getpass.getpass(f"{engine} API key (hidden): ")
    try:
        credentials.save_api_key(engine, key)
    except InvalidApiKey as exc:
        _fail(str(exc), EXIT_USAGE)
    except KeychainUnavailable as exc:
        _fail(f"{exc}. {exc.hint}")
    except KeychainError as exc:
        _fail(str(exc))
    status = credentials.credential_status(engine)
    typer.echo(f"Saved the {engine} API key in the keychain ({status.backend}).")
    if status.source == "environment":
        variable = credentials.ENVIRONMENT_VARIABLES[engine]
        typer.echo(f"Note: {variable} is set in the environment and wins over the saved key.")


@key_app.command("remove")
def key_remove(ctx: typer.Context, engine: KeyEngine = "anthropic-api") -> None:
    """Remove the API key saved in the OS keychain."""
    _key_engine(engine)
    settings = _state(ctx).settings()
    configure_logging(settings.log_level, settings.data_dir)
    try:
        removed = credentials.delete_api_key(engine)
    except KeychainError as exc:
        _fail(str(exc))
    if removed:
        typer.echo(f"Removed the {engine} API key from the keychain.")
    else:
        typer.echo(f"No {engine} API key was saved in the keychain.")


@key_app.command("status")
def key_status(engine: KeyEngine = "anthropic-api") -> None:
    """Show where the engine's credentials come from (never the key)."""
    _key_engine(engine)
    status = credentials.credential_status(engine)
    typer.echo(f"Credentials: {_credential_source(engine)}")
    if status.stored:
        typer.echo(f"Saved key: ends in {status.last4}")
    else:
        typer.echo("Saved key: none")
    if status.keychain_available:
        typer.echo(f"Keychain: {status.backend}")
    else:
        typer.echo(f"Keychain: none available. {credentials.NO_KEYCHAIN_HINT}")


# ---------------------------------------------------------------- engines install / login (E15)


def _setup_platform() -> str:
    """The OS install plans are made for (tests replace it)."""
    return sys.platform


def _install_plan(engine_id: str) -> InstallPlan:
    return plan_install(engine_id, _setup_platform(), tool_which(shutil.which))


def _install_line(plan: InstallPlan) -> str | None:
    """How ``obt doctor`` suggests installing a missing tool."""
    if plan.status == "not_needed":
        return None
    if plan.recipe is None:
        return f"{plan.message} {plan.manual_url or ''}".strip()
    first = f"{plan.recipe.command}  (`obt engines install {plan.engine_id}`"
    return f"{first}; source: {plan.recipe.source_url})"


def run_installer(argv: list[str], env: dict[str, str], stdin: str | None = None) -> int:
    """Run an installer in this terminal and return its exit code. Its prompts work here,
    unless ``stdin`` (a PowerShell one-liner, see ``stdin_form``) is written to its input."""
    data = None if stdin is None else stdin.encode("utf-8")
    return subprocess.run(argv, env=env, input=data, check=False).returncode  # noqa: S603


def _setup_engine(engine_id: str) -> EngineInfo:
    for info in list_engines():
        if info.id == engine_id:
            return info
    known = ", ".join(info.id for info in list_engines())
    _fail(f"unknown engine {engine_id!r}; known engines: {known}", EXIT_USAGE)


@embeddings_app.command("list")
def embeddings_list() -> None:
    """List the in-process embedding models, and whether each is downloaded."""
    root = onnx_embeddings.models_dir()
    extra = onnx_embeddings.embed_extra_available()
    for name, spec in sorted(onnx_embeddings.ONNX_MODELS.items()):
        state = "downloaded" if onnx_embeddings.is_downloaded(spec, root) else "not downloaded"
        default = " (default)" if name == onnx_embeddings.DEFAULT_ONNX_MODEL else ""
        size = spec.size / 1_000_000
        typer.echo(f"{name}{default}: {spec.license}, {size:.0f} MB, {state}")
    typer.echo(f"Models folder: {root}")
    if not extra:
        typer.echo("The embed extra is not installed: pip install 'openbooktranslation[embed]'.")


@embeddings_app.command("pull")
def embeddings_pull(
    model: Annotated[
        str, typer.Argument(help="A model from `obt embeddings list`.")
    ] = onnx_embeddings.DEFAULT_ONNX_MODEL,
) -> None:
    """Download an in-process embedding model (checked against its SHA-256)."""
    try:
        spec = onnx_embeddings.get_spec(model)
    except EmbeddingModelError as exc:
        _fail(str(exc), EXIT_USAGE)
    root = onnx_embeddings.models_dir()
    if onnx_embeddings.is_downloaded(spec, root):
        typer.echo(f"{model} is already downloaded ({root / spec.name}).")
        return
    typer.echo(f"Downloading {model} from huggingface.co/{spec.repo} ({spec.size / 1e6:.0f} MB)…")
    shown = [-1]

    def progress(done: int, total: int) -> None:
        percent = done * 100 // max(total, 1)
        if percent // 10 > shown[0]:
            shown[0] = percent // 10
            typer.echo(f"  {percent}%")

    try:
        asyncio.run(onnx_embeddings.download_model(spec, root, progress=progress))
    except EmbeddingModelError as exc:
        _fail(str(exc))
    typer.echo(f"Done: {root / spec.name}")


SetupEngine = Annotated[str, typer.Argument(help="The engine, e.g. claude-subscription.")]


@engines_app.command("install")
def engines_install(
    ctx: typer.Context,
    engine: SetupEngine,
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Run the installer without asking first.")
    ] = False,
) -> None:
    """Install an engine's tool with the vendor's official installer.

    Prints the exact command and its source, asks before running it (unless --yes), and runs
    it in this terminal. When a prerequisite is missing (Node.js for the Gemini CLI), that is
    installed first; run the command again afterwards.
    """
    _setup_engine(engine)
    settings = _state(ctx).settings()
    plan = _install_plan(engine)
    if plan.status == "not_needed":
        typer.echo(f"{engine}: there is nothing to install.")
        return
    recipe = plan.recipe
    if recipe is None:
        typer.echo(f"{engine}: {plan.message}")
        if plan.manual_url:
            typer.echo(f"Instructions: {plan.manual_url}")
        raise typer.Exit(code=EXIT_FAILURE)
    if plan.next_recipe is not None:
        typer.echo(plan.message)
    typer.echo(f"The {recipe.vendor} installer for `{recipe.tool}` will run:")
    typer.echo(f"  {recipe.command}")
    typer.echo(f"Source: {recipe.source_url}")
    if recipe.note:
        typer.echo(f"Note: {recipe.note}")
    if not yes and not typer.confirm("Run it now?", default=False):
        typer.echo("Nothing was run.")
        raise typer.Exit(code=EXIT_FAILURE)
    command, stdin = stdin_form(recipe.argv)
    tool = find_cli(command[0], which=shutil.which)
    if tool is None:
        _fail(f"`{command[0]}` was not found")
    env = installer_env(command, child_env(tool.path))
    code = run_installer([tool.path, *command[1:]], env, stdin)
    if code != 0:
        _fail(f"the installer failed (exit code {code})", code)
    override = settings.cli_path(engine) if recipe.engine_id == engine else None
    installed = find_cli(recipe.tool, override, which=shutil.which)
    if installed is None:
        typer.echo(
            f"The installer finished, but `{recipe.tool}` was not found yet. Open a new "
            "terminal, or set its location in Settings → Engines."
        )
    else:
        typer.echo(f"Installed: `{recipe.tool}` is at {installed.path}.")
    if plan.next_recipe is not None:
        typer.echo(f"Now run `obt engines install {engine}` again for `{plan.next_recipe.tool}`.")
    elif engine in SIGN_IN:
        typer.echo(f"Next, sign in: obt engines login {engine} --open")


@engines_app.command("login")
def engines_login(
    ctx: typer.Context,
    engine: SetupEngine,
    open_window: Annotated[
        bool, typer.Option("--open", help="Open a terminal window running the sign-in.")
    ] = False,
) -> None:
    """Show the vendor's sign-in command for an engine (with --open, open it in a new terminal).

    You sign in in the vendor's own tool; OpenBookTranslation never sees your credentials.
    Check the result with `obt doctor --engine <id>`.
    """
    info = _setup_engine(engine)
    entry = SIGN_IN.get(engine)
    if entry is None or info.cli_name is None:
        _fail(f"{engine} has no sign-in command (see `obt doctor --engine {engine}`)", EXIT_USAGE)
    settings = _state(ctx).settings()
    tool = find_cli(info.cli_name, settings.cli_path(engine), which=shutil.which)
    if tool is None:
        _fail(f"`{info.cli_name}` was not found; install it with `obt engines install {engine}`")
    argv = sign_in_argv(engine, tool.path) or [tool.path]
    command = command_text(argv, windows=_setup_platform() == "win32")
    if not open_window:
        typer.echo(f"Run: {command}")
        typer.echo(entry.instructions.replace("In the window that opens, ", "Then, "))
        return
    result = open_terminal(argv, env=child_env(tool.path))
    if not result.opened:
        _fail(f"no terminal could be opened; run this yourself: {command}")
    typer.echo(f"Opened a terminal ({result.terminal}) running: {command}")
    typer.echo(entry.instructions)


# ---------------------------------------------------------------- translate


@dataclass
class _TranslateRun:
    """State shared between the async part of ``translate`` and its error handling."""

    slug: str | None = None
    lines: list[str] = field(default_factory=list[str])


@dataclass(frozen=True)
class _StageOverride:
    """``--analyze-engine``/``--analyze-model`` (or the review pair)."""

    engine: str | None = None
    model: str | None = None


def _stage_engine_data(
    current: dict[str, Any] | None, override: _StageOverride, translation_id: str
) -> dict[str, Any]:
    """The ``stages.<stage>.engine`` section after ``override``: a model alone applies to the
    engine the stage already uses (else the translation engine); another engine drops the
    old model."""
    base = dict(current or {"id": translation_id, "model": None, "effort": None})
    if override.engine is not None and override.engine != base["id"]:
        base = {"id": override.engine, "model": None, "effort": base.get("effort")}
    if override.model is not None:
        base["model"] = override.model
    return base


def _apply_overrides(
    config: PipelineConfig,
    engine: str | None,
    model: str | None,
    analyze: _StageOverride = _StageOverride(),
    review: _StageOverride = _StageOverride(),
) -> PipelineConfig:
    if engine is None and model is None and analyze == _StageOverride() == review:
        return config
    data = config.model_dump()
    if engine is not None:
        data["engine"]["id"] = engine
    if model is not None:
        data["engine"]["model"] = model
    for stage, override in (("analyze", analyze), ("review", review)):
        if override != _StageOverride():
            section = data["stages"][stage]
            section["engine"] = _stage_engine_data(
                section["engine"], override, data["engine"]["id"]
            )
    try:
        return PipelineConfig.model_validate(data)
    except ValidationError as exc:
        _fail(f"invalid option:\n{format_validation_error(exc, PipelineConfig)}", EXIT_USAGE)


async def _open_for_translate(
    store: ProjectStore,
    settings: Settings,
    file: Path | None,
    to: str | None,
    preset: str | None,
    resume: str | None,
    engine: str | None,
    err: Console,
) -> tuple[Project, str | None]:
    """The project to translate, and the engine override to apply to it."""
    if resume is not None or file is None or to is None:
        return await store.open_project(resume or ""), engine
    matches = await store.find_by_source(file, to)
    if matches:
        project = await store.open_project(matches[0].info.slug)
        err.print(f"Reusing project [bold]{project.slug}[/] (same book, same target language).")
        if preset is not None:
            err.print("Note: --preset only applies to new projects; edit pipeline.yaml instead.")
        return project, engine
    converting = detect_format(file) == "pdf"
    if converting:
        require_pdf_support()
        if pdf_reader() == "docling":
            err.print("Converting the PDF to EPUB with docling (this can take a while)...")
        else:
            err.print("Converting the PDF to EPUB with the built-in reader...")

    def on_progress(done: int, total: int) -> None:
        err.print(f"  converted {done}/{total} pages")

    try:
        project = await store.create_project(
            file,
            to,
            preset or settings.default_preset or DEFAULT_PRESET,
            progress=on_progress if converting else None,
            defaults=settings.project_defaults(),
        )
    except UnknownPresetError as exc:
        _fail(str(exc), EXIT_USAGE)
    err.print(f"Created project [bold]{project.slug}[/] in {project.paths.root}")
    return project, engine


async def _follow(
    subscription: Subscription,
    job_task: asyncio.Future[JobRecord | None],
    on_event: Callable[[Event], None],
) -> None:
    """Feed events to ``on_event`` until the job task ends, then drain the queue."""
    while True:
        getter = asyncio.ensure_future(subscription.get())
        done, _ = await asyncio.wait({getter, job_task}, return_when=asyncio.FIRST_COMPLETED)
        if getter in done:
            on_event(getter.result())
            continue
        getter.cancel()
        while (event := subscription.get_nowait()) is not None:
            on_event(event)
        return


def _format_time(value: datetime) -> str:
    return value.astimezone().strftime("%Y-%m-%d %H:%M %Z")


async def _translate(
    run: _TranslateRun,
    settings: Settings,
    file: Path | None,
    to: str | None,
    engine: str | None,
    model: str | None,
    preset: str | None,
    output_format: OutputFormat | None,
    out: Path | None,
    resume: str | None,
    analyze: _StageOverride = _StageOverride(),
    review: _StageOverride = _StageOverride(),
) -> int:
    err = Console(stderr=True, highlight=False, soft_wrap=True)
    store = ProjectStore(settings.data_dir)
    project, engine_override = await _open_for_translate(
        store, settings, file, to, preset, resume, engine, err
    )
    run.slug = project.slug
    config = project.load_pipeline()
    updated = _apply_overrides(config, engine_override, model, analyze, review)
    if updated != config:
        await project.save_pipeline(updated)
    info = await project.repo.project_info()
    if output_format is not None and output_format not in valid_output_formats(info.source_format):
        valid = ", ".join(valid_output_formats(info.source_format))
        _fail(f"--format {output_format} is not valid for a {info.source_format} book ({valid})")

    bus = EventBus()
    manager = JobManager(bus, engine_factory=settings_engine_factory(settings.cli_path))
    with bus.subscribe(project=project.slug) as subscription:
        job = await manager.resume(project)
        err.print(
            f"Job {job.id}: translating into {updated.target_language} with "
            f"{updated.engine.id} ({updated.engine.model})"
        )
        for stage, chosen in (
            ("analysis", updated.stages.analyze.engine),
            ("review", updated.stages.review.engine),
        ):
            if chosen is not None:
                err.print(f"  {stage} with {chosen.id} ({chosen.model or 'default model'})")
        job_task = asyncio.ensure_future(manager.wait(project))
        with Progress(
            SpinnerColumn(),
            TextColumn("{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TextColumn("blocks"),
            TimeElapsedColumn(),
            console=err,
        ) as progress:
            bar = progress.add_task(project.slug, total=None)

            def on_event(event: Event) -> None:
                if "done" in event.data and "total" in event.data:
                    progress.update(bar, completed=event.data["done"], total=event.data["total"])

            await _follow(subscription, job_task, on_event)
        record = await job_task
    if record is None:  # pragma: no cover - a job was just started, so there is a row
        _fail("the job disappeared")
    return await _report_outcome(run, project, record, output_format, out)


async def _report_outcome(
    run: _TranslateRun,
    project: Project,
    record: JobRecord,
    output_format: OutputFormat | None,
    out: Path | None,
) -> int:
    resume_hint = f"obt translate --resume {project.slug}"
    if record.status is JobStatus.COMPLETED:
        report = await export(project, output_format, out)
        run.lines.extend(_export_lines(report))
        if report.failed:
            run.lines.append(f"{report.failed} block(s) failed; retry them with: {resume_hint}")
        return 0
    if record.status is JobStatus.PAUSED and record.reason == "rate_limited":
        when = (
            f"after {_format_time(record.resume_after)}"
            if record.resume_after is not None
            else "later (the engine did not say when)"
        )
        run.lines.append(f"Paused: usage or rate limit reached. Resume {when} with: {resume_hint}")
        return EX_TEMPFAIL
    if record.status is JobStatus.PAUSED and record.reason == "auth_required":
        run.lines.append(
            "Paused: the engine needs you to sign in (for claude-subscription: run `claude`, "
            f"then `/login`). Then continue with: {resume_hint}"
        )
        return EX_NOPERM
    if record.status is JobStatus.PAUSED:
        run.lines.append(f"Paused ({record.reason}). Continue with: {resume_hint}")
        return EX_TEMPFAIL
    run.lines.append(f"Job {record.id} {record.status.value}: {record.reason or 'no details'}")
    return EXIT_FAILURE


def _export_lines(report: ExportReport) -> list[str]:
    lines = [
        f"Wrote {report.path}",
        f"  {report.translated}/{report.total} blocks translated"
        f" ({report.edited} edited, {report.untranslated} untranslated, {report.failed} failed)",
    ]
    if report.invalid:
        lines.append(
            f"  {len(report.invalid)} translation(s) broke inline markup and kept the source: "
            + ", ".join(report.invalid[:10])
        )
    if report.format == "pdf":
        lines.append(f"  PDF cover: {report.cover}")
    elif report.cover is not None:
        pages = "no page numbers" if report.pages is None else f"{report.pages} pages"
        lines.append(f"  Optimized for e-readers: {pages}, cover: {report.cover}")
    lines.extend(f"  Warning: {warning}" for warning in report.warnings)
    return lines


def _output_format(value: str | None) -> OutputFormat | None:
    if value is None:
        return None
    if value not in OUTPUT_FORMAT_CHOICES:
        _fail(f"--format must be one of {', '.join(OUTPUT_FORMAT_CHOICES)}", EXIT_USAGE)
    return value


@app.command()
def translate(
    ctx: typer.Context,
    file: Annotated[
        Path | None,
        typer.Argument(
            help="The book to translate (.epub, .md, .txt, .docx; .pdf with the pdf extra).",
            exists=True,
            dir_okay=False,
            show_default=False,
        ),
    ] = None,
    to: Annotated[
        str | None,
        typer.Option(
            "--to",
            help="Target language (BCP 47, e.g. pt-BR; default: default_target_language).",
            show_default=False,
        ),
    ] = None,
    engine: Annotated[
        str | None,
        typer.Option(
            "--engine",
            help="Engine id: claude-subscription, anthropic-api or fake.",
            show_default=False,
        ),
    ] = None,
    model: Annotated[
        str | None, typer.Option("--model", help="Model id.", show_default=False)
    ] = None,
    analyze_engine: Annotated[
        str | None,
        typer.Option(
            "--analyze-engine",
            help="Engine of the analysis and title suggestion (default: the translation engine).",
            show_default=False,
        ),
    ] = None,
    analyze_model: Annotated[
        str | None,
        typer.Option("--analyze-model", help="Model of the analysis.", show_default=False),
    ] = None,
    review_engine: Annotated[
        str | None,
        typer.Option(
            "--review-engine",
            help="Engine of the LLM review (default: the translation engine).",
            show_default=False,
        ),
    ] = None,
    review_model: Annotated[
        str | None,
        typer.Option("--review-model", help="Model of the review.", show_default=False),
    ] = None,
    preset: Annotated[
        str | None,
        typer.Option(
            "--preset",
            help="fast or quality (new projects only; default: default_preset, else fast).",
            show_default=False,
        ),
    ] = None,
    format: Annotated[
        str | None,
        typer.Option("--format", help=FORMAT_HELP, show_default=False),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Output file (default: in the project folder).", dir_okay=False),
    ] = None,
    resume: Annotated[
        str | None,
        typer.Option(
            "--resume", metavar="SLUG", help="Continue the project SLUG.", show_default=False
        ),
    ] = None,
) -> None:
    """Translate a book: import it (or reuse its project), translate every block, export.

    Exits with 75 when a usage or rate limit pauses the job (continue later with --resume)
    and 77 when the engine needs you to sign in.
    """
    if (file is None) == (resume is None):
        _fail("give either FILE (with --to) or --resume SLUG", EXIT_USAGE)
    output_format = _output_format(format)
    settings = _state(ctx).settings()
    if file is not None:
        to = to or settings.default_target_language
        if to is None:
            _fail("--to LANG is required with FILE (or set default_target_language)", EXIT_USAGE)
        if not is_language_tag(to):
            _fail(f"--to: not a language tag: {to!r}", EXIT_USAGE)
    configure_logging(settings.log_level, settings.data_dir)

    run = _TranslateRun()
    try:
        code = _run(
            _translate(
                run,
                settings,
                file,
                to,
                engine,
                model,
                preset,
                output_format,
                out,
                resume,
                _StageOverride(analyze_engine, analyze_model),
                _StageOverride(review_engine, review_model),
            )
        )
    except KeyboardInterrupt:
        typer.echo("Interrupted.", err=True)
        if run.slug is not None:
            typer.echo(f"Continue with: obt translate --resume {run.slug}", err=True)
        raise typer.Exit(code=EXIT_INTERRUPTED) from None
    for line in run.lines:
        typer.echo(line)
    if code:
        raise typer.Exit(code=code)


# ---------------------------------------------------------------- export


@app.command("export")
def export_command(
    ctx: typer.Context,
    slug: Annotated[str, typer.Argument(help="The project to export.")],
    format: Annotated[
        str | None,
        typer.Option("--format", help=FORMAT_HELP, show_default=False),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Output file (default: in the project folder).", dir_okay=False),
    ] = None,
    cover: Annotated[
        Path | None,
        typer.Option(
            "--cover",
            help="Cover image (JPEG, PNG, WebP) for EPUB and PDF exports. It is kept in the"
            " project and used by later exports too.",
            exists=True,
            dir_okay=False,
            readable=True,
        ),
    ] = None,
    no_cover: Annotated[
        bool,
        typer.Option("--no-cover", help="Forget the cover chosen with --cover."),
    ] = False,
) -> None:
    """Write the translated book (untranslated blocks keep the source text).

    EPUB exports are optimized for Kindle and Kobo (cover, page numbers); see
    output.ereader in pipeline.yaml. PDF exports use output.pdf (page size, contents).
    """
    output_format = _output_format(format)
    if cover is not None and no_cover:
        _fail("use either --cover or --no-cover", EXIT_USAGE)
    settings = _state(ctx).settings()
    configure_logging(settings.log_level, settings.data_dir)

    async def run() -> ExportReport:
        project = await ProjectStore(settings.data_dir).open_project(slug)
        if cover is not None:
            try:
                await asyncio.to_thread(set_cover, project, cover.read_bytes())
            except CoverError as exc:
                _fail(f"{cover} cannot be used as a cover: {exc}", EXIT_USAGE)
        elif no_cover:
            await asyncio.to_thread(remove_cover, project)
        return await export(project, output_format, out)

    for line in _export_lines(_run(run())):
        typer.echo(line)


# ---------------------------------------------------------------- quality stages


def _run_engine_task[T](coro: Coroutine[Any, Any, T]) -> T:
    """:func:`_run`, plus clean exits for engine errors (rate limit 75, sign-in 77)."""
    try:
        return _run(coro)
    except RateLimited as exc:
        when = "" if exc.retry_after is None else f" (retry in about {exc.retry_after:.0f} s)"
        _fail(f"usage or rate limit reached{when}: {exc.message}", EX_TEMPFAIL)
    except AuthRequired as exc:
        _fail(f"the engine needs you to sign in: {exc.hint or exc.message}", EX_NOPERM)
    except (EngineError, JobAlreadyRunning) as exc:
        _fail(str(exc))


@app.command()
def analyze(
    ctx: typer.Context,
    slug: Annotated[str, typer.Argument(help="The project to analyze.")],
) -> None:
    """Find names and key terms (into glossary.yaml) and write style notes (pipeline.yaml).

    One engine request over the headings and the opening of each chapter (several shorter
    ones for Ollama, or with stages.analyze.batch_tokens). Existing glossary entries are kept;
    review the new ones (source: analyze) before translating.
    """
    settings = _state(ctx).settings()
    configure_logging(settings.log_level, settings.data_dir)

    async def run() -> tuple[Project, AnalysisOutcome]:
        project = await ProjectStore(settings.data_dir).open_project(slug)
        manager = JobManager(EventBus(), engine_factory=settings_engine_factory(settings.cli_path))
        return project, await manager.analyze(project)

    project, outcome = _run_engine_task(run())
    requests = f" in {outcome.batches} requests" if outcome.batches > 1 else ""
    typer.echo(
        f"Analyzed {outcome.sampled_blocks} block(s){requests}: {len(outcome.added)} new glossary "
        f"entr{'y' if len(outcome.added) == 1 else 'ies'} ({outcome.proposed} proposed)."
    )
    for entry in outcome.added:
        kind = f" ({entry.kind})" if entry.kind else ""
        typer.echo(f"  + {entry.term} -> {entry.translation}{kind}")
    if outcome.style_notes:
        typer.echo(f"Style notes: {outcome.style_notes}")
    if outcome.dialogue:
        typer.echo(f"Dialogue: {outcome.dialogue}")
    typer.echo(
        f"Review them in {project.paths.glossary} and {project.paths.pipeline}"
        " (stages.analyze.style_notes, stages.analyze.dialogue) before translating."
    )


@app.command()
def qa(
    ctx: typer.Context,
    slug: Annotated[str, typer.Argument(help="The project to check.")],
    limit: Annotated[int, typer.Option("--limit", min=0, help="How many findings to list.")] = 20,
) -> None:
    """Run the quality checks over the translated blocks and list the findings."""
    settings = _state(ctx).settings()
    configure_logging(settings.log_level, settings.data_dir)

    async def run() -> tuple[QASummary, FindingSummary, list[FindingRecord]]:
        project = await ProjectStore(settings.data_dir).open_project(slug)
        manager = JobManager(EventBus(), engine_factory=settings_engine_factory(settings.cli_path))
        summary = await manager.run_qa(project)
        findings, _total = await project.repo.findings(limit=limit)
        return summary, await project.repo.finding_summary(), findings

    summary, counts, findings = _run_engine_task(run())
    typer.echo(
        f"Checked {summary.checked} block(s): {summary.findings} finding(s) in "
        f"{summary.flagged} block(s)."
    )
    for check, count in sorted(counts.by_check.items()):
        typer.echo(f"  {check}: {count}")
    for finding in findings:
        typer.echo(f"{finding.block_id} [{finding.severity}] {finding.check}: {finding.message}")
    if counts.total > len(findings):
        typer.echo(f"... and {counts.total - len(findings)} more (see the Review screen).")


# ---------------------------------------------------------------- title and authors (E16)

_ORIGIN_LABELS = {"engine": "by the engine", "user": "edited by you", None: "original"}


def _metadata_lines(project: Project, metadata: ExportMetadata, language: str) -> list[str]:
    name = output_path(project, project.load_pipeline().output.format, metadata).name
    return [
        f"Title ({language}): {metadata.title} [{_ORIGIN_LABELS[metadata.origin]}]",
        f"Authors: {', '.join(metadata.authors) or '-'}",
        f"Exports are named: {name}",
    ]


@app.command("metadata")
def metadata_command(
    ctx: typer.Context,
    slug: Annotated[str, typer.Argument(help="The project.")],
    title: Annotated[
        str | None,
        typer.Option("--title", help="Set the title in the target language.", show_default=False),
    ] = None,
    author: Annotated[
        list[str] | None,
        typer.Option(
            "--author",
            help="Set the authors in the target language (repeat it for several authors).",
            show_default=False,
        ),
    ] = None,
    no_authors: Annotated[
        bool, typer.Option("--no-authors", help="Set an empty list of authors.")
    ] = False,
    suggest: Annotated[
        bool, typer.Option("--suggest", help="Ask the engine for the title and authors now.")
    ] = False,
    replace_edit: Annotated[
        bool,
        typer.Option("--replace-edit", help="With --suggest: replace the title you edited."),
    ] = False,
    reset: Annotated[
        bool, typer.Option("--reset", help="Go back to the original title and authors.")
    ] = False,
) -> None:
    """Show or change the book's title and authors in the target language.

    They go inside the EPUB and DOCX exports and name every export ("Title - Author.epub").
    A job suggests them with the engine when there are none yet; your edits are never
    replaced by a suggestion (unless you ask with --suggest --replace-edit).
    """
    authors = list(author or [])
    editing = title is not None or bool(authors) or no_authors
    if sum((editing, suggest, reset)) > 1:
        _fail("use only one of: --title/--author/--no-authors, --suggest, --reset", EXIT_USAGE)
    if authors and no_authors:
        _fail("use either --author or --no-authors", EXIT_USAGE)
    if replace_edit and not suggest:
        _fail("--replace-edit only goes with --suggest", EXIT_USAGE)
    if title is not None and not title.strip():
        _fail("--title cannot be empty", EXIT_USAGE)
    settings = _state(ctx).settings()
    configure_logging(settings.log_level, settings.data_dir)

    async def run() -> list[str]:
        project = await ProjectStore(settings.data_dir).open_project(slug)
        language = project.load_pipeline().target_language
        notes: list[str] = []
        if editing:
            current = await export_metadata(project, language)
            new_title, new_authors = normalize_metadata(
                current.title if title is None else title,
                current.authors if not (authors or no_authors) else authors,
            )
            await project.repo.save_book_metadata(
                language, new_title, new_authors, origin="user", mode="replace"
            )
        elif reset:
            if not await project.repo.delete_book_metadata(language):
                notes.append("Nothing to reset: the exports already use the original title.")
        elif suggest:
            manager = JobManager(
                EventBus(), engine_factory=settings_engine_factory(settings.cli_path)
            )
            try:
                outcome = await manager.suggest_metadata(project, replace_edit=replace_edit)
            except MetadataEditedError as exc:
                _fail(str(exc))
            if outcome.record is None:
                _fail("the engine did not suggest a title; nothing was changed")
        metadata = await export_metadata(project, language)
        return [*notes, *_metadata_lines(project, metadata, language)]

    for line in _run_engine_task(run()):
        typer.echo(line)


# ---------------------------------------------------------------- projects


@projects_app.command("list")
def projects_list(ctx: typer.Context) -> None:
    """List projects, most recently updated first."""
    settings = _state(ctx).settings()
    summaries = _run(ProjectStore(settings.data_dir).list_projects())
    if not summaries:
        typer.echo("No projects yet. Start one with: obt translate BOOK --to LANG")
        return
    rows = [("SLUG", "LANGUAGES", "DONE", "FAILED", "UPDATED", "TITLE")]
    for summary in summaries:
        info, counts = summary.info, summary.progress
        rows.append(
            (
                info.slug,
                f"{info.source_language or 'auto'} -> {info.target_language}",
                f"{counts.done + counts.edited}/{counts.total}",
                str(counts.failed),
                info.updated_at.astimezone().strftime("%Y-%m-%d %H:%M"),
                info.title,
            )
        )
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]) - 1)]
    for row in rows:
        cells = [cell.ljust(width) for cell, width in zip(row[:-1], widths, strict=True)]
        typer.echo("  ".join([*cells, row[-1]]))


@projects_app.command("show")
def projects_show(
    ctx: typer.Context, slug: Annotated[str, typer.Argument(help="The project to show.")]
) -> None:
    """Show a project: metadata, progress per document, jobs and usage."""
    settings = _state(ctx).settings()

    async def gather() -> list[str]:
        project = await ProjectStore(settings.data_dir).open_project(slug)
        repo = project.repo
        info = await repo.project_info()
        config = project.load_pipeline()
        metadata = await export_metadata(project, config.target_language)
        progress = await repo.progress()
        documents = {doc.idx: doc for doc in await repo.documents()}
        jobs = await repo.jobs()
        usage = await repo.usage_summary()
        overall = progress.overall
        lines = [
            f"Slug:      {info.slug}",
            f"Title:     {info.title}",
            f"Authors:   {', '.join(info.authors) or '-'}",
            f"Title in {config.target_language}: {metadata.title}"
            f" [{_ORIGIN_LABELS[metadata.origin]}]",
            f"Source:    {info.original_filename} ({info.source_format})",
            f"Languages: {config.source_language} -> {config.target_language}",
            f"Engine:    {config.engine.id} ({config.engine.model}, effort {config.engine.effort})",
            f"Folder:    {project.paths.root}",
            f"Progress:  {overall.done + overall.edited}/{overall.total} done"
            f" ({overall.edited} edited, {overall.failed} failed,"
            f" {overall.pending + overall.in_progress} pending)",
            "Documents:",
        ]
        for doc in progress.documents:
            counts = doc.counts
            title = documents[doc.idx].title or documents[doc.idx].href
            lines.append(
                f"  {doc.idx:>4}  {counts.done + counts.edited:>5}/{counts.total:<5}"
                f" {counts.failed:>3} failed  {title}"
            )
        lines.append("Jobs:" if jobs else "Jobs: none")
        for job in jobs:
            detail = f" ({job.reason})" if job.reason else ""
            started = job.started_at.astimezone().strftime("%Y-%m-%d %H:%M")
            lines.append(f"  #{job.id}  {job.status.value}{detail}  started {started}")
        cost = "" if usage.cost_usd is None else f", reported cost ${usage.cost_usd:.4f}"
        lines.append(
            f"Usage:     {usage.calls} call(s), {usage.input_tokens} input /"
            f" {usage.output_tokens} output tokens{cost}"
        )
        return lines

    for line in _run(gather()):
        typer.echo(line)


@projects_app.command("delete")
def projects_delete(
    ctx: typer.Context,
    slug: Annotated[str, typer.Argument(help="The project to delete.")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask for confirmation.")] = False,
) -> None:
    """Delete a project folder and everything in it (translations included)."""
    settings = _state(ctx).settings()
    store = ProjectStore(settings.data_dir)
    if not yes:
        typer.confirm(f"Delete project {slug} and all its translations?", abort=True)
    _run(store.delete_project(slug))
    typer.echo(f"Deleted project {slug}.")


# ---------------------------------------------------------------- serve


@app.command()
def serve(
    ctx: typer.Context,
    host: Annotated[
        str | None,
        typer.Option(
            "--host", help="Address to listen on (default: 127.0.0.1).", show_default=False
        ),
    ] = None,
    port: Annotated[
        int | None,
        typer.Option(
            "--port",
            min=0,
            max=65535,
            help="Port (default: 0 = any free port).",
            show_default=False,
        ),
    ] = None,
    no_browser: Annotated[
        bool, typer.Option("--no-browser", help="Do not open the browser.")
    ] = False,
    engine_override: Annotated[
        str | None,
        typer.Option(
            "--engine-override",
            metavar="fake",
            help="Use the fake engine for every job (tests and demos; only 'fake' is accepted).",
            show_default=False,
        ),
    ] = None,
    auto_resume: Annotated[
        bool,
        typer.Option(
            "--auto-resume", help="Resume rate-limited jobs by themselves when the limit resets."
        ),
    ] = False,
    remote: Annotated[
        bool,
        typer.Option(
            "--i-understand-remote-access",
            help="Allow listening on a non-loopback address. The API has no authentication.",
        ),
    ] = False,
) -> None:
    """Start the local web UI and open it in the browser."""
    from openbooktranslation.server.fake_script import FakeScriptError
    from openbooktranslation.server.serve import RemoteBindRefused, ServeConfig
    from openbooktranslation.server.serve import serve as run_server
    from openbooktranslation.server.state import ServerOptions

    settings = _state(ctx).settings(host=host, port=port)
    configure_logging(settings.log_level, settings.data_dir)
    config = ServeConfig(
        host=settings.host,
        port=settings.port,
        open_browser=not no_browser,
        allow_remote=remote,
        options=ServerOptions(engine_override=engine_override, auto_resume=auto_resume),
    )
    try:
        run_server(settings, config, announce=typer.echo)
    except KeyboardInterrupt:
        # uvicorn shuts down gracefully on Ctrl-C, then re-raises the signal.
        typer.echo("Stopped.")
    except (RemoteBindRefused, FakeScriptError) as exc:
        _fail(str(exc), EXIT_USAGE)
    except OSError as exc:
        _fail(f"cannot listen on {config.host}:{config.port}: {exc}")


# ---------------------------------------------------------------- launch (E14)


def _launch(
    ctx: typer.Context, no_browser: bool, after_update: bool, gui: bool, browser: bool = False
) -> None:
    from openbooktranslation.launcher import LaunchOptions
    from openbooktranslation.launcher import launch as run_launcher

    settings = _state(ctx).settings()
    configure_logging(settings.log_level, settings.data_dir)
    options = LaunchOptions(
        open_browser=not no_browser,
        after_update=after_update,
        gui=gui,
        window="browser" if browser else settings.window,
    )
    try:
        code = run_launcher(settings, options, announce=typer.echo)
    except KeyboardInterrupt:
        typer.echo("Stopped.")
        return
    except OSError as exc:
        _fail(f"cannot start the server: {exc}")
    if code:
        raise typer.Exit(code=code)


NoBrowser = Annotated[bool, typer.Option("--no-browser", help="Do not open the browser.")]
AfterUpdate = Annotated[
    bool,
    typer.Option("--after-update", hidden=True, help="Started by the update helper."),
]
InBrowser = Annotated[
    bool,
    typer.Option(
        "--browser",
        help="Open a tab of the default browser instead of the app's own window.",
    ),
]
Windowless = Annotated[
    bool,
    typer.Option("--windowless", hidden=True, help="Started by obt-app, in a hidden console."),
]


@app.command()
def launch(
    ctx: typer.Context,
    no_browser: NoBrowser = False,
    after_update: AfterUpdate = False,
    windowless: Windowless = False,
    browser: InBrowser = False,
) -> None:
    """Open the app: start it on a free local port, or reuse it if it already runs.

    What the desktop shortcuts run. The app opens in a window of its own when Chrome, Chromium,
    Edge or Brave is installed (setting `window: app`, the default), else in the browser.
    Closing that window, or Quit in the app's menu, stops it. Rate-limited jobs resume by
    themselves. With automatic updates on (Settings → About), a newer version is installed
    first, at most once a day.
    """
    _launch(ctx, no_browser, after_update, gui=windowless, browser=browser)


CREATE_NO_WINDOW = 0x08000000
"""``subprocess.CREATE_NO_WINDOW`` (only defined on Windows): a console that is never shown."""

Spawn = Callable[..., object]


def _spawn(args: list[str], **kwargs: Any) -> object:
    return subprocess.Popen(args, **kwargs)  # noqa: S603 - our own interpreter and module


def _relaunch_windowless(
    argv: list[str],
    *,
    platform: str = sys.platform,
    executable: str = sys.executable,
    spawn: Spawn = _spawn,
) -> bool:
    """On Windows, start ``obt launch`` again as a console program whose console is hidden.

    ``obt-app`` is a GUI program: it has no console, so Windows gives every console program
    it starts (the ``claude``, ``codex`` and ``gemini`` CLIs, ``cmd.exe`` running an npm shim,
    ``taskkill``, an installer) a new, visible console window, which pops up over the browser.
    A server with a hidden console of its own passes that console on to all of them instead.
    The Claude Agent SDK starts its CLI itself, so this is the one place that covers it too.

    Returns ``False`` (the caller serves in this process, as before) off Windows, or when the
    console interpreter is missing or cannot be started.
    """
    if platform != "win32":
        return False
    python = Path(executable).with_name("python.exe")
    if not python.is_file():
        return False
    command = [str(python), "-I", "-m", "openbooktranslation", "launch", "--windowless", *argv]
    try:
        spawn(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=CREATE_NO_WINDOW,
        )
    except OSError:
        return False
    return True


def launch_gui() -> None:
    """Entry point of ``obt-app``: ``obt launch`` as a GUI script (no console window on
    Windows), so the standard streams may be missing. On Windows the app itself runs in a
    child process with a hidden console (see :func:`_relaunch_windowless`)."""
    argv = sys.argv[1:]
    if _relaunch_windowless(argv):
        return
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115
    app(["launch", *argv], prog_name="obt-app")


# ---------------------------------------------------------------- shortcuts (E14)


shortcuts_app = typer.Typer(
    help="Add or remove the OpenBookTranslation icon in the app menu.",
    no_args_is_help=True,
    add_completion=False,
)
app.add_typer(shortcuts_app, name="shortcuts")


@shortcuts_app.command("install")
def shortcuts_install(
    desktop_icon: Annotated[
        bool,
        typer.Option("--desktop/--no-desktop", help="Also put an icon on the desktop."),
    ] = True,
) -> None:
    """Add the app to the app menu (and the desktop). Running it again rewrites them."""
    from openbooktranslation import desktop

    try:
        launcher = desktop.find_launcher()
        written = desktop.install_shortcuts(
            launcher,
            version=__version__,
            home=Path.home(),
            env=dict(os.environ),
            desktop=desktop_icon,
        )
    except (desktop.LauncherNotFound, desktop.ShortcutError, OSError) as exc:
        _fail(str(exc))
    typer.echo(f"Shortcuts for {' '.join(launcher.command())}:")
    for path in written:
        typer.echo(f"  {path}")


@shortcuts_app.command("remove")
def shortcuts_remove() -> None:
    """Remove the app's icons from the app menu and the desktop."""
    from openbooktranslation import desktop

    try:
        removed = desktop.remove_shortcuts(home=Path.home(), env=dict(os.environ))
    except (desktop.ShortcutError, OSError) as exc:
        _fail(str(exc))
    if not removed:
        typer.echo("No shortcuts to remove.")
    for path in removed:
        typer.echo(f"Removed {path}")


# ---------------------------------------------------------------- install / uninstall (E14)


@app.command("record-install", hidden=True)
def record_install(
    ctx: typer.Context,
    uv_path: Annotated[Path, typer.Option("--uv-path", help="Absolute path of uv.")],
    tool_dir: Annotated[
        Path | None, typer.Option("--tool-dir", help="uv's tool folder (`uv tool dir`).")
    ] = None,
) -> None:
    """Write install.json for the installer scripts (the app may then update itself)."""
    from openbooktranslation import updates

    settings = _state(ctx).settings()
    info = updates.InstallInfo(
        method="uv-tool",
        uv_path=str(uv_path.absolute()),
        installed_at=datetime.now(UTC),
        tool_dir=None if tool_dir is None else str(tool_dir.absolute()),
    )
    typer.echo(f"Wrote {updates.write_install_info(settings.data_dir, info)}")


def _stop_running_app(settings: Settings) -> list[int]:
    """Ask a running app to quit; the pids to wait for."""
    from openbooktranslation import instance

    running = instance.find_running(instance.instance_path(settings.run_dir))
    if running is None:
        return []
    typer.echo(f"Stopping the running app (pid {running.pid})…")
    if not instance.request_quit(running.url):
        typer.echo("It did not agree to stop; close it with Quit in its menu.", err=True)
    return [running.pid]


def _data_contents(data_dir: Path) -> list[str]:
    if not data_dir.is_dir():
        return []
    return [str(child) for child in sorted(data_dir.iterdir())]


@app.command()
def uninstall(
    ctx: typer.Context,
    purge: Annotated[
        bool,
        typer.Option("--purge", help="Also delete the data folder: every book and translation."),
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask for confirmation.")] = False,
) -> None:
    """Remove the app: its shortcuts, install.json and (for installer-based installs) the
    program. Your books and translations stay in the data folder unless --purge."""
    from openbooktranslation import desktop, updates
    from openbooktranslation.update_helper import wait_for_exit

    settings = _state(ctx).settings()
    data_dir = settings.data_dir
    method = updates.detect_install_method(data_dir)
    info = updates.read_install_info(data_dir)
    if purge:
        contents = _data_contents(data_dir)
        typer.echo(f"--purge deletes the data folder {data_dir}:")
        for item in contents or ["(empty)"]:
            typer.echo(f"  {item}")
        if not yes:
            typer.confirm("Delete all of it, books and translations included?", abort=True)
    elif not yes:
        typer.confirm(f"Remove OpenBookTranslation? Your books stay in {data_dir}.", abort=True)

    waiting = _stop_running_app(settings)
    if waiting and not wait_for_exit(waiting, timeout=30):
        _fail("the running app did not stop; close it with Quit, then try again")
    try:
        for path in desktop.remove_shortcuts(home=Path.home(), env=dict(os.environ)):
            typer.echo(f"Removed {path}")
    except (desktop.ShortcutError, OSError) as exc:
        typer.echo(f"Could not remove the shortcuts: {exc}", err=True)
    updates.install_info_path(data_dir).unlink(missing_ok=True)
    if purge and data_dir.is_dir():
        shutil.rmtree(data_dir)
        typer.echo(f"Deleted {data_dir}")
    elif data_dir.is_dir():
        typer.echo(f"Your books stay in {data_dir}")

    if method == "uv-tool" and info is not None and Path(info.uv_path).is_file():
        log = None if purge else data_dir / "logs" / updates.UPDATE_LOG
        updates.start_uninstall(uv_path=info.uv_path, wait_pids=[os.getpid()], log=log)
        typer.echo("Removing the program (uv tool uninstall openbooktranslation)…")
    else:
        typer.echo(f"Remove the program itself with: {_uninstall_command(method)}")


def _uninstall_command(method: str) -> str:
    if method == "uvx":
        return "nothing to do (uvx keeps no installation; `uv cache clean` frees the space)"
    if method == "editable":
        return "delete the checkout folder"
    return "uv tool uninstall openbooktranslation (or pip uninstall openbooktranslation)"
