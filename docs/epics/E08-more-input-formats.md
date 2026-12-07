# E08: More input formats (PDF, DOCX)

**Status:** Done · **Depends on:** E01, E04 · **MVP:** no

## Goal

Accept PDF and DOCX books. Convert them into the normalized model and output a translated EPUB (or Markdown), since rewriting PDF layout in place is out of scope.

## Context

- [case-study.md §3](../case-study.md#3-licensing-note): why `docling` (MIT) and not PyMuPDF (AGPL)
- [architecture.md §3](../architecture.md#3-domain-model), [ADR 0006](../adr/0006-license-apache-2.md)

## Scope

**In:**
- `formats/pdf.py`, a `docling`-based reader behind an optional extra: `openbooktranslation[pdf]`
- `formats/docx.py`, a `python-docx` reader and writer
- an "EPUB from model" builder for sources that have no EPUB to rewrite
- UI and CLI messaging when the extra is missing

**Out:**
- OCR tuning for scanned books beyond docling's defaults
- PDF output

## Stories

### E08-1 EPUB builder from the normalized model
As the pipeline, I want to produce a clean EPUB 3 from any `Book`, so that non-EPUB sources have a good output format.

**Acceptance criteria**
- Builds a valid EPUB 3: nav, OPF, one XHTML file per document, minimal CSS, and title and author metadata.
- Headings, paragraphs, lists, blockquotes and tables map to semantic XHTML. Inline spans are decoded to elements.
- Images extracted by the reader are embedded.

### E08-2 PDF reader (docling)
As a user, I want to translate a PDF book.

**Acceptance criteria**
- With the `pdf` extra installed, the docling document is mapped to `Book`:
  - chapters come from the heading hierarchy
  - running headers, footers and page numbers are removed
  - footnotes are kept as blocks at the end of their chapter
  - images are extracted
- Without the extra, `UnsupportedBookError("install openbooktranslation[pdf]")` is raised, and the UI shows it.
- Long conversions run off the event loop and report progress.

### E08-3 DOCX reader and writer
As a user, I want to translate DOCX manuscripts and get DOCX back.

**Acceptance criteria**
- Paragraphs and headings become blocks. Runs with formatting (bold, italic, hyperlinks) become placeholders.
- The writer rewrites text in place, preserving run formatting, much as the EPUB in-place strategy does. EPUB output is also available through E08-1.

### E08-4 Built-in PDF reader (follow-up, [ADR 0016](../adr/0016-built-in-pdf-reader-pypdfium2.md))
As a user, I want to import a PDF book without installing the heavy `pdf` extra.

**Acceptance criteria**
- [x] Without docling, a born-digital PDF is converted with pypdfium2 (a core dependency): chapters from the outline or the font sizes, paragraphs across columns and pages, hyphenated words joined, lists, code, inline styles, running headers and page numbers removed, footnotes at the end of their chapter.
- [x] Figures (vector drawings and pictures next to a caption) are rendered to PNG with their captions; their labels leave the text. Repeated logos and tiny pictures are ignored.
- [x] docling is used when it is installed; `OBT_PDF_READER=basic|docling` forces one, and forcing docling without the extra is the old `missing_extra` error.
- [x] A PDF with no text layer says it needs OCR (the `pdf` extra).
- [x] Tests run the real pypdfium2 on PDFs written in code (no network); the license test accepts pypdfium2 in the core after a hand review.

## Required tests
- [x] **EPUB builder:** structure and metadata; `@pytest.mark.epubcheck` validity; inline spans decoded.
- [x] **PDF:** use a small generated PDF fixture with headings, paragraphs, a footnote, a running header and an image. Check chapter detection, header removal, footnote placement and image extraction. Mark it `slow`, and skip it when the extra is not installed. CI installs the extra in one job.
- [x] **PDF missing extra:** a clear error from both the API (`415` with the message) and the CLI.
- [x] **DOCX:** block extraction with run placeholders; an identity round-trip keeps the formatting (compare run properties); prefix translation appears.
- [x] **End-to-end with FakeEngine:** PDF → project → translate → EPUB export opens, and has the expected chapter count.

## Deliverables

- `formats/pdf.py`, `formats/docx.py`, `formats/epub/builder.py`
- fixtures and tests
- optional extra in `pyproject.toml`
- docs updated (README features, user guide)

## Definition of Done
- [x] Global [Definition of Done](README.md#definition-of-done)
- [x] The license check passes with the `pdf` extra installed.

## Kick-off prompt
> Implement epic E08 described in `docs/epics/E08-more-input-formats.md`. Build the EPUB-from-model builder first (with epubcheck tests), then the DOCX reader/writer, then the docling-based PDF reader behind the optional `pdf` extra.

## Notes / follow-ups

**Done in E08**
- **Decision: a PDF becomes an EPUB at import** ([ADR 0007](../adr/0007-pdf-import-via-docling-converted-to-epub.md)). docling → `Book` → the EPUB builder → `source.epub`, so the project is an EPUB project: the in-place writer, the preview and the EPUB exports work unchanged, and "translated EPUB" output comes for free. `source_sha256` is the PDF's checksum (re-translating the same PDF reuses the project). This replaces "output a translated EPUB (or Markdown)": PDF → Markdown is not offered.
- **Format registry:** `BookFormatHandler` gained `exporters` (DOCX → EPUB), `converter` and `import_as` (PDF → EPUB). `write_book(..., output_format=)` dispatches to an exporter. `output.format` accepts `docx`; valid outputs: `docx` → `docx`, `epub`. At import, a preset's `epub` becomes `docx` for a DOCX book ("get DOCX back").
- **EPUB builder** (`formats/epub/builder.py`): EPUB 3 with OPF (uuid5 identifier, title, authors, language or `und`, `dcterms:modified`), nav, CSS, one XHTML per document, images. The structure is rebuilt from the block locators (the DOCX and PDF readers emit XHTML-like paths: `ul[1]/li[2]`, `table[1]/tr[2]/td[1]`, `figure[1]#0`, `aside[1]/p[1]`, ...), with an allowlist of tags and repairs for misplaced elements. Only `http(s)`/`mailto` links are kept. epubcheck-clean on the fixtures, Markdown, DOCX and PDF conversions.
- **DOCX** (`formats/docx.py`, python-docx, MIT): run-level placeholders with the run's `w:rPr` kept on the span (the most common formatting of the paragraph is the base), hyperlinks as `a`, and void placeholders for tabs, breaks, images, fields (a complex field is one atom) and bookmarks. Headings from `Title` / `Heading N` / outline levels; lists from numbering; tables; quotes; content controls. A level-1 heading or the Title starts a new document (`main`, `main-NNNN`). The writer rebuilds the changed paragraphs' runs in place and sets the language (document defaults and core properties). EPUB export maps run formatting to `strong`/`em`/`u`/`s`/`sup`/`sub`.
- **PDF** (`formats/pdf.py`): pypdfium2 for the page count, metadata and password detection; docling in batches of 8 pages (`page_range`), progress after each batch, in a worker thread; mapped from docling's JSON export (`export_to_dict()`), so the mapper is tested without docling. Heuristics on top of docling's labels: furniture layer skipped; repeated running headers (same text, digits ignored, on ≥ 3 pages) and margin page numbers dropped; footnotes (docling label, or a marker at the bottom 20% of a page with nothing below it) moved to an `aside` at the end of the chapter; `Figure N` / `Fig. N` text right after a picture becomes its caption. `HF_HUB_DISABLE_TELEMETRY=1` is set.
- **Extra:** `pdf = docling-slim[format-pdf,models-local,convert-core,feat-ocr-rapidocr-onnx], torch, torchvision`, with torch/torchvision from the PyTorch CPU index on Linux/Windows (`[tool.uv.sources]`). `docling-core` pins `typer<0.28`, so the core now needs `typer>=0.26.0` (it was `>=0.29.3`; the lock has 0.27.3). License review in ADR 0007; `tests/test_licenses.py` checks the extra's closure when it is installed.
- **Missing extra:** `MissingExtraError` (an `UnsupportedBookError("install openbooktranslation[pdf]")`). API: `415 missing_extra` with an install hint, checked before the upload is read. CLI: `Error: install openbooktranslation[pdf]: ...`, exit code 1.
- **Uploads:** `.docx` and `.pdf` accepted (ZIP and `%PDF-` magic). UI: the drop zone accepts them and shows "Converting the PDF to EPUB…" while the server converts. Preview: a DOCX original is offered as a download, and its export preview builds an EPUB.
- **Tests:** generated fixtures only:
  - `tests/helpers/docx.py`, and `tests/helpers/pdf.py` (a hand-written PDF: two chapters on four pages, with a running header, page numbers, a footnote and an image with its caption);
  - `tests/fixtures/pdf/sample.docling.json`, docling's recorded export of that PDF;
  - `tests/helpers/fake_docling.py`, which lets the default run cover the mapping, the conversion, the import, the API, the CLI and FakeEngine end to end;
  - the opt-in `pdf` marker (`OBT_PDF_TESTS=1`), which runs the real docling and checks that the recorded export still matches;
  - a new `pdf` CI job.
- **Verified locally:** `uv sync --extra pdf` resolves the CPU builds (torch 2.15.0+cpu), the `pdf` tests pass (including epubcheck on the converted EPUB), and so does the license test with the extra.

**Done after E08 (E08-4, [ADR 0016](../adr/0016-built-in-pdf-reader-pypdfium2.md))**
- `formats/pdf_entries.py` holds the reader-independent mapping (entries → furniture, footnotes, captions, chapters → `Book`); `formats/pdf_basic.py` is the pypdfium2 reader; `formats/pdf.py` picks the reader (`pdf_reader()`) and keeps the docling mapping.
- Checked on SWEBOK v4 (411 pages, InDesign, two columns): 23 chapters from the outline, 63 figures with 57 captions, running headers gone, about 15 s.

**Follow-ups**
- Built-in PDF reader: no table structure (rows come out as paragraphs), `o` sub-bullets and math are plain paragraphs, figure labels are not translated, links are not kept, and no OCR.
- DOCX: headers, footers, footnotes/endnotes, comments and text boxes are not translated. Tracked changes inside a rewritten paragraph are flattened. Right-to-left and East Asian `w:lang` attributes (`w:bidi`, `w:eastAsia`) are not set.
- PDF heading levels: docling often reports every section header as level 1, so sub-sections can become chapters of their own. A font-size-based level guess would help.
- PDF: the web UI shows no page-by-page conversion progress (the upload request waits; progress is logged and printed by the CLI). Possible: an import job with SSE events.
- PDF: the original file is not kept in the project (only its name and checksum).
- Outputs not offered yet: TXT/Markdown → EPUB (the builder can do it; `exporters` would need adding), PDF → Markdown, and DOCX → bilingual EPUB (E07's bilingual writer rewrites an EPUB source; a DOCX book would need the builder's EPUB first). PDF books get `bilingual-epub` already, since they are stored as EPUB.
- Typer: move back to the latest typer when docling-core lifts its `<0.28` pin.
- Packaging: `check_dist.py` does not inspect the `pdf` extra's metadata. `tests/test_licenses.py::test_the_core_does_not_need_the_pdf_extra` checks the installed metadata instead.
