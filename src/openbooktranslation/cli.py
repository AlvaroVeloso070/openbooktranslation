"""The ``obt`` command-line interface."""

from __future__ import annotations

import platform
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer

from openbooktranslation import __version__
from openbooktranslation.settings import Settings, SettingsError, load_settings

NOT_IMPLEMENTED_MESSAGE = "not implemented yet (see docs/epics)"
NOT_IMPLEMENTED_EXIT_CODE = 2
CLAUDE_CLI = "claude"

app = typer.Typer(
    name="obt",
    help="OpenBookTranslation: translate whole books with LLMs you already have access to.",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)

# Stubs accept any arguments so that the planned usage (e.g. `obt translate book.epub --to pt-BR`)
# reaches the "not implemented" message instead of a usage error.
_STUB_CONTEXT = {"allow_extra_args": True, "ignore_unknown_options": True}


@dataclass(frozen=True)
class CliState:
    data_dir: Path | None = None

    def settings(self) -> Settings:
        try:
            return load_settings(self.data_dir)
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


@app.command()
def version() -> None:
    """Show the version."""
    typer.echo(f"obt {__version__}")


@app.command()
def doctor(ctx: typer.Context) -> None:
    """Check the local environment (Python, data directory, engines)."""
    settings = _state(ctx).settings()
    claude_path = shutil.which(CLAUDE_CLI)

    typer.echo(f"obt {__version__}")
    typer.echo(f"Python: {platform.python_version()} ({sys.executable})")
    exists = "exists" if settings.data_dir.is_dir() else "will be created on first use"
    typer.echo(f"Data dir: {settings.data_dir} ({exists})")
    if claude_path is not None:
        typer.echo(f"claude CLI: found at {claude_path}")
    else:
        typer.echo("claude CLI: not found on PATH (needed for the claude-subscription engine)")


def _not_implemented() -> None:
    typer.echo(NOT_IMPLEMENTED_MESSAGE, err=True)
    raise typer.Exit(code=NOT_IMPLEMENTED_EXIT_CODE)


@app.command(context_settings=_STUB_CONTEXT)
def translate() -> None:
    """Translate a book (planned: E04)."""
    _not_implemented()


@app.command(context_settings=_STUB_CONTEXT)
def projects() -> None:
    """List and manage projects (planned: E04)."""
    _not_implemented()


@app.command(context_settings=_STUB_CONTEXT)
def serve() -> None:
    """Start the local web UI (planned: E05)."""
    _not_implemented()
