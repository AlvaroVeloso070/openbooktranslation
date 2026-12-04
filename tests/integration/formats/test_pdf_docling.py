"""Real docling conversions of the generated sample PDF (opt-in: ``OBT_PDF_TESTS=1``).

The first run downloads docling's layout models from Hugging Face (hence ``enable_socket``).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from openbooktranslation.formats.pdf import load_pdf, map_docling
from openbooktranslation.placeholders import strip_placeholders
from tests.helpers.fake_docling import sample_exports
from tests.helpers.pdf import RUNNING_HEADER, build_sample_pdf

pytestmark = [pytest.mark.pdf, pytest.mark.slow]


def test_the_sample_pdf_converts_like_the_recorded_fixture(tmp_path: Path) -> None:
    source = build_sample_pdf(tmp_path / "keeper.pdf")
    progress: list[tuple[int, int]] = []

    content = load_pdf(source, progress=lambda done, total: progress.append((done, total)))

    book = content.book
    assert progress[-1] == (4, 4)
    assert [d.title for d in book.documents] == ["Chapter One", "Chapter Two"]
    text = " ".join(strip_placeholders(b.source) for b in book.iter_blocks())
    assert RUNNING_HEADER not in text
    first = book.documents[0].blocks
    assert any("/aside[1]/p[" in b.locator for b in first)  # the footnote
    assert any(b.locator.endswith("/figure[1]/figcaption[1]") for b in first)
    assert len(content.images) == 1
    # The recorded fixture the offline tests use still describes what docling produces.
    recorded = map_docling(sample_exports(), name="keeper").book
    assert [[b.locator for b in d.blocks] for d in book.documents] == [
        [b.locator for b in d.blocks] for d in recorded.documents
    ]
