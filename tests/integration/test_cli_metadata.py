"""``obt metadata``: the title and authors in the target language (E16)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel
from typer.testing import CliRunner

from openbooktranslation import cli
from openbooktranslation.cli import EX_NOPERM, EX_TEMPFAIL, EXIT_USAGE, app
from openbooktranslation.engines.errors import (
    AuthRequired,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.pipeline.events import EventBus
from openbooktranslation.pipeline.jobs import JobManager
from openbooktranslation.pipeline.stages.metadata import BookMetadataResult
from openbooktranslation.storage.project import ProjectStore
from tests.helpers.books import build_epub
from tests.helpers.engines import JsonEngine

runner = CliRunner()
SLUG = "three-fables-of-aesop"
SUGGESTION = {"title": "Três Fábulas de Esopo", "authors": ["Esopo"]}


def obt(data_dir: Path, *args: str):
    return runner.invoke(app, ["--data-dir", str(data_dir), *args])


def use_titles(monkeypatch: pytest.MonkeyPatch, answer: Any) -> JsonEngine:
    """Make ``metadata --suggest`` ask an engine that answers with ``answer``."""

    def respond(system: str, user: str, schema: type[BaseModel]) -> Any:
        assert schema is BookMetadataResult
        return answer

    engine = JsonEngine(respond)

    def manager(bus: EventBus, **_options: object) -> JobManager:
        return JobManager(bus, engine_factory=lambda _config: engine)

    monkeypatch.setattr(cli, "JobManager", manager)
    return engine


@pytest.fixture
def project(data_dir: Path, tmp_path: Path) -> str:
    """The slug of an imported (not yet translated) project."""
    epub = build_epub("public-domain-short", tmp_path / "in" / "Three Fables.epub")
    created = asyncio.run(ProjectStore(data_dir).create_project(epub, "pt-BR"))
    return created.slug


def test_show_the_original_title(data_dir: Path, project: str) -> None:
    result = obt(data_dir, "metadata", project)

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "Title (pt-BR): Three Fables of Aesop [original]",
        "Authors: Aesop",
        "Exports are named: Three Fables of Aesop - Aesop.epub",
    ]


def test_edit_the_title_then_the_authors_then_reset(data_dir: Path, project: str) -> None:
    titled = obt(data_dir, "metadata", project, "--title", " Fábulas:  Três ")

    assert titled.exit_code == 0, titled.output
    assert titled.stdout.splitlines() == [
        "Title (pt-BR): Fábulas: Três [edited by you]",
        "Authors: Aesop",
        "Exports are named: Fábulas - Três - Aesop.epub",
    ]

    authors = obt(data_dir, "metadata", project, "--author", "Esopo", "--author", "Fedro")
    assert "Title (pt-BR): Fábulas: Três [edited by you]" in authors.stdout
    assert "Authors: Esopo, Fedro" in authors.stdout

    none = obt(data_dir, "metadata", project, "--no-authors")
    assert "Authors: -" in none.stdout
    assert "Exports are named: Fábulas - Três.epub" in none.stdout

    shown = obt(data_dir, "projects", "show", project)
    assert "Title in pt-BR: Fábulas: Três [edited by you]" in shown.stdout

    reset = obt(data_dir, "metadata", project, "--reset")
    assert reset.exit_code == 0
    assert "Title (pt-BR): Three Fables of Aesop [original]" in reset.stdout
    again = obt(data_dir, "metadata", project, "--reset")
    assert "Nothing to reset" in again.stdout


def test_suggest_with_the_engine(
    data_dir: Path, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = use_titles(monkeypatch, SUGGESTION)

    result = obt(data_dir, "metadata", project, "--suggest")

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "Title (pt-BR): Três Fábulas de Esopo [by the engine]",
        "Authors: Esopo",
        "Exports are named: Três Fábulas de Esopo - Esopo.epub",
    ]
    assert len(engine.json_log) == 1


def test_suggest_over_an_edit_needs_replace_edit(
    data_dir: Path, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert obt(data_dir, "metadata", project, "--title", "Minhas Fábulas").exit_code == 0
    use_titles(monkeypatch, SUGGESTION)

    refused = obt(data_dir, "metadata", project, "--suggest")

    assert refused.exit_code == 1
    assert "edited by you" in refused.stderr
    assert "replace_edit" in refused.stderr
    replaced = obt(data_dir, "metadata", project, "--suggest", "--replace-edit")
    assert replaced.exit_code == 0, replaced.output
    assert "Title (pt-BR): Três Fábulas de Esopo [by the engine]" in replaced.stdout


@pytest.mark.parametrize(
    ("answer", "code", "message"),
    [
        ({}, 1, "the engine did not suggest a title"),
        (InvalidOutput(InvalidOutputReason.SCHEMA, "no title"), 1, "no title"),
        (RateLimited("slow", retry_after=60), EX_TEMPFAIL, "usage or rate limit reached"),
        (AuthRequired(hint="run claude, then /login"), EX_NOPERM, "run claude, then /login"),
    ],
)
def test_suggest_failures(
    data_dir: Path,
    project: str,
    monkeypatch: pytest.MonkeyPatch,
    answer: Any,
    code: int,
    message: str,
) -> None:
    use_titles(monkeypatch, answer)

    result = obt(data_dir, "metadata", project, "--suggest")

    assert result.exit_code == code
    assert message in result.stderr
    assert "[original]" in obt(data_dir, "metadata", project).stdout


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--title", "T", "--suggest"], "use only one of"),
        (["--author", "A", "--reset"], "use only one of"),
        (["--suggest", "--reset"], "use only one of"),
        (["--author", "A", "--no-authors"], "use either --author or --no-authors"),
        (["--replace-edit"], "--replace-edit only goes with --suggest"),
        (["--title", "  "], "--title cannot be empty"),
    ],
)
def test_conflicting_options_are_usage_errors(
    data_dir: Path, project: str, args: list[str], message: str
) -> None:
    result = obt(data_dir, "metadata", project, *args)

    assert result.exit_code == EXIT_USAGE
    assert message in result.stderr


def test_an_unknown_project(data_dir: Path) -> None:
    result = obt(data_dir, "metadata", "nope")

    assert result.exit_code == 1
    assert "nope" in result.stderr


def test_the_translated_title_names_the_cli_export(data_dir: Path, project: str) -> None:
    assert (
        obt(data_dir, "metadata", project, "--title", "Fábulas", "--author", "Esopo").exit_code == 0
    )

    result = obt(data_dir, "export", project)

    assert result.exit_code == 0, result.output
    output = data_dir / "projects" / SLUG / "output" / "Fábulas - Esopo.epub"
    assert f"Wrote {output}" in result.stdout
    assert output.is_file()
