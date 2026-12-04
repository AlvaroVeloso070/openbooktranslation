# E08: More input formats (PDF, DOCX)

**Status:** Not started · **Depends on:** E01, E04 · **MVP:** no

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

## Required tests
- [ ] **EPUB builder:** structure and metadata; `@pytest.mark.epubcheck` validity; inline spans decoded.
- [ ] **PDF:** use a small generated PDF fixture with headings, paragraphs, a footnote, a running header and an image. Check chapter detection, header removal, footnote placement and image extraction. Mark it `slow`, and skip it when the extra is not installed. CI installs the extra in one job.
- [ ] **PDF missing extra:** a clear error from both the API (`415` with the message) and the CLI.
- [ ] **DOCX:** block extraction with run placeholders; an identity round-trip keeps the formatting (compare run properties); prefix translation appears.
- [ ] **End-to-end with FakeEngine:** PDF → project → translate → EPUB export opens, and has the expected chapter count.

## Deliverables

- `formats/pdf.py`, `formats/docx.py`, `formats/epub/builder.py`
- fixtures and tests
- optional extra in `pyproject.toml`
- docs updated (README features, user guide)

## Definition of Done
- [ ] Global [Definition of Done](README.md#definition-of-done)
- [ ] The license check passes with the `pdf` extra installed.

## Kick-off prompt
> Implement epic E08 described in `docs/epics/E08-more-input-formats.md`. Build the EPUB-from-model builder first (with epubcheck tests), then the DOCX reader/writer, then the docling-based PDF reader behind the optional `pdf` extra.

## Notes / follow-ups
-
