"""Importing books into projects, and listing, opening and deleting them."""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
import yaml

from openbooktranslation.formats import base as formats_base
from openbooktranslation.formats.base import FormatOptions, SegmentOptions, read_book
from openbooktranslation.formats.errors import InvalidBookError, UnsupportedBookError
from openbooktranslation.model import Book
from openbooktranslation.pipeline.config import (
    PipelineConfig,
    SegmentationConfig,
    UnknownPresetError,
)
from openbooktranslation.pipeline.glossary import GlossaryEntry
from openbooktranslation.storage.errors import ProjectNotFoundError
from openbooktranslation.storage.paths import InvalidSlugError, ProjectPaths
from openbooktranslation.storage.project import ProjectStore
from openbooktranslation.storage.repository import StatusCounts, TranslationStatus
from tests.helpers.books import TEXTS, build_epub

S = TranslationStatus


@pytest.fixture
def epub(tmp_path: Path) -> Path:
    return build_epub("public-domain-short", tmp_path / "in" / "Three Fables.epub")


@pytest.fixture
def store(data_dir: Path) -> ProjectStore:
    return ProjectStore(data_dir)


def _project_dirs(data_dir: Path) -> list[str]:
    root = data_dir / "projects"
    return sorted(p.name for p in root.iterdir()) if root.exists() else []


async def test_import_epub_creates_a_complete_project(
    store: ProjectStore, epub: Path, data_dir: Path
) -> None:
    project = await store.create_project(epub, "pt-BR")

    assert project.slug == "three-fables-of-aesop"
    paths = project.paths
    assert paths == ProjectPaths(data_dir, "three-fables-of-aesop")
    assert paths.source == paths.root / "source.epub"
    assert paths.source.read_bytes() == epub.read_bytes()
    assert paths.db.is_file()
    assert paths.output_dir.is_dir()
    assert _project_dirs(data_dir) == ["three-fables-of-aesop"]

    documents = await project.repo.documents()
    assert [d.blocks for d in documents] == [3, 4, 4, 4, 6, 4]
    assert documents[1].href == "OEBPS/fable1.xhtml"
    assert documents[1].title == "I. The Fox and the Grapes"

    progress = await project.repo.progress()
    assert progress.overall == StatusCounts(pending=25)

    info = await project.repo.project_info()
    assert (info.title, info.authors, info.source_format) == (
        "Three Fables of Aesop",
        ["Aesop"],
        "epub",
    )
    assert (info.book_language, info.source_language, info.target_language) == (
        "en",
        "en",
        "pt-BR",
    )
    assert info.original_filename == "Three Fables.epub"
    assert info.format_options == FormatOptions()

    config = project.load_pipeline()
    assert (config.target_language, config.source_language) == ("pt-BR", "auto")
    assert config.engine.effort == "low"
    assert config.output.format == "epub"
    assert info.source_sha256 == hashlib.sha256(epub.read_bytes()).hexdigest()
    assert project.load_glossary() == []
    assert yaml.safe_load(paths.glossary.read_text(encoding="utf-8")) == []


async def test_stored_book_round_trips(store: ProjectStore, epub: Path) -> None:
    project = await store.create_project(epub, "de")
    assert await project.repo.book() == read_book(epub)


async def test_format_options_are_stored_and_used(store: ProjectStore, epub: Path) -> None:
    options = FormatOptions(segmentation=SegmentOptions(skip_selectors=("p.moral",)))
    project = await store.create_project(epub, "de", format_options=options)
    info = await project.repo.project_info()
    assert info.format_options == options
    assert await project.repo.book() == read_book(epub, options)


