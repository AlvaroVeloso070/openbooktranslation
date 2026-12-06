# ADR 0016: Built-in PDF reader with pypdfium2; docling stays optional

- **Status:** Accepted; amends [0007](0007-pdf-import-via-docling-converted-to-epub.md)
- **Date:** 2026-12-06

## Context

[ADR 0007](0007-pdf-import-via-docling-converted-to-epub.md) made PDF import depend on the `pdf` extra: docling, PyTorch and layout models, about 1 GB. That is too heavy for the default install, so out of the box a PDF could not be imported at all ("install openbooktranslation[pdf]"). Most books people bring are born-digital PDFs (made by InDesign, LaTeX, Word): their text layer is exact, and their outline (bookmarks) often names every chapter and section. A light reader can turn those into a good EPUB without a layout model.

ADR 0007 rejected "pdfminer.six / pypdf text extraction only" because reading order, headers, footnotes and tables would be guesswork. This ADR reconsiders that for born-digital books: the content-stream order is the reading order for the common producers, and heuristics plus the outline recover the structure well enough to translate (checked on SWEBOK v4: 411 pages, two columns, 23 chapters, 63 figures, converted in about 15 seconds).

## Decision

- **pypdfium2 is a core dependency** (`pypdfium2>=5.0`). It is Apache-2.0 / BSD-3-Clause, has no Python dependencies, and ships prebuilt wheels (PDFium compiled in, about 3-5 MB) for Windows, macOS and Linux (manylinux and musllinux) on x86-64 and ARM64. It was already in the lock through docling, and `formats/pdf.py` already used it for the page count and metadata.
- **The built-in reader** (`formats/pdf_basic.py`) reads each page with PDFium:
  - characters with their font, size (the size times the text matrix scale), weight and italic flags, joined into lines and runs of one style; PDFium's end-of-line hyphen marks words split across lines, and they are joined;
  - blocks (paragraphs) from line spacing, indents, font size and columns; a paragraph goes on across a column or page break when its last line has no sentence end and the next starts in lower case;
  - headings from the outline when the PDF has one (the bookmark level gives the heading level, so chapters follow the bookmarks), otherwise from the font size and short bold lines;
  - lists from bullets and numbers, `pre` from fixed-pitch fonts, `em`/`strong`/`sup`/`sub` spans inside paragraphs;
  - running headers and page numbers: short lines in the top or bottom margin that repeat on three or more pages (numbers and roman numerals ignored), or bare page numbers;
  - **figures are rasterized:** regions of vector drawings and pictures next to a "Figure N" caption (or pictures, or drawings with small labels) are rendered to PNG at 2x with `page.render(crop=...)`, and their labels leave the text flow. Pictures repeated at the same place on three or more pages (logos) and tiny ones are ignored.

  The resulting entries go through the same mapping as docling's (`formats/pdf_entries.py`: footnotes, captions, chapters, `Book`), so the rest of ADR 0007 is unchanged: the PDF becomes `source.epub` at import.
- **Which reader runs.** docling when it is installed (the `pdf` extra), otherwise the built-in reader. `OBT_PDF_READER=basic|docling` forces one; forcing `docling` without the extra raises `MissingExtraError` (`415 missing_extra`, CLI exit code 1). Any other value is ignored with a warning.
- **A PDF with no text layer** (a scanned book) raises `UnsupportedBookError("scanned", ...)`, which points to the `pdf` extra for OCR.

## Consequences

- PDF import works in every install. The `pdf` extra is now an upgrade: OCR of scanned pages, table structure, and layout analysis for unusual layouts.
- Known limits of the built-in reader:
  - no OCR;
  - tables are read as paragraphs, row by row (no table structure);
  - the text inside figures (labels of a diagram) is part of the picture, so it is not translated;
  - unusual reading orders (text placed out of order by the producer, complex magazine layouts) can come out in the wrong order;
  - nested lists with unusual bullets (`o`) and math are read as plain paragraphs.
- License review (`tests/test_licenses.py`): pypdfium2's license field is the free text "BSD-3-Clause, Apache-2.0, dependency licenses", reviewed by hand. PDFium is BSD-3-Clause; the libraries it bundles (FreeType, libjpeg-turbo, libpng, OpenJPEG, LittleCMS, zlib, ICU, abseil and others, listed in the wheel's `licenses/BUILD_LICENSES`) are permissive; the musllinux wheels also carry musl (MIT) and the GCC runtime libraries under the GCC Runtime Library Exception, which allows use from non-GPL code.
- The default test run converts PDFs written in code (`tests/helpers/pdf.py`) with the real pypdfium2: no network, no models.

## Alternatives considered

- **pdfminer.six:** permissive (MIT) and has a layout analysis, but it is pure Python (slow on a 400-page book), pulls `cryptography`, and cannot render. Figures made of vector drawings would still need a renderer, so pypdfium2 would be needed anyway.
- **pypdf:** permissive and already in the dev tools, but its text extraction gives no per-character fonts or positions good enough for headings and columns, and it cannot render either.
- **Ship docling in the core:** about 1 GB with PyTorch, plus a model download on first use; rejected for the default install.
- **Keep figure labels as text** (no rasterizing): the labels would be scattered through the paragraphs as loose words; a picture of the diagram reads better, at the cost of leaving its labels untranslated.
