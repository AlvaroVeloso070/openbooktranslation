# ADR 0013: PDF export with Typst, from the translated EPUB

- **Status:** Accepted (amends [0007](0007-pdf-import-via-docling-converted-to-epub.md): PDF output is no longer out of scope; everything else in 0007 stands)
- **Date:** 2026-12-05

## Context

Users asked for the translated book as a PDF, to print it or to read it on any screen. [ADR 0007](0007-pdf-import-via-docling-converted-to-epub.md) left PDF output out of scope ("PDF outputs are the EPUB ones"), so until E16 every book could only be exported in its own format (or as EPUB, for Word books).

A PDF export has to:
- work for every source format (EPUB, Markdown, text, Word, and PDFs converted to EPUB at import);
- keep what the EPUB keeps: images, nested structure, tables, preformatted text, notes;
- typeset well: justified text, hyphenation in the target language, right-to-left scripts;
- stay within [ADR 0006](0006-license-apache-2.md) (no copyleft dependency in the core), install with `uv` on Linux, macOS and Windows without system libraries, and touch no network ([ADR 0011](0011-opt-in-update-check.md)).

## Decision

- **Typst, through the `typst` Python package (typst-py), as a core dependency.** It is pinned to one minor version (`typst>=0.15,<0.16`), because Typst's syntax still changes between 0.x releases. The wheel bundles the compiler as a native extension: no Typst CLI, no TeX, no system libraries. `pypdf` (BSD-3-Clause) is a development dependency, to read the PDFs back in tests.
- **The PDF is made from the translated EPUB**, not from the `Book` model. `formats/base.py` `write_book_as_epub` writes the translation as an EPUB with the writer that fits the source (the in-place EPUB writer, the DOCX `epub` exporter, or the EPUB builder for Markdown and text) into a hidden temporary file. `formats/pdf_export/` converts that EPUB's XHTML to Typst markup and compiles it. One renderer serves every source format, and the PDF keeps what the model would lose (loose images, nesting, tables, `pre`/`code`, notes). The intermediate EPUB is always deleted.
- **Book text never becomes Typst markup.** Every piece of text, attribute and file name goes into the generated source as a Typst string literal (`#"…"`, escaped by `typst_string`), so `#`, `$`, `*`, `@`, `[`, `//` and the like in a book are printed, never interpreted.
- **A closed compilation.** Each PDF is compiled in a fresh temporary directory, which is Typst's `root`: it holds only `main.typ` and the book's images, copied under neutral names (`assets/img-0001.png`) after a check with Pillow (size limit, WebP and other formats converted to PNG, very large images scaled down). Typst cannot read files outside its root, and the generated source imports no `@preview` package, so compiling never touches the network. SVG images (the book's own SVG cover among them) are passed to Typst as SVG, without their links to other files and refused when they declare external entities, because Typst would read in-root links (other assets) and fails the whole PDF on any link it cannot follow.
- **Fonts.** The preamble asks for `Libertinus Serif`, then `New Computer Modern` (both embedded in Typst), with `fallback: true`; code uses Typst's embedded monospace font (DejaVu Sans Mono). Exports let Typst use the system's fonts too (`PdfOptions.system_fonts`), for the scripts the embedded fonts lack; the tests turn them off, so their output does not depend on the machine.
- **What the PDF contains:** the cover (the user's chosen cover, E11, else the book's own, SVG included), a title page with the export's title and authors (translated or original, see [ADR 0014](0014-translated-title-and-export-file-names.md)), an optional table of contents (`output.pdf.toc`, when the book has at least two headings), then the spine (linear documents first; the nav and the NCX left out, and the book's own image-only cover page too when the PDF has a cover). Page size: `output.pdf.page_size` (`a5` by default, `a4`, `us-letter`, `6x9in`). The text language sets hyphenation, quotes and direction. The PDF's `/Title` and `/Author` come from the same title and authors.
- **The e-reader pass ([ADR 0008](0008-ereader-optimization-pass.md)) stays EPUB-only.** The PDF is rendered from the writer's EPUB, not from an optimized one.

## Consequences

