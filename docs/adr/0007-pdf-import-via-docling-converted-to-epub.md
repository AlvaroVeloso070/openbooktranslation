# ADR 0007: PDF import through docling, converted to EPUB at import

- **Status:** Accepted; amended by [0013](0013-pdf-export-with-typst.md) (PDF output is no longer out of scope: every book can be exported as a PDF made with Typst) and by [0016](0016-built-in-pdf-reader-pypdfium2.md) (PDFs import without the extra, through a built-in pypdfium2 reader; docling is used when it is installed)
- **Date:** 2026-12-04

## Context

E08 adds PDF books. A PDF has no structure to rewrite in place, and PDF output is out of scope. The reader must stay permissive ([ADR 0006](0006-license-apache-2.md)): PyMuPDF is AGPL, so the layout analysis comes from docling (MIT). But docling is heavy: PyTorch, layout models downloaded from Hugging Face on first use, about 1 GB installed.

## Decision

- **Optional extra.** PDF support is the `pdf` extra (`openbooktranslation[pdf]`):
  - `docling-slim[format-pdf,models-local,convert-core,feat-ocr-rapidocr-onnx]`, which skips docling's CLI extra;
  - `torch`, `torchvision`.
  - The core and the default test run never import docling. Without the extra, a PDF raises `MissingExtraError` (an `UnsupportedBookError("install openbooktranslation[pdf]")`): `415 missing_extra` in the API, a message and exit code 1 in the CLI.
- **CPU PyTorch.** `[tool.uv.sources]` takes `torch`/`torchvision` from the PyTorch CPU index on Linux and Windows (macOS wheels are CPU-only already). This keeps the lock free of the proprietary NVIDIA CUDA wheels and keeps the install small. A user who wants GPU conversion can install a CUDA build of PyTorch in the same environment.
- **Converted to EPUB at import.** At import, docling converts the PDF to a docling document, `formats/pdf.py` maps it to a `Book`, and the EPUB builder writes `source.epub`:
  - running headers and page numbers removed;
  - chapters from the headings;
  - footnotes at the end of their chapter;
  - images kept.

  From then on the project is an EPUB project:
  - the in-place EPUB writer, the preview and the EPUB export work unchanged;
  - the user can fix the converted book before translating it;
  - `source_sha256` is the PDF's checksum, so translating the same PDF again reuses the project.
- **No telemetry.** `HF_HUB_DISABLE_TELEMETRY=1` is set before docling runs. The only network access is the one-off model download.
- **Typer.** `docling-core` requires `typer<0.28`, so the core requirement is `typer>=0.26.0` (it was `>=0.29`). The CLI uses nothing newer.

## Consequences

- PDF outputs are the EPUB ones. The original PDF is not kept in the project, only its name and checksum.
- Conversion takes seconds per page on a CPU, and the first run downloads the models. The CLI prints progress per batch of pages. The web upload waits for the conversion and shows only a "Converting the PDF" message.
- License review of the extra's closure (checked by `tests/test_licenses.py` when the extra is installed):
  - Every package is permissive: MIT, BSD, Apache-2.0, PSF, MPL-2.0, plus MIT-0, MIT-CMU (Pillow), Zlib, CC0-1.0, 0BSD, BSL-1.0, CNRI-Python and `Apache-2.0 WITH LLVM-exception` (PyTorch).
  - Two free-text fields were reviewed by hand. SciPy is BSD-3-Clause, and its wheels bundle `libgfortran` under the GCC Runtime Library Exception, which allows use from non-GPL code. pypdfium2 is BSD-3-Clause / Apache-2.0, and PDFium's bundled libraries are permissive.
- The default CI job does not install the extra. A dedicated job runs `uv sync --extra pdf` and the `pdf` tests (`OBT_PDF_TESTS=1`).

## Alternatives considered

- **PyMuPDF / pymupdf4llm:** AGPL, rejected by ADR 0006.
- **pdfminer.six / pypdf text extraction only:** permissive and light, but no layout analysis: reading order, headers, footnotes and tables would be guesswork.
- **Keep the PDF as the source, with a PDF-specific project format:** the writer, the preview and the exports would all need a PDF path, for no gain, since PDF output is out of scope.
- **Standard `docling`:** also pulls docling's CLI and formats we do not use. Its OCR (RapidOCR) lacks onnxruntime, so OCR of scanned pages would silently be off.