async def test_preset_skip_selectors_apply_at_import(
    store: ProjectStore, epub: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openbooktranslation.storage import project as project_module

    real = project_module.load_preset

    def with_selectors(name: str, **kwargs: str) -> PipelineConfig:
        config = real(name, **kwargs)
        return config.model_copy(
            update={"segmentation": SegmentationConfig(skip_selectors=["p.moral"])}
        )

    monkeypatch.setattr(project_module, "load_preset", with_selectors)
    project = await store.create_project(epub, "de")
    info = await project.repo.project_info()
    assert info.format_options.segmentation.skip_selectors == ("p.moral",)
    options = FormatOptions(segmentation=SegmentOptions(skip_selectors=("p.moral",)))
    assert await project.repo.book() == read_book(epub, options)


@pytest.mark.parametrize(("name", "fmt"), [("plain.txt", "txt"), ("book.md", "md")])
async def test_output_format_follows_a_text_source(
    store: ProjectStore, name: str, fmt: str
) -> None:
    project = await store.create_project(TEXTS / name, "de")
    assert project.load_pipeline().output.format == fmt


async def test_find_by_source_matches_contents_and_target(
    store: ProjectStore, epub: Path, tmp_path: Path
) -> None:
    german = await store.create_project(epub, "de")
    await store.create_project(epub, "fr")
    copy = tmp_path / "elsewhere" / "renamed.epub"
    copy.parent.mkdir()
    copy.write_bytes(epub.read_bytes())

    matches = await store.find_by_source(copy, "de")
    assert [m.info.slug for m in matches] == [german.slug]
    assert await store.find_by_source(copy, "ja") == []
    assert await store.find_by_source(TEXTS / "plain.txt", "de") == []


async def test_find_by_source_backfills_projects_without_checksum(
    store: ProjectStore, epub: Path
) -> None:
    project = await store.create_project(epub, "de")
    with closing(sqlite3.connect(project.paths.db)) as conn:
        conn.execute("UPDATE project SET source_sha256 = NULL")
        conn.commit()
    assert (await project.repo.project_info()).source_sha256 is None

    matches = await store.find_by_source(epub, "de")
    assert [m.info.slug for m in matches] == [project.slug]
    info = await project.repo.project_info()
    assert info.source_sha256 == hashlib.sha256(epub.read_bytes()).hexdigest()


async def test_find_by_source_skips_projects_without_source_file(
    store: ProjectStore, epub: Path
) -> None:
    project = await store.create_project(epub, "de")
    with closing(sqlite3.connect(project.paths.db)) as conn:
        conn.execute("UPDATE project SET source_sha256 = NULL")
        conn.commit()
    project.paths.source.unlink()
    assert await store.find_by_source(epub, "de") == []


async def test_import_with_quality_preset_and_overrides(store: ProjectStore, epub: Path) -> None:
    project = await store.create_project(
        epub, "fr", preset="quality", title="Fables", source_language="en-GB"
    )
    assert project.slug == "fables"
    config = project.load_pipeline()
    assert config.source_language == "en-GB"
    assert config.engine.effort == "high"
    info = await project.repo.project_info()
    assert (info.title, info.source_language) == ("Fables", "en-GB")


async def test_importing_the_same_file_twice_gives_distinct_slugs(
    store: ProjectStore, epub: Path
) -> None:
    first = await store.create_project(epub, "pt-BR")
    second = await store.create_project(epub, "pt-BR")
    assert (first.slug, second.slug) == ("three-fables-of-aesop", "three-fables-of-aesop-2")
    assert (await second.repo.project_info()).slug == "three-fables-of-aesop-2"


async def test_import_text_formats(store: ProjectStore) -> None:
    md = await store.create_project(TEXTS / "book.md", "es")
    txt = await store.create_project(TEXTS / "plain.txt", "es")
    assert md.paths.source.name == "source.md"
    assert txt.paths.source.name == "source.txt"
    assert (await txt.repo.project_info()).source_format == "txt"
    # a text file without a title is named after the user's file, not the stored copy
    assert (await txt.repo.project_info()).title == "plain"
    assert txt.slug == "plain"
    assert (await md.repo.progress()).overall.total > 0


async def test_failure_during_segmentation_leaves_no_folder(
    store: ProjectStore, epub: Path, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_reader(path: Path, options: FormatOptions | None = None) -> Book:
        raise InvalidBookError("segmentation exploded")

    handler = formats_base.get_format("epub")
    monkeypatch.setitem(
        formats_base._REGISTRY,  # pyright: ignore[reportPrivateUsage]
        "epub",
        formats_base.BookFormatHandler("epub", handler.extensions, broken_reader, handler.writer),
    )

    with pytest.raises(InvalidBookError, match="segmentation exploded"):
        await store.create_project(epub, "pt-BR")

    assert _project_dirs(data_dir) == []


async def test_failure_while_writing_the_database_leaves_no_folder(
    store: ProjectStore, epub: Path, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openbooktranslation.storage import project as project_module

    def broken_populate(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(project_module, "populate_project", broken_populate)
    with pytest.raises(RuntimeError, match="disk full"):
        await store.create_project(epub, "pt-BR")
    assert _project_dirs(data_dir) == []


async def test_corrupt_book_leaves_no_folder(
    store: ProjectStore, tmp_path: Path, data_dir: Path
) -> None:
    broken = tmp_path / "broken.epub"
    broken.write_bytes(b"not a zip at all")
    with pytest.raises(InvalidBookError):
        await store.create_project(broken, "pt-BR")
    assert _project_dirs(data_dir) == []


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"target_language": "not a language"}, ValueError),
        ({"target_language": "pt-BR", "source_language": "??"}, ValueError),
        ({"target_language": "pt-BR", "preset": "turbo"}, UnknownPresetError),
    ],
)
async def test_bad_arguments_are_rejected_before_anything_is_written(
    store: ProjectStore, epub: Path, data_dir: Path, kwargs: dict[str, Any], error: type[Exception]
) -> None:
    with pytest.raises(error):
        await store.create_project(epub, **kwargs)
    assert _project_dirs(data_dir) == []


async def test_unknown_format_and_missing_file(store: ProjectStore, tmp_path: Path) -> None:
    odd = tmp_path / "book.xyz"
    odd.write_text("hello", encoding="utf-8")
    with pytest.raises(UnsupportedBookError):
        await store.create_project(odd, "pt-BR")
    with pytest.raises(FileNotFoundError):
        await store.create_project(tmp_path / "missing.epub", "pt-BR")