- **Every book can be exported as PDF:** `pdf` is a valid output format for every source, listed last so the default stays the source's own format. API: `POST /api/projects/{slug}/exports {"format": "pdf"}`, served as `application/pdf`; a failed compilation is `500 pdf_failed` and leaves nothing in `output/`. CLI: `obt export --format pdf`, `obt translate --format pdf`.
- **Install size.** The `typst` wheel is about 30–34 MB to download and about 81 MB installed (0.15.2), for every install, the installer's included ([E14](../epics/E14-installer-and-updates.md)).
- **Licensing** (reviewed by hand; `tests/test_licenses.py` pins the declared license, so a change fails the test and asks for a new review):
  - `typst` declares `License-Expression: Apache-2.0` and ships typst-py's Apache-2.0 `LICENSE`. It has no Python dependencies. Typst itself is Apache-2.0.
  - The compiled extension bundles Rust crates, listed with their licenses in the CycloneDX SBOM inside the wheel (`typst-*.dist-info/sboms/typst-py.cyclonedx.json`). All are permissive: MIT, Apache-2.0 (also with the LLVM exception), BSD-2/3-Clause, ISC, Zlib, Unicode-3.0, Unlicense, 0BSD, CC0-1.0, BSL-1.0 (offered as an alternative), and one MPL-2.0 crate (`option-ext`), file-level copyleft that does not reach our code.
  - Embedded fonts: Libertinus Serif (SIL Open Font License 1.1); New Computer Modern (GUST Font License, or GPL-3.0 with the font exception); DejaVu Sans Mono (Bitstream Vera license). New Computer Modern is the one font under a GPL option. It is not our dependency: it sits inside a third-party binary we do not vendor or modify, and its font exception lets documents embed it without becoming GPL. Our preamble puts Libertinus Serif first; New Computer Modern is a fallback for characters Libertinus lacks, and is embedded in a PDF only when used.
  - Typst also bundles some data under CC BY-SA 3.0 (probably its citation styles, which the PDF export does not use). This was not verified in detail.
- **Script coverage.** The embedded fonts cover Latin, Greek, Cyrillic, Armenian and Georgian. Arabic, Hebrew (shaping), Devanagari and other Indic scripts, Chinese, Japanese, Korean and Thai need fonts installed on the system; without them Typst prints missing-glyph boxes. A `font_paths` setting or a bundled Noto subset is a follow-up.
- **Styling is the converter's, not the book's.** The book's CSS is mostly ignored (headings, emphasis, lists, tables, figures, quotes, code and notes get Typst's book styles). Internal links and footnote references are not linked in this version. Inline SVG, MathML and scripts are dropped with a warning.
- **Rendering is synchronous**, in a worker thread (`asyncio.to_thread`) inside `POST /exports`: a long book keeps the request open for its whole render. A background export job is a follow-up.
- **Typst upgrades need care.** A new minor version may change syntax: the pin, the snapshot of a generated `.typ` (`tests/unit/formats/pdf_export/snapshots/`) and the end-to-end PDF tests catch it before an upgrade lands.

## Alternatives considered

- **WeasyPrint** (BSD; HTML + CSS to PDF): renders the book's own CSS, but needs Pango and its system libraries, which are hard to get on Windows, and its hyphenation dependency (Pyphen) reports a tri-license string that needs its own review.
- **ReportLab or xhtml2pdf:** permissive and pure Python, but weak line breaking and justification, no shaping for right-to-left scripts, and we would have to bundle fonts.
- **fpdf2:** LGPL, outside ADR 0006's allowlist for the core.
- **PyMuPDF** (Story API): AGPL, rejected by ADR 0006.
- **Pandoc + LaTeX:** Pandoc is GPL, and a TeX distribution is a large separate install.
- **Printing with headless Chromium (Playwright):** good CSS support, but a browser download of hundreds of megabytes per install.
- **The Typst CLI as a subprocess:** the same compiler, but a separate install for the user (or a binary for us to ship per OS).
- **Rendering from the `Book` model:** simpler input, but it loses loose images, nesting, tables, preformatted text and notes, and would need its own structure code next to the EPUB builder's.
