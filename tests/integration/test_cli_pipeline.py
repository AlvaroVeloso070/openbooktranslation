"""The pipeline commands of the CLI (translate, projects, export), with fake engines."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from openbooktranslation import cli
from openbooktranslation.cli import EX_NOPERM, EX_TEMPFAIL, app
from openbooktranslation.engines.base import TranslationRequest
from openbooktranslation.engines.errors import AuthRequired, RateLimited
from openbooktranslation.formats.base import read_book
from openbooktranslation.pipeline.events import EventBus
from openbooktranslation.pipeline.jobs import JobManager
from tests.helpers.books import TEXTS, build_epub
from tests.helpers.engines import HookEngine

runner = CliRunner()
SLUG = "three-fables-of-aesop"


@pytest.fixture
def epub(tmp_path: Path) -> Path:
    return build_epub("public-domain-short", tmp_path / "in" / "Three Fables.epub")


def obt(data_dir: Path, *args: str, input: str | None = None):
    return runner.invoke(app, ["--data-dir", str(data_dir), *args], input=input)


def use_engine(monkeypatch: pytest.MonkeyPatch, engine: HookEngine) -> None:
    """Make ``translate`` run its jobs on ``engine``."""

    def manager(bus: EventBus) -> JobManager:
        return JobManager(bus, engine_factory=lambda _config: engine)

    monkeypatch.setattr(cli, "JobManager", manager)


def project_dir(data_dir: Path, slug: str = SLUG) -> Path:
    return data_dir / "projects" / slug


# ---------------------------------------------------------------- translate


def test_translate_happy_path_produces_the_output_file(data_dir: Path, epub: Path) -> None:
    result = obt(data_dir, "translate", str(epub), "--to", "pt-BR", "--engine", "fake")

    assert result.exit_code == 0, result.output
    output = project_dir(data_dir) / "output" / f"{SLUG}.pt-BR.epub"
    assert f"Wrote {output}" in result.stdout
    assert "25/25 blocks translated" in result.stdout
    assert f"Created project {SLUG}" in result.stderr
    original = read_book(epub)
    translated = read_book(output)
    assert [b.source for b in translated.iter_blocks()] == [
        "[pt-BR] " + b.source for b in original.iter_blocks()
    ]
    config = yaml.safe_load((project_dir(data_dir) / "pipeline.yaml").read_text("utf-8"))
    assert config["engine"]["id"] == "fake"
    assert (data_dir / "logs" / "obt.log").is_file()  # translate configures logging


def test_translate_reuses_the_project_and_honours_out_and_model(
    data_dir: Path, epub: Path, tmp_path: Path
) -> None:
    assert obt(data_dir, "translate", str(epub), "--to", "pt-BR", "--engine", "fake").exit_code == 0
    out = tmp_path / "result.epub"
    again = obt(
        data_dir,
        "translate",
        str(epub),
        "--to",
        "pt-BR",
        "--preset",
        "quality",
        "--model",
        "other-model",
        "--out",
        str(out),
    )
    assert again.exit_code == 0, again.output
    assert f"Reusing project {SLUG}" in again.stderr
    assert "--preset only applies to new projects" in again.stderr
    assert out.is_file()
    assert [p.name for p in (data_dir / "projects").iterdir()] == [SLUG]
    config = yaml.safe_load((project_dir(data_dir) / "pipeline.yaml").read_text("utf-8"))
    assert config["engine"]["model"] == "other-model"
    assert config["engine"]["effort"] == "low"  # still the fast preset


def test_translate_uses_the_default_engine_from_settings(data_dir: Path, epub: Path) -> None:
    (data_dir / "settings.yaml").write_text("default_engine: fake\n", encoding="utf-8")
    result = obt(data_dir, "translate", str(epub), "--to", "de")
    assert result.exit_code == 0, result.output
    assert "with fake" in result.stderr


def test_rate_limit_exits_75_and_resume_continues(
    data_dir: Path, epub: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def limited(call: int, req: TranslationRequest) -> None:
        if call == 2:
            raise RateLimited(retry_after=3600)

    first = HookEngine(limited)
    use_engine(monkeypatch, first)
    paused = obt(data_dir, "translate", str(epub), "--to", "pt-BR", "--engine", "fake")

    assert paused.exit_code == EX_TEMPFAIL == 75
    assert "Paused: usage or rate limit reached. Resume after " in paused.stdout
    assert f"obt translate --resume {SLUG}" in paused.stdout
    assert not (project_dir(data_dir) / "output" / f"{SLUG}.pt-BR.epub").exists()
    done_before = {b.id for b in first.log[0].blocks}

    second = HookEngine()
    use_engine(monkeypatch, second)
    resumed = obt(data_dir, "translate", "--resume", SLUG)
    assert resumed.exit_code == 0, resumed.output
    assert "25/25 blocks translated" in resumed.stdout
    assert not done_before & set(second.sent_ids())
    shown = obt(data_dir, "projects", "show", SLUG)
    assert "#1  completed" in shown.stdout


def test_rate_limit_without_a_reset_time(
    data_dir: Path, epub: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def limited(call: int, req: TranslationRequest) -> None:
        raise RateLimited()

    use_engine(monkeypatch, HookEngine(limited))
    result = obt(data_dir, "translate", str(epub), "--to", "pt-BR")
    assert result.exit_code == EX_TEMPFAIL
    assert "Resume later (the engine did not say when)" in result.stdout


def test_auth_required_exits_77(
    data_dir: Path, epub: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def logged_out(call: int, req: TranslationRequest) -> None:
        raise AuthRequired(hint="run claude")

    use_engine(monkeypatch, HookEngine(logged_out))
    result = obt(data_dir, "translate", str(epub), "--to", "pt-BR")
    assert result.exit_code == EX_NOPERM == 77
    assert "needs you to sign in" in result.stdout


def test_failed_blocks_are_reported_with_a_resume_hint(
    data_dir: Path, epub: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refuse_first(call: int, req: TranslationRequest) -> None:
        if call == 1:
            from openbooktranslation.engines.errors import EngineUnavailable

            raise EngineUnavailable("down")

    use_engine(monkeypatch, HookEngine(refuse_first))
    result = obt(data_dir, "translate", str(epub), "--to", "pt-BR")
    assert result.exit_code == 0
    assert "failed; retry them with: obt translate --resume" in result.stdout


def test_job_failure_exits_1(data_dir: Path, epub: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def bug(call: int, req: TranslationRequest) -> None:
        raise RuntimeError("kaput")

    use_engine(monkeypatch, HookEngine(bug))
    result = obt(data_dir, "translate", str(epub), "--to", "pt-BR")
    assert result.exit_code == 1
    assert "failed: RuntimeError: kaput" in result.stdout


def test_interrupt_prints_the_resume_command(
    data_dir: Path, epub: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def interrupt(call: int, req: TranslationRequest) -> None:
        raise KeyboardInterrupt

    use_engine(monkeypatch, HookEngine(interrupt))
    result = obt(data_dir, "translate", str(epub), "--to", "pt-BR")
    assert result.exit_code == 130
    assert f"Continue with: obt translate --resume {SLUG}" in result.stderr


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ([], "give either FILE (with --to) or --resume SLUG"),
        (["--resume", "x", "BOOK"], "give either FILE"),
        (["BOOK"], "--to LANG is required"),
        (["BOOK", "--to", "Portuguese"], "not a language tag"),
        (["BOOK", "--to", "de", "--format", "pdf"], "--format must be one of epub, md, txt"),
        (["BOOK", "--to", "de", "--engine", "gpt"], "Unknown engine 'gpt'"),
        (["BOOK", "--to", "de", "--preset", "turbo"], "unknown preset 'turbo'"),
        (["--resume", "Bad Slug"], "invalid project slug"),
    ],
)
def test_translate_usage_errors(data_dir: Path, epub: Path, args: list[str], message: str) -> None:
    args = [str(epub) if arg == "BOOK" else arg for arg in args]
    result = obt(data_dir, "translate", *args)
    assert result.exit_code == 2, result.output
    assert message in result.stderr


def test_translate_errors_exit_1(data_dir: Path, epub: Path, tmp_path: Path) -> None:
    missing = obt(data_dir, "translate", "--resume", "nothing-here")
    assert missing.exit_code == 1
    assert "project not found: nothing-here" in missing.stderr

    wrong_format = obt(data_dir, "translate", str(epub), "--to", "de", "--format", "md")
    assert wrong_format.exit_code == 1
    assert "--format md is not valid for a epub book (epub)" in wrong_format.stderr

    not_a_book = tmp_path / "notes.pdf"
    not_a_book.write_bytes(b"%PDF-1.7")
    unsupported = obt(data_dir, "translate", str(not_a_book), "--to", "de")
    assert unsupported.exit_code == 1
    assert "Error:" in unsupported.stderr


def test_translate_markdown_to_markdown(data_dir: Path) -> None:
    result = obt(data_dir, "translate", str(TEXTS / "book.md"), "--to", "fr", "--engine", "fake")
    assert result.exit_code == 0, result.output
    written = next((data_dir / "projects").glob("*/output/*.fr.md"))
    assert "\\[fr\\] " in written.read_text(encoding="utf-8")  # Markdown-escaped brackets


# ---------------------------------------------------------------- projects and export


def test_projects_list_show_delete(data_dir: Path, epub: Path) -> None:
    empty = obt(data_dir, "projects", "list")
    assert empty.exit_code == 0
    assert "No projects yet" in empty.stdout

    assert obt(data_dir, "translate", str(epub), "--to", "pt-BR", "--engine", "fake").exit_code == 0
    listed = obt(data_dir, "projects", "list")
    assert listed.exit_code == 0
    header, row = listed.stdout.splitlines()
    assert header.split() == ["SLUG", "LANGUAGES", "DONE", "FAILED", "UPDATED", "TITLE"]
    assert row.startswith(SLUG)
    assert "en -> pt-BR" in row
    assert "25/25" in row
    assert row.endswith("Three Fables of Aesop")

    shown = obt(data_dir, "projects", "show", SLUG)
    assert shown.exit_code == 0
    for fragment in (
        f"Slug:      {SLUG}",
        "Title:     Three Fables of Aesop",
        "Authors:   Aesop",
        "Source:    Three Fables.epub (epub)",
        "Languages: auto -> pt-BR",
        "Engine:    fake (claude-opus-5-5, effort low)",
        "Progress:  25/25 done (0 edited, 0 failed, 0 pending)",
        "I. The Fox and the Grapes",
        "#1  completed",
        "Usage:     ",
    ):
        assert fragment in shown.stdout

    refused = obt(data_dir, "projects", "delete", SLUG, input="n\n")
    assert refused.exit_code == 1
    assert project_dir(data_dir).is_dir()
    deleted = obt(data_dir, "projects", "delete", SLUG, input="y\n")
    assert deleted.exit_code == 0
    assert f"Deleted project {SLUG}." in deleted.stdout
    assert not project_dir(data_dir).exists()
    again = obt(data_dir, "projects", "delete", SLUG, "--yes")
    assert again.exit_code == 1
    assert "project not found" in again.stderr


def test_projects_show_unknown(data_dir: Path) -> None:
    result = obt(data_dir, "projects", "show", "nope")
    assert result.exit_code == 1
    assert "project not found: nope" in result.stderr


def test_export_command(data_dir: Path, epub: Path, tmp_path: Path) -> None:
    assert obt(data_dir, "translate", str(epub), "--to", "pt-BR", "--engine", "fake").exit_code == 0
    out = tmp_path / "copy.epub"
    result = obt(data_dir, "export", SLUG, "--format", "epub", "--out", str(out))
    assert result.exit_code == 0, result.output
    assert f"Wrote {out}" in result.stdout
    assert "25/25 blocks translated (0 edited, 0 untranslated, 0 failed)" in result.stdout
    assert out.is_file()

    default = obt(data_dir, "export", SLUG)
    assert default.exit_code == 0
    assert f"{SLUG}.pt-BR.epub" in default.stdout

    wrong = obt(data_dir, "export", SLUG, "--format", "txt")
    assert wrong.exit_code == 1
    assert "cannot export a epub book as txt" in wrong.stderr
    unknown = obt(data_dir, "export", "nope")
    assert unknown.exit_code == 1


def test_export_reports_invalid_edits(data_dir: Path) -> None:
    import asyncio

    from openbooktranslation.storage.project import ProjectStore

    async def setup() -> str:
        project = await ProjectStore(data_dir).create_project(TEXTS / "book.md", "de")
        blocks = [b for b in (await project.repo.book()).iter_blocks() if b.spans]
        await project.repo.edit_translation(blocks[0].id, "no placeholders")
        return project.slug

    slug = asyncio.run(setup())
    result = obt(data_dir, "export", slug)
    assert result.exit_code == 0
    assert "1 translation(s) broke inline markup and kept the source" in result.stdout


def test_translate_refuses_a_project_another_process_works_on(data_dir: Path, epub: Path) -> None:
    """``obt serve`` (or another ``obt translate``) holds the project's lock while its job
    runs: the CLI must not treat that job as a crash leftover."""
    from openbooktranslation.storage.lock import ProjectLock
    from openbooktranslation.storage.paths import ProjectPaths

    assert obt(data_dir, "translate", str(epub), "--to", "pt-BR", "--engine", "fake").exit_code == 0
    lock = ProjectPaths(data_dir, SLUG).lock

    with ProjectLock(lock):
        resumed = obt(data_dir, "translate", "--resume", SLUG)
        deleted = obt(data_dir, "projects", "delete", SLUG, "--yes")

    assert resumed.exit_code == 1
    assert f"project {SLUG} is in use by another process" in resumed.stderr
    assert deleted.exit_code == 1
    assert project_dir(data_dir).is_dir()
