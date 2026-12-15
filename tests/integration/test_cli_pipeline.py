"""The pipeline commands of the CLI (translate, projects, export, analyze, qa), with fake
engines."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
import yaml
from PIL import Image
from typer.testing import CliRunner

from openbooktranslation import cli
from openbooktranslation.cli import EX_NOPERM, EX_TEMPFAIL, app
from openbooktranslation.engines.base import TranslationRequest
from openbooktranslation.engines.errors import (
    AuthRequired,
    InvalidOutput,
    InvalidOutputReason,
    RateLimited,
)
from openbooktranslation.formats.base import read_book
from openbooktranslation.pipeline.events import EventBus
from openbooktranslation.pipeline.jobs import JobManager
from openbooktranslation.storage.project import ProjectStore
from tests.helpers.books import TEXTS, build_epub
from tests.helpers.engines import HookEngine, JsonEngine

runner = CliRunner()
SLUG = "three-fables-of-aesop"
NAME = "Three Fables of Aesop - Aesop"
"""The name of its exports (the original title and author: no translated title yet)."""


@pytest.fixture
def epub(tmp_path: Path) -> Path:
    return build_epub("public-domain-short", tmp_path / "in" / "Three Fables.epub")


def obt(data_dir: Path, *args: str, input: str | None = None):
    return runner.invoke(app, ["--data-dir", str(data_dir), *args], input=input)


def use_engine(monkeypatch: pytest.MonkeyPatch, engine: HookEngine) -> None:
    """Make ``translate`` run its jobs on ``engine``."""

    def manager(bus: EventBus, **_options: object) -> JobManager:
        # `obt` passes its settings-aware engine factory; this replaces it.
        return JobManager(bus, engine_factory=lambda _config: engine)

    monkeypatch.setattr(cli, "JobManager", manager)


def project_dir(data_dir: Path, slug: str = SLUG) -> Path:
    return data_dir / "projects" / slug


# ---------------------------------------------------------------- translate


def test_translate_happy_path_produces_the_output_file(data_dir: Path, epub: Path) -> None:
    result = obt(data_dir, "translate", str(epub), "--to", "pt-BR", "--engine", "fake")

    assert result.exit_code == 0, result.output
    output = project_dir(data_dir) / "output" / f"{NAME}.epub"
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


def test_translate_writes_the_stage_engines_to_the_pipeline(data_dir: Path, epub: Path) -> None:
    result = obt(
        data_dir,
        "translate",
        str(epub),
        "--to",
        "pt-BR",
        "--engine",
        "fake",
        "--analyze-engine",
        "fake",
        "--analyze-model",
        "small",
        "--review-model",
        "judge",
    )

    assert result.exit_code == 0, result.output
    assert "analysis with fake (small)" in result.stderr
    config = yaml.safe_load((project_dir(data_dir) / "pipeline.yaml").read_text("utf-8"))
    assert config["stages"]["analyze"]["engine"] == {"id": "fake", "model": "small", "effort": None}
    # A model alone: the translation engine, with that model.
    assert config["stages"]["review"]["engine"] == {"id": "fake", "model": "judge", "effort": None}

    # Later: another model for the same engine keeps the id; another engine drops the model.
    again = obt(
        data_dir,
        "translate",
        "--resume",
        SLUG,
        "--analyze-model",
        "tiny",
        "--review-engine",
        "ollama",
    )
    assert again.exit_code == 0, again.output
    config = yaml.safe_load((project_dir(data_dir) / "pipeline.yaml").read_text("utf-8"))
    assert config["stages"]["analyze"]["engine"]["model"] == "tiny"
    assert config["stages"]["review"]["engine"] == {"id": "ollama", "model": None, "effort": None}


def test_translate_refuses_an_unknown_stage_engine(data_dir: Path, epub: Path) -> None:
    result = obt(
        data_dir,
        "translate",
        str(epub),
        "--to",
        "pt-BR",
        "--engine",
        "fake",
        "--review-engine",
        "gpt",
    )

    assert result.exit_code == 2
    assert "Unknown engine 'gpt'" in result.output


def test_translate_uses_the_default_engine_from_settings(data_dir: Path, epub: Path) -> None:
    (data_dir / "settings.yaml").write_text("default_engine: fake\n", encoding="utf-8")
    result = obt(data_dir, "translate", str(epub), "--to", "de")
    assert result.exit_code == 0, result.output
    assert "with fake" in result.stderr


def test_translate_applies_the_settings_defaults_to_new_projects_only(
    data_dir: Path, epub: Path, tmp_path: Path
) -> None:
    other = build_epub("minimal-epub3", tmp_path / "in" / "Other.epub")
    assert obt(data_dir, "translate", str(other), "--to", "fr", "--engine", "fake").exit_code == 0
    existing = next(p for p in (data_dir / "projects").iterdir()) / "pipeline.yaml"
    before = existing.read_text("utf-8")
    (data_dir / "settings.yaml").write_text(
        "default_engine: fake\n"
        "default_model: fake-model\n"
        "default_target_language: de\n"
        "default_preset: quality\n"
        "pipeline_defaults:\n"
        "  stages: {translate: {chunk_tokens: 777}, review: {enabled: false}}\n",
        encoding="utf-8",
    )

    result = obt(data_dir, "translate", str(epub))

    assert result.exit_code == 0, result.output
    assert "into de with fake (fake-model)" in result.stderr
    config = yaml.safe_load((project_dir(data_dir) / "pipeline.yaml").read_text("utf-8"))
    assert config["target_language"] == "de"
    assert config["stages"]["translate"]["chunk_tokens"] == 777
    assert config["stages"]["review"]["enabled"] is False  # pipeline_defaults over the preset
    assert config["stages"]["analyze"]["enabled"] is True  # the quality preset
    assert existing.read_text("utf-8") == before
    resumed = obt(data_dir, "translate", "--resume", SLUG)
    assert resumed.exit_code == 0, resumed.output


def test_translate_without_to_or_a_default_target_language_is_a_usage_error(
    data_dir: Path, epub: Path
) -> None:
    result = obt(data_dir, "translate", str(epub), "--engine", "fake")

    assert result.exit_code == 2
    assert "default_target_language" in result.stderr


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
    assert not (project_dir(data_dir) / "output" / f"{NAME}.epub").exists()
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
        (
            ["BOOK", "--to", "de", "--format", "mobi"],
            "--format must be one of epub, bilingual-epub, md, txt, docx, pdf",
        ),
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
    assert (
        "--format md is not valid for a epub book (epub, bilingual-epub, pdf)"
        in wrong_format.stderr
    )

    not_a_book = tmp_path / "notes.pdf"
    not_a_book.write_bytes(b"%PDF-1.7")
    unsupported = obt(data_dir, "translate", str(not_a_book), "--to", "de")
    assert unsupported.exit_code == 1
    assert "Error:" in unsupported.stderr


def test_translate_markdown_to_markdown(data_dir: Path) -> None:
    result = obt(data_dir, "translate", str(TEXTS / "book.md"), "--to", "fr", "--engine", "fake")
    assert result.exit_code == 0, result.output
    written = data_dir / "projects" / "the-garden-book" / "output" / "The Garden Book.md"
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
    assert f"{NAME}.epub" in default.stdout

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


def test_translate_and_export_as_pdf(data_dir: Path, epub: Path, tmp_path: Path) -> None:
    translated = obt(
        data_dir, "translate", str(epub), "--to", "pt-BR", "--engine", "fake", "--format", "pdf"
    )

    assert translated.exit_code == 0, translated.output
    pdf = project_dir(data_dir) / "output" / f"{NAME}.pdf"
    assert pdf.read_bytes().startswith(b"%PDF-")
    assert "PDF cover: found" in translated.stdout  # its own cover, an SVG image
    assert "Optimized for e-readers" not in translated.stdout

    cover = tmp_path / "cover.png"
    Image.new("RGB", (300, 450), (200, 30, 30)).save(cover)
    out = tmp_path / "copy.pdf"
    exported = obt(
        data_dir, "export", SLUG, "--format", "pdf", "--cover", str(cover), "--out", str(out)
    )
    assert exported.exit_code == 0, exported.output
    assert f"Wrote {out}" in exported.stdout
    assert "25/25 blocks translated" in exported.stdout
    assert "PDF cover: custom" in exported.stdout
    assert out.read_bytes().startswith(b"%PDF-")

    forgotten = obt(data_dir, "export", SLUG, "--format", "pdf", "--no-cover")
    assert forgotten.exit_code == 0, forgotten.output
    assert "PDF cover: found" in forgotten.stdout  # the book's own (SVG) again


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


# ---------------------------------------------------------------- quality stages


def analysis(_system: str, _user: str, _schema: object) -> dict[str, Any]:
    return {
        "terms": [
            {"term": "Fox", "translation": "Raposa", "kind": "name"},
            {"term": "Wolf", "translation": "Lobo", "kind": "term"},
        ],
        "style_notes": "Plain fable prose.",
        "dialogue": "dashes",
    }


def translated(data_dir: Path, epub: Path) -> None:
    result = obt(data_dir, "translate", str(epub), "--to", "pt-BR", "--engine", "fake")
    assert result.exit_code == 0, result.output


def test_analyze_command_fills_the_glossary(
    data_dir: Path, epub: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    translated(data_dir, epub)
    engine = JsonEngine(analysis)
    use_engine(monkeypatch, engine)

    result = obt(data_dir, "analyze", SLUG)

    assert result.exit_code == 0, result.output
    assert "2 new glossary entries (2 proposed)" in result.stdout
    assert "  + Fox -> Raposa (name)\n" in result.stdout
    assert "  + Wolf -> Lobo (term)\n" in result.stdout
    assert "Style notes: Plain fable prose." in result.stdout
    assert "Dialogue: dashes" in result.stdout
    assert "glossary.yaml" in result.stdout
    glossary = yaml.safe_load((project_dir(data_dir) / "glossary.yaml").read_text("utf-8"))
    assert {"term": "Fox", "translation": "Raposa", "kind": "name", "source": "analyze"} in glossary
    assert len(engine.json_log) == 1

    again = obt(data_dir, "analyze", SLUG)
    assert again.exit_code == 0
    assert "0 new glossary entries (2 proposed)" in again.stdout


def test_analyze_command_reports_the_requests_of_a_batched_analysis(
    data_dir: Path, epub: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class BatchingJsonEngine(JsonEngine):
        capabilities = JsonEngine.capabilities.model_copy(update={"analysis_batch_tokens": 1})

    translated(data_dir, epub)
    engine = BatchingJsonEngine(analysis)
    use_engine(monkeypatch, engine)

    result = obt(data_dir, "analyze", SLUG)

    assert result.exit_code == 0, result.output
    requests = len(engine.json_log)
    assert requests > 1
    assert f"block(s) in {requests} requests: 2 new glossary entries" in result.stdout


@pytest.mark.parametrize(
    ("error", "code", "message"),
    [
        (RateLimited(retry_after=120), EX_TEMPFAIL, "rate limit reached (retry in about 120 s)"),
        (RateLimited(), EX_TEMPFAIL, "usage or rate limit reached: "),
        (AuthRequired(hint="run claude"), EX_NOPERM, "needs you to sign in: run claude"),
        (InvalidOutput(InvalidOutputReason.NOT_JSON, "oops"), 1, "(not_json): oops"),
    ],
)
def test_analyze_command_engine_errors(
    data_dir: Path,
    epub: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    code: int,
    message: str,
) -> None:
    translated(data_dir, epub)
    use_engine(monkeypatch, JsonEngine(lambda *_args: error))

    result = obt(data_dir, "analyze", SLUG)

    assert result.exit_code == code
    assert message in result.output


def test_analyze_unknown_project(data_dir: Path) -> None:
    result = obt(data_dir, "analyze", "nope")
    assert result.exit_code == 1
    assert "project not found: nope" in result.stderr


def test_qa_command_lists_findings(data_dir: Path, epub: Path) -> None:
    translated(data_dir, epub)

    async def break_two() -> list[str]:
        project = await ProjectStore(data_dir).open_project(SLUG)
        blocks = [b for b in await project.repo.blocks(1) if len(b.source) > 40][:2]
        for block in blocks:
            await project.repo.edit_translation(block.id, '{"text": "x"}')
        return [b.id for b in blocks]

    broken = asyncio.run(break_two())

    result = obt(data_dir, "qa", SLUG, "--limit", "1")

    assert result.exit_code == 0, result.output
    assert "Checked 25 block(s):" in result.stdout
    # The fake "[pt-BR] <English>" translations are flagged as untranslated too.
    assert "  artifacts: 2\n" in result.stdout
    assert "  untranslated: " in result.stdout
    listed = [line for line in result.stdout.splitlines() if " [" in line]
    assert len(listed) == 1
    assert "more (see the Review screen)." in result.stdout

    everything = obt(data_dir, "qa", SLUG, "--limit", "100")
    assert "more (see the Review screen)" not in everything.stdout
    for block_id in broken:
        assert f"{block_id} [error] artifacts: The translation contains JSON" in everything.stdout


def test_export_bilingual_epub_from_the_cli(data_dir: Path, epub: Path) -> None:
    translated(data_dir, epub)

    result = obt(data_dir, "export", SLUG, "--format", "bilingual-epub")

    assert result.exit_code == 0, result.output
    assert f"{NAME}.bilingual.epub" in result.stdout
    assert (project_dir(data_dir) / "output" / f"{NAME}.bilingual.epub").is_file()


# ---------------------------------------------------------------- e-reader optimization (E11)


def test_export_reports_the_e_reader_optimization(data_dir: Path, epub: Path) -> None:
    translated(data_dir, epub)

    result = obt(data_dir, "export", SLUG)

    assert result.exit_code == 0, result.output
    assert "Optimized for e-readers: 4 pages, cover: found" in result.stdout
    assert "Warning: the cover is an SVG image" in result.stdout


def test_export_with_a_chosen_cover(data_dir: Path, epub: Path, tmp_path: Path) -> None:
    translated(data_dir, epub)
    picture = tmp_path / "my cover.png"
    Image.new("RGB", (400, 640), (10, 20, 30)).save(picture, format="PNG")

    chosen = obt(data_dir, "export", SLUG, "--cover", str(picture))
    again = obt(data_dir, "export", SLUG)
    forgotten = obt(data_dir, "export", SLUG, "--no-cover")

    assert chosen.exit_code == 0, chosen.output
    assert "cover: custom" in chosen.stdout
    assert "Warning" not in chosen.stdout
    assert "cover: custom" in again.stdout  # kept in the project
    assert "cover: found" in forgotten.stdout
    assert not (project_dir(data_dir) / "cover.png").exists()


def test_export_refuses_unusable_covers(data_dir: Path, epub: Path, tmp_path: Path) -> None:
    translated(data_dir, epub)
    text = tmp_path / "cover.jpg"
    text.write_text("not an image", encoding="utf-8")

    bad = obt(data_dir, "export", SLUG, "--cover", str(text))
    both = obt(data_dir, "export", SLUG, "--cover", str(text), "--no-cover")
    missing = obt(data_dir, "export", SLUG, "--cover", str(tmp_path / "nope.jpg"))

    assert bad.exit_code == 2
    assert "cannot be used as a cover" in bad.stderr
    assert both.exit_code == 2
    assert "either --cover or --no-cover" in both.stderr
    assert missing.exit_code == 2
