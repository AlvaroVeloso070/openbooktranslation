"""End to end through the CLI with the fake engine: DOCX and PDF books.

PDF → project (converted to EPUB at import) → translate → EPUB export runs on a fake docling
and on the built-in reader (real pypdfium2) in the default run; the same flow with real docling
is the opt-in ``pdf`` test at the end.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from openbooktranslation.cli import app
from openbooktranslation.formats.base import read_book
from openbooktranslation.formats.docx import read_docx
from openbooktranslation.formats.epub.reader import read_epub
from openbooktranslation.model import Book
from tests.helpers import fake_docling
from tests.helpers.docx import build_sample_docx
from tests.helpers.epubcheck import assert_valid_epub
from tests.helpers.pdf import RUNNING_HEADER, build_sample_pdf

runner = CliRunner()


def obt(data_dir: Path, *args: str):
    return runner.invoke(app, ["--data-dir", str(data_dir), *args])


def chapters(book: Book) -> list[str | None]:
    return [d.title for d in book.documents if d.href.startswith("EPUB/text/")]


def all_sources(book: Book) -> list[str]:
    return [b.source for b in book.iter_blocks()]


# ---------------------------------------------------------------- DOCX


def test_docx_translates_to_docx_and_exports_as_epub(data_dir: Path, tmp_path: Path) -> None:
    source = build_sample_docx(tmp_path / "in" / "Garden.docx")

    result = obt(data_dir, "translate", str(source), "--to", "pt-BR", "--engine", "fake")

    assert result.exit_code == 0, result.output
    project = data_dir / "projects" / "the-garden-notebook"
    assert (project / "source.docx").read_bytes() == source.read_bytes()
    output = project / "output" / "The Garden Notebook - A. Gardener.docx"
    translated = read_docx(output)
    assert translated.language == "pt-BR"
    assert all(text.startswith("[pt-BR] ") for text in all_sources(translated) if text.strip())

    as_epub = tmp_path / "garden.epub"
    exported = obt(
        data_dir, "export", "the-garden-notebook", "--format", "epub", "--out", str(as_epub)
    )
    assert exported.exit_code == 0, exported.output
    book = read_epub(as_epub)
    assert book.language == "pt-BR"
    assert chapters(book) == ["[pt-BR] The Garden Notebook", "[pt-BR] Spring", "[pt-BR] Summer"]
    with zipfile.ZipFile(as_epub) as archive:
        assert any(name.startswith("EPUB/images/") for name in archive.namelist())

    wrong = obt(data_dir, "export", "the-garden-notebook", "--format", "md")
    assert wrong.exit_code == 1
    assert "cannot export a docx book as md" in wrong.stderr


# ---------------------------------------------------------------- PDF (fake docling)


def test_forcing_docling_without_the_extra_asks_to_install_it(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_docling.force_docling_without_the_extra(monkeypatch)
    source = fake_docling.write_fake_pdf(tmp_path / "book.pdf")

    result = obt(data_dir, "translate", str(source), "--to", "de", "--engine", "fake")

    assert result.exit_code == 1
    assert "install openbooktranslation[pdf]" in result.stderr
    assert not (data_dir / "projects").exists() or not any((data_dir / "projects").iterdir())


def test_pdf_is_converted_translated_and_exported_as_epub(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_docling.install(monkeypatch)
    source = fake_docling.write_fake_pdf(tmp_path / "in" / "Keeper.pdf")

    result = obt(data_dir, "translate", str(source), "--to", "pt-BR", "--engine", "fake")

    assert result.exit_code == 0, result.output
    assert "Converting the PDF to EPUB with docling" in result.stderr
    assert "converted 2/4 pages" in result.stderr
    assert "converted 4/4 pages" in result.stderr
    project = data_dir / "projects" / "the-lighthouse-keeper"
    assert (project / "source.epub").is_file()
    assert not (project / "source.pdf").exists()
    output = project / "output" / "The Lighthouse Keeper - Ann Keeper, Bo Lamp.epub"
    book = read_epub(output)
    assert book.language == "pt-BR"
    assert chapters(book) == ["[pt-BR] Chapter One", "[pt-BR] Chapter Two"]
    assert all(text.startswith("[pt-BR] ") for text in all_sources(book) if text.strip("⟦1/⟧"))

    shown = obt(data_dir, "projects", "show", "the-lighthouse-keeper")
    assert shown.exit_code == 0, shown.output
    assert "Keeper.pdf" in shown.stdout

    again = obt(data_dir, "translate", str(source), "--to", "pt-BR", "--engine", "fake")
    assert again.exit_code == 0, again.output
    assert "Reusing project the-lighthouse-keeper" in again.stderr
    assert "Converting" not in again.stderr

    wrong = obt(data_dir, "export", "the-lighthouse-keeper", "--format", "md")
    assert wrong.exit_code == 1


# ---------------------------------------------------------------- PDF (built-in reader)


def test_without_docling_the_built_in_reader_converts_the_pdf(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_docling.remove(monkeypatch)
    source = build_sample_pdf(tmp_path / "in" / "keeper.pdf")

    result = obt(data_dir, "translate", str(source), "--to", "fr", "--engine", "fake")

    assert result.exit_code == 0, result.output
    assert "Converting the PDF to EPUB with the built-in reader" in result.stderr
    assert "converted 4/4 pages" in result.stderr
    output = next((data_dir / "projects").glob("*/output/*.epub"))
    book = read_book(output)
    assert chapters(book) == ["[fr] Chapter One", "[fr] Chapter Two"]
    text = " ".join(all_sources(book))
    assert RUNNING_HEADER not in text
    with zipfile.ZipFile(output) as archive:
        assert "EPUB/images/image-0001.png" in archive.namelist()


@pytest.mark.epubcheck
def test_the_built_in_conversion_passes_epubcheck(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openbooktranslation.formats.pdf import convert_pdf

    fake_docling.remove(monkeypatch)
    out = tmp_path / "keeper.epub"
    convert_pdf(build_sample_pdf(tmp_path / "keeper.pdf"), out)

    assert_valid_epub(out)


# ---------------------------------------------------------------- PDF (real docling, opt-in)


@pytest.mark.pdf
@pytest.mark.slow
def test_real_docling_pdf_to_translated_epub(data_dir: Path, tmp_path: Path) -> None:
    source = build_sample_pdf(tmp_path / "in" / "keeper.pdf")

    result = obt(data_dir, "translate", str(source), "--to", "fr", "--engine", "fake")

    assert result.exit_code == 0, result.output
    output = next((data_dir / "projects").glob("*/output/*.epub"))
    book = read_book(output)
    assert chapters(book) == ["[fr] Chapter One", "[fr] Chapter Two"]
    text = " ".join(all_sources(book))
    assert RUNNING_HEADER not in text
    with zipfile.ZipFile(output) as archive:
        assert any(name.startswith("EPUB/images/") for name in archive.namelist())


@pytest.mark.pdf
@pytest.mark.slow
@pytest.mark.epubcheck
def test_real_docling_conversion_passes_epubcheck(tmp_path: Path) -> None:
    from openbooktranslation.formats.pdf import convert_pdf

    out = tmp_path / "keeper.epub"
    convert_pdf(build_sample_pdf(tmp_path / "keeper.pdf"), out)

    assert_valid_epub(out)
