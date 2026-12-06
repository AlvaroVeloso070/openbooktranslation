"""A stand-in for docling and pypdfium2, so the docling reader runs offline without the
``pdf`` extra.

:func:`install` patches :mod:`openbooktranslation.formats.pdf` to "convert" any PDF into the
recorded docling export of the sample PDF (``tests/fixtures/pdf/sample.docling.json``, made by
real docling from :func:`tests.helpers.pdf.build_sample_pdf`, in two batches of two pages).
The real conversion is tested by the opt-in ``pdf`` tests.

:func:`remove` makes docling look uninstalled, so PDFs go to the built-in reader (real
pypdfium2, part of the core install) even where the extra is installed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from openbooktranslation.formats import pdf
from tests.helpers.books import FIXTURES

DOCLING_FIXTURE = FIXTURES / "pdf" / "sample.docling.json"
SAMPLE_PAGES = 4
SAMPLE_BATCH = 2


def sample_exports() -> list[dict[str, Any]]:
    """The recorded docling exports of the sample PDF (pages 1-2 and 3-4)."""
    return json.loads(DOCLING_FIXTURE.read_text(encoding="utf-8"))


@dataclass
class FakeDocling:
    """What the fake recorded, and knobs to make it fail."""

    pages: int = SAMPLE_PAGES
    metadata: dict[str, str] = field(
        default_factory=lambda: {"Title": "The Lighthouse Keeper", "Author": "Ann Keeper; Bo Lamp"}
    )
    open_error: Exception | None = None
    convert_error: Exception | None = None
    calls: list[tuple[str, tuple[int, int]]] = field(
        default_factory=list[tuple[str, tuple[int, int]]]
    )
    options: list[Any] = field(default_factory=list[Any])

    def module(self, name: str) -> Any:
        fake = self

        class PdfDocument:
            def __init__(self, path: str) -> None:
                if fake.open_error is not None:
                    raise fake.open_error
                self.path = path

            def __len__(self) -> int:
                return fake.pages

            def get_metadata_dict(self) -> dict[str, str]:
                return dict(fake.metadata)

            def close(self) -> None:
                return None

        class DocumentConverter:
            def __init__(self, format_options: dict[str, Any]) -> None:
                fake.options.append(format_options)

            def convert(self, path: str, page_range: tuple[int, int]) -> Any:
                if fake.convert_error is not None:
                    raise fake.convert_error
                fake.calls.append((path, page_range))
                exports = sample_exports()
                data = exports[(page_range[0] - 1) // SAMPLE_BATCH % len(exports)]
                return SimpleNamespace(document=SimpleNamespace(export_to_dict=lambda: data))

        modules = {
            "pypdfium2": SimpleNamespace(PdfDocument=PdfDocument),
            "docling.datamodel.base_models": SimpleNamespace(
                InputFormat=SimpleNamespace(PDF="pdf")
            ),
            "docling.datamodel.pipeline_options": SimpleNamespace(
                PdfPipelineOptions=SimpleNamespace
            ),
            "docling.document_converter": SimpleNamespace(
                DocumentConverter=DocumentConverter,
                PdfFormatOption=lambda pipeline_options: pipeline_options,
            ),
        }
        return modules[name]


def install(monkeypatch: pytest.MonkeyPatch) -> FakeDocling:
    """Make :mod:`openbooktranslation.formats.pdf` read PDFs with a fake docling."""
    fake = FakeDocling()
    monkeypatch.delenv(pdf.PDF_READER_ENV, raising=False)
    monkeypatch.setattr(pdf, "docling_available", lambda: True)
    monkeypatch.setattr(pdf, "_import", fake.module)
    monkeypatch.setattr(pdf, "PAGE_BATCH", SAMPLE_BATCH)
    return fake


def remove(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the ``pdf`` extra look uninstalled (even where it is installed): PDFs are read by
    the built-in reader."""
    monkeypatch.delenv(pdf.PDF_READER_ENV, raising=False)
    monkeypatch.setattr(pdf, "docling_available", lambda: False)


def force_docling_without_the_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    """``OBT_PDF_READER=docling`` on an install without the ``pdf`` extra."""
    monkeypatch.setenv(pdf.PDF_READER_ENV, "docling")
    monkeypatch.setattr(pdf, "docling_available", lambda: False)


def write_fake_pdf(path: Path) -> Path:
    """A file that passes the PDF magic check (its content is ignored by the fake)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"%PDF-1.4\n% fake PDF for tests\n%%EOF\n")
    return path