# ---------------------------------------------------------------- list / open / delete


async def test_list_open_and_delete(store: ProjectStore, epub: Path, data_dir: Path) -> None:
    assert await store.list_projects() == []

    first = await store.create_project(epub, "pt-BR")
    second = await store.create_project(epub, "fr", title="Another")
    job = (await first.repo.create_job({})).id
    ids = [b.id for b in await first.repo.blocks(1)]
    await first.repo.mark_in_progress(ids, job)
    await first.repo.save_translations({ids[0]: "a", ids[1]: "b"}, "fake", None, job)
    await first.repo.mark_failed([ids[2]], "boom")
    await first.repo.edit_translation(ids[3], "mine")
    await first.repo.edit_translation((await first.repo.blocks(0))[0].id, "title")

    listed = {summary.info.slug: summary for summary in await store.list_projects()}
    assert set(listed) == {first.slug, second.slug}
    assert listed[first.slug].progress == StatusCounts(pending=20, done=2, failed=1, edited=2)
    assert listed[second.slug].progress == StatusCounts(pending=25)
    assert listed[second.slug].info.target_language == "fr"

    reopened = await store.open_project(first.slug)
    assert reopened.paths == first.paths
    assert (await reopened.repo.get_translation(ids[3])).text == "mine"

    await store.delete_project(first.slug)
    assert not first.paths.root.exists()
    assert [s.info.slug for s in await store.list_projects()] == [second.slug]
    assert _project_dirs(data_dir) == [second.slug]


async def test_list_projects_skips_stray_folders(
    store: ProjectStore, epub: Path, data_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    project = await store.create_project(epub, "pt-BR")
    root = data_dir / "projects"
    (root / "no-database").mkdir()
    (root / ".hidden").mkdir()
    (root / "notes.txt").write_text("x", encoding="utf-8")
    corrupt = root / "corrupt"
    corrupt.mkdir()
    (corrupt / "project.sqlite").write_bytes(b"this is not a database" * 100)

    assert [s.info.slug for s in await store.list_projects()] == [project.slug]
    assert "corrupt" in caplog.text


async def test_open_and_delete_unknown_projects(store: ProjectStore) -> None:
    with pytest.raises(ProjectNotFoundError):
        await store.open_project("nothing-here")
    with pytest.raises(ProjectNotFoundError):
        await store.delete_project("nothing-here")
    with pytest.raises(InvalidSlugError):
        await store.open_project("../escape")
    with pytest.raises(InvalidSlugError):
        await store.delete_project("../escape")


async def test_delete_does_not_follow_traversal(
    store: ProjectStore, epub: Path, data_dir: Path
) -> None:
    victim = data_dir / "precious"
    victim.mkdir()
    with pytest.raises(InvalidSlugError):
        await store.delete_project("../precious")
    assert victim.is_dir()


# ---------------------------------------------------------------- pipeline / glossary I/O


async def test_pipeline_and_glossary_files_round_trip(store: ProjectStore, epub: Path) -> None:
    project = await store.create_project(epub, "pt-BR")

    config = project.load_pipeline()
    updated = config.model_copy(update={"target_language": "es", "source_language": "en"})
    await project.save_pipeline(updated)
    assert project.load_pipeline() == updated
    info = await project.repo.project_info()
    assert (info.source_language, info.target_language) == ("en", "es")

    entries = [
        GlossaryEntry(term="Fox", translation="Raposa", note="the animal"),
        GlossaryEntry(term="Aesop", translation="Esopo"),
    ]
    project.save_glossary(entries)
    assert project.load_glossary() == entries


async def test_saving_auto_source_language_keeps_the_detected_one(
    store: ProjectStore, epub: Path
) -> None:
    project = await store.create_project(epub, "pt-BR")
    await project.save_pipeline(PipelineConfig(target_language="it"))
    info = await project.repo.project_info()
    assert (info.source_language, info.target_language) == ("en", "it")


async def test_slug_claimed_during_import_takes_the_next_one(
    store: ProjectStore, epub: Path, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Another import grabs the slug between choosing it and publishing the folder.
    real_rename = Path.rename
    claimed: list[Path] = []

    def racing_rename(self: Path, target: Path) -> Path:
        if not claimed:
            Path(target).mkdir()
            (Path(target) / "project.sqlite").write_bytes(b"")
            claimed.append(Path(target))
        return real_rename(self, target)

    monkeypatch.setattr(Path, "rename", racing_rename)
    project = await store.create_project(epub, "pt-BR")

    assert claimed == [data_dir / "projects" / "three-fables-of-aesop"]
    assert project.slug == "three-fables-of-aesop-2"
    assert (await project.repo.project_info()).slug == "three-fables-of-aesop-2"


async def test_publish_reraises_unrelated_rename_errors(
    store: ProjectStore, epub: Path, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_rename(self: Path, target: Path) -> Path:
        raise PermissionError("read-only file system")

    monkeypatch.setattr(Path, "rename", failing_rename)
    with pytest.raises(PermissionError):
        await store.create_project(epub, "pt-BR")
    assert _project_dirs(data_dir) == []
