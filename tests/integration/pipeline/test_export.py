"""The rebuild stage: export reports and output files."""

from __future__ import annotations

import logging
import stat
import zipfile
from pathlib import Path

import pytest

from openbooktranslation.pipeline.config import PipelineConfig, SegmentationConfig, save_config
from openbooktranslation.pipeline.stages.rebuild import ExportError, export, output_path
from openbooktranslation.storage.project import Project, ProjectStore
from tests.helpers.books import TEXTS


async def translate_some(project: Project) -> list[str]:
    """Translate block 1, fail block 2 and edit block 3 of document 0."""
    repo = project.repo
    ids = [b.id for b in await repo.blocks(0)]
    job = await repo.create_job({})
    await repo.mark_in_progress(ids[1:3], job.id)
    await repo.save_translations({ids[1]: "Alfa ⟦1⟧negrito⟦/1⟧ palavra."}, "fake", "m", job.id)
    await repo.mark_failed([ids[2]], "boom")
    await repo.edit_translation(ids[3], "Gama editado.")
    return ids


async def test_export_markdown_with_a_report(md_project: Project) -> None:
    await translate_some(md_project)
    report = await export(md_project)

    assert report.format == "md"
    assert report.path == md_project.paths.output_dir / "one.pt-BR.md"
    assert report.path == output_path(md_project, "pt-BR", "md")
    assert (report.total, report.translated, report.untranslated) == (7, 2, 5)
    assert (report.failed, report.edited, report.invalid) == (1, 1, [])
    text = report.path.read_text(encoding="utf-8")
    assert "Alfa *negrito* palavra." in text
    assert "Gama editado." in text
    assert "Beta paragraph." in text  # failed: keeps the source
    assert "Delta paragraph." in text  # pending: keeps the source
    # Same permissions as any new file (umask), not the 0600 of a temporary file.
    probe = report.path.parent / "probe"
    probe.write_text("x", encoding="utf-8")
    assert stat.S_IMODE(report.path.stat().st_mode) == stat.S_IMODE(probe.stat().st_mode)
    probe.unlink()
    assert not list(report.path.parent.glob(".*.tmp"))


async def test_export_to_a_custom_path(md_project: Project, tmp_path: Path) -> None:
    out = tmp_path / "exports" / "book.md"
    report = await export(md_project, "md", out)
    assert report.path == out
    assert out.read_text(encoding="utf-8").startswith("# One")
    assert report.translated == 0
    assert report.untranslated == 7


async def test_invalid_edits_keep_the_source_and_are_reported(md_project: Project) -> None:
    ids = [b.id for b in await md_project.repo.blocks(0)]
    await md_project.repo.edit_translation(ids[1], "Alfa sem marcação.")  # drops ⟦1⟧…⟦/1⟧
    report = await export(md_project)
    assert report.invalid == [ids[1]]
    assert report.translated == 0
    assert report.edited == 1
    assert "Alpha *bold* word." in report.path.read_text(encoding="utf-8")


@pytest.mark.parametrize("fmt", ["epub", "txt", "bilingual-epub"])
async def test_formats_that_do_not_match_the_source_are_refused(
    md_project: Project, fmt: str
) -> None:
    with pytest.raises(ExportError, match=f"cannot export a md book as {fmt}; valid formats: md"):
        await export(md_project, fmt)  # type: ignore[arg-type]


async def test_txt_project_exports_txt(store: ProjectStore) -> None:
    project = await store.create_project(TEXTS / "plain.txt", "de")
    report = await export(project)
    assert report.format == "txt"
    assert report.path.suffix == ".txt"
    assert report.path.read_bytes().strip()


async def test_changed_skip_selectors_are_reported(
    md_project: Project, caplog: pytest.LogCaptureFixture
) -> None:
    config = md_project.load_pipeline()
    save_config(
        md_project.paths.pipeline,
        config.model_copy(update={"segmentation": SegmentationConfig(skip_selectors=["em"])}),
    )
    with caplog.at_level(logging.WARNING):
        report = await export(md_project)
    assert "only apply when a book is imported" in caplog.text
    assert report.total == 7


async def test_epub_project_exports_a_bilingual_epub(epub_project: Project) -> None:
    repo = epub_project.repo
    blocks = await repo.blocks(1)
    job = await repo.create_job({})
    await repo.mark_in_progress([b.id for b in blocks], job.id)
    await repo.save_translations({b.id: "[pt] " + b.source for b in blocks}, "fake", "m", job.id)

    report = await export(epub_project, "bilingual-epub")

    assert report.format == "bilingual-epub"
    expected = epub_project.paths.output_dir / f"{epub_project.slug}.pt-BR.bilingual.epub"
    assert report.path == expected
    assert report.path == output_path(epub_project, "pt-BR", "bilingual-epub")
    assert report.translated == len(blocks)
    with zipfile.ZipFile(report.path) as archive:
        chapter = archive.read("OEBPS/fable1.xhtml").decode()
        css = archive.read("OEBPS/obt-bilingual.css").decode()
    assert 'class="obt-translation"' in chapter
    assert "A hungry Fox" in chapter
    assert "[pt] A hungry Fox" in chapter
    assert ".obt-translation" in css


async def test_bilingual_options_come_from_the_pipeline(epub_project: Project) -> None:
    data = epub_project.load_pipeline().model_dump()
    data["output"] = {
        "format": "bilingual-epub",
        "bilingual": {"headings": "translation", "css": "p { color: red; }"},
    }
    save_config(epub_project.paths.pipeline, PipelineConfig.model_validate(data))
    heading = (await epub_project.repo.blocks(1))[0]
    job = await epub_project.repo.create_job({})
    await epub_project.repo.mark_in_progress([heading.id], job.id)
    await epub_project.repo.save_translations({heading.id: "A Raposa"}, "fake", "m", job.id)

    report = await export(epub_project)

    with zipfile.ZipFile(report.path) as archive:
        chapter = archive.read("OEBPS/fable1.xhtml").decode()
        assert archive.read("OEBPS/obt-bilingual.css") == b"p { color: red; }"
    assert ">A Raposa</h2>" in chapter
