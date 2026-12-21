"""Run layout, command building, discovery and the project reader."""

from __future__ import annotations

from pathlib import Path

import pytest

from openbooktranslation.engines.base import Usage
from openbooktranslation.evaluation.probes import Manifest
from openbooktranslation.evaluation.project_reader import read_project
from openbooktranslation.evaluation.runs import (
    DiscoveryError,
    RunPaths,
    build_translate_command,
    discover_projects,
    facts_from_snapshot,
    parse_run_name,
    run_name,
    split_command,
)
from openbooktranslation.storage.project import ProjectStore

MANIFEST = Manifest.model_validate(
    {
        "samples": {
            "ivan_ilich_ru": {"target": "pt-BR", "slug": "book"},
            "horla_fr": {"target": "pt-BR"},
        }
    }
)
MD = "# Titre\n\nUn deux trois.\n\nQuatre cinq — 12 ⟦x⟧ six.\n"


def test_run_names() -> None:
    assert run_name("horla_fr", 3) == "horla_fr.3"
    assert parse_run_name("horla_fr.3") == ("horla_fr", 3)
    assert parse_run_name("a.b.12") == ("a.b", 12)
    assert parse_run_name("horla_fr") is None
    assert parse_run_name("horla.fr") is None


def test_paths() -> None:
    paths = RunPaths(Path("/o"))
    assert paths.data_dir("a.1") == Path("/o/data/a.1")
    assert paths.log("a.1") == Path("/o/logs/a.1.log")
    assert paths.info("a.1") == Path("/o/runs/a.1.json")
    assert paths.facts("a.1") == Path("/o/facts/a.1.json")
    assert paths.probes("a.1") == Path("/o/probes/a.1.json")
    assert paths.judgement("a.1") == Path("/o/judgements/a.1.json")
    assert paths.output_book("a.1", "pt-BR") == Path("/o/output/a.1.pt-BR.epub")


def test_translate_command() -> None:
    command = build_translate_command(
        obt="uv run obt",
        data_dir=Path("/d"),
        book=Path("/s/b.epub"),
        target="pt-BR",
        engine="anthropic-api",
        model="claude-haiku-5-5",
        preset="quality",
        out=Path("/o/b.epub"),
        extra_args=["--format", "epub"],
    )
    data_dir, book, out = str(Path("/d")), str(Path("/s/b.epub")), str(Path("/o/b.epub"))
    assert command == [
        "uv", "run", "obt", "--data-dir", data_dir, "translate", book, "--to", "pt-BR",
        "--preset", "quality", "--engine", "anthropic-api", "--model", "claude-haiku-5-5",
        "--out", out, "--format", "epub",
    ]  # fmt: skip


def test_split_command_posix() -> None:
    assert split_command("uv run 'my obt'", posix=True) == ["uv", "run", "my obt"]


def test_split_command_windows_keeps_backslashes() -> None:
    line = r'D:\a\venv\Scripts\python.exe "C:\Program Files\fake obt.py" x'
    assert split_command(line, posix=False) == [
        r"D:\a\venv\Scripts\python.exe",
        r"C:\Program Files\fake obt.py",
        "x",
    ]


def test_split_command_default_follows_the_platform() -> None:
    assert split_command("uv run obt") == ["uv", "run", "obt"]


def touch_project(path: Path) -> None:
    path.mkdir(parents=True)
    (path / "project.sqlite").write_bytes(b"")


def test_discovery_by_run_folder_and_by_slug(tmp_path: Path) -> None:
    touch_project(tmp_path / "data" / "horla_fr.2" / "projects" / "le-horla")
    touch_project(tmp_path / "data" / "horla_fr.1" / "projects" / "le-horla")
    touch_project(tmp_path / "old" / "projects" / "book")  # a slug from the manifest
    touch_project(tmp_path / "old" / "projects" / "stranger")  # unknown: skipped
    refs = discover_projects(tmp_path, MANIFEST)
    assert [(r.sample, r.repeat, r.name) for r in refs] == [
        ("horla_fr", 1, "horla_fr.1"),
        ("horla_fr", 2, "horla_fr.2"),
        ("ivan_ilich_ru", 1, "ivan_ilich_ru.1"),
    ]
    assert refs[2].path == tmp_path / "old" / "projects" / "book"


def test_discovery_when_the_root_is_the_run_folder(tmp_path: Path) -> None:
    root = tmp_path / "horla_fr.4"
    touch_project(root / "projects" / "whatever")
    assert [r.name for r in discover_projects(root, MANIFEST)] == ["horla_fr.4"]


def test_two_projects_for_one_run_is_an_error(tmp_path: Path) -> None:
    touch_project(tmp_path / "data" / "horla_fr.1" / "projects" / "a")
    touch_project(tmp_path / "data" / "horla_fr.1" / "projects" / "b")
    with pytest.raises(DiscoveryError, match=r"horla_fr\.1"):
        discover_projects(tmp_path, MANIFEST)


async def test_read_project(data_dir: Path, tmp_path: Path) -> None:
    source = tmp_path / "book.md"
    source.write_text(MD, encoding="utf-8")
    project = await ProjectStore(data_dir).create_project(source, "pt-BR")
    repo = project.repo
    blocks = await repo.blocks(0)
    job = (await repo.create_job({})).id
    await repo.mark_in_progress([blocks[0].id, blocks[1].id], job)
    await repo.save_translations(
        {blocks[0].id: "Título", blocks[1].id: "Um dois três."}, "f", "m", job
    )
    await repo.mark_in_progress([blocks[2].id], job)
    await repo.mark_failed([blocks[2].id], "bad")
    await repo.revise_translations(
        {blocks[1].id: ("Um dois três.", "Um, dois, três.")}, "f", "m", job
    )
    await repo.record_usage(job, "f", "m", Usage(input_tokens=10, output_tokens=7))

    database = project.paths.root / "project.sqlite"
    before = database.read_bytes()

    snapshot = await read_project(project.paths.root)

    # Read from a migrated copy (a baseline made by older code lacks newer columns): the
    # project itself is never written to.
    assert database.read_bytes() == before
    assert snapshot.title
    assert snapshot.target_language == "pt-BR"
    assert [b.id for b in snapshot.blocks] == [blocks[0].id, blocks[1].id]
    assert snapshot.translations[blocks[0].id] == "Título"
    # "Titre" (1) + "Un deux trois." (3) + "Quatre cinq — 12 six." (4: dash and number excluded)
    assert snapshot.source_words == 8
    assert snapshot.stats.blocks == 3
    assert snapshot.stats.translated == 2
    assert snapshot.stats.failed == 1
    assert snapshot.stats.revisions == 1
    assert snapshot.stats.blocks_revised == 1
    assert (snapshot.stats.usage_calls, snapshot.stats.output_tokens) == (1, 7)
    assert snapshot.translations[blocks[1].id] == "Um, dois, três."
    assert set(snapshot.stats.stage_seconds) == {"analyze", "translate", "review"}

    facts = facts_from_snapshot("horla_fr", 2, snapshot)
    assert (facts.sample, facts.repeat, facts.source_words) == ("horla_fr", 2, 8)


async def test_read_project_without_a_database(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        await read_project(tmp_path)
