# E16 — PDF export, and the translated title in the file names

**Status:** In progress · **Depends on:** E04, E05, E07, E08, E11, E13 · **MVP:** no

## Goal

Every book can be exported as a PDF, to print it or to read it on any screen. The engine suggests the book's title and authors in the target language at the start of a translation; the user can edit them, ask again or go back to the original. They name every export (`Três Fábulas de Esopo - Esopo.epub`, `….pdf`) and go inside the EPUB, DOCX and PDF files.

## Context

- [ADR 0013](../adr/0013-pdf-export-with-typst.md): PDF export with Typst (the `typst` package, a core dependency), rendered from the translated EPUB; licensing, fonts and the alternatives considered. It amends [ADR 0007](../adr/0007-pdf-import-via-docling-converted-to-epub.md), which left PDF output out of scope.
- [ADR 0014](../adr/0014-translated-title-and-export-file-names.md): the title suggestion, its storage per target language, the rule that an edit is never overwritten, and the file names. It amends [ADR 0005](../adr/0005-local-storage-project-folder-sqlite.md)'s `output/` layout.
- [Architecture §4](../architecture.md#4-pipeline) (the rebuild stage, the job's title step), [§6](../architecture.md#6-storage) (`book_metadata`, `output/`), [§7](../architecture.md#7-http-api) (the metadata routes, `application/pdf`).
- [E11](E11-ereader-optimized-export.md): the e-reader pass (still EPUB-only) and the user's cover, which the PDF uses too.

## Scope

**In:**
- File names `"<title> - <authors>.<ext>"`, safe on every common file system, the same on disk and in the download.
- The title and authors per target language: the job's suggestion, edits, suggest again, reset; API, CLI and the Export screen's title card.
- The translated title and authors inside EPUB (`dc:title`, `dc:creator`, NCX), DOCX (core properties) and PDF (metadata and title page) exports.
- The `pdf` output format for every source format: cover, title page, table of contents, page size (`output.pdf`), the user's cover.
- PDF in the Export screen (the format, page size, open inline in a new tab).

**Out:**
- Linked footnotes and internal links in the PDF, the book's CSS in the PDF, fonts for CJK and Arabic shipped with the app, a background export job, a page count for PDFs. These are listed under follow-ups below.
- MD and TXT metadata (the formats have no place for it); they only get the new name.

## Stories

### E16-1 Export file names
As a reader, I want my exports named after the book, so that I find them in a file manager or an e-reader library.

**Acceptance criteria**
- `storage/filenames.py`: `export_stem`, `export_filename`, `is_safe_export_name`, and `safe_upload_name` (moved from the projects router, unchanged).
- Names are `"<title> - <authors>"`, made safe by the rules of ADR 0014: NFC; control, bidi and invisible format characters dropped (zero-width joiners kept); `:` → ` -`, `/ \ |` → `-`, `? * < >` dropped, `"` → `'`; leading and trailing dots and spaces stripped; one to three authors joined with `", "`, more as `"<first> et al."`; at most 150 characters and 184 bytes, and the whole path within Windows' limit (the budget depends on the output folder, never under 40 characters); Windows device names get a `_` prefix; idempotent.
- The bilingual EPUB is `"<name>.bilingual.epub"`.
- The download route accepts names by `is_safe_export_name` instead of an ASCII pattern, and still refuses traversal, symlinks out of `output/` and unknown extensions.

### E16-2 Storage per language
As a user translating a book into two languages, I want a title for each.

**Acceptance criteria**
- Migration `0005_book_metadata.sql`: `book_metadata(language PK, title, authors JSON, origin CHECK IN ('engine','user'), engine, model, updated_at)`.
- `Repository.book_metadata(lang)`, `save_book_metadata(..., origin, mode)` with `insert` (never replaces a row), `keep_edit` (replaces a suggestion, never an edit) and `replace`; `delete_book_metadata(lang)`.

### E16-3 The engine's suggestion
As a user, I want the engine to propose the title a publisher would print, so that I do not have to look it up.

**Acceptance criteria**
- `pipeline/prompts/metadata.j2`: an established title when there is one, else a faithful one; authors kept or transliterated, never translated, one per input author; the glossary entries found in the title or the authors; the style prompt.
- `pipeline/stages/metadata.py`: `suggest_metadata`, `export_metadata` (the stored row, else the original), `normalize_metadata`. An empty answer is not stored; another number of authors keeps the original names.
- A job suggests after the analysis, only when the target language has no row (`stage="metadata"` events). Any engine error is a `stage.failed` event; the job goes on.
- `JobManager.suggest_metadata(project, replace_edit=)` asks on demand; over an edit without `replace_edit` it raises `MetadataEditedError`.
- The fake engine script answers the suggestion with `book_metadata` (default: no suggestion), without counting it as a call.

### E16-4 The title inside the files
As a reader, I want the translated title in my e-reader's library, not the original one.

**Acceptance criteria**
- `formats/epub/metadata.py` `set_epub_metadata`: the main `dc:title`; the `dc:creator` elements with the `aut` role or no role (other roles kept); stale sort keys and alternate-script forms dropped; NCX `docTitle`/`docAuthor`.
- `formats/docx.py` `set_docx_metadata`: core `title` and `author`.
- Applied before the e-reader pass, so its cover page, nav and NCX use the new title; without a stored row the OPF bytes are the same as before.

### E16-5 API and CLI
As a user, I want to see and change the title from the API and the command line.

**Acceptance criteria**
- `GET`, `PUT`, `DELETE /api/projects/{slug}/metadata` and `POST /api/projects/{slug}/metadata/suggest` (`replace_edit`); `BookMetadataOut.file_stem`; `ProjectOut.metadata`. Errors: `409 metadata_edited`, `409 job_running`, `502 suggestion_failed`, `429`, `503`.
- `obt metadata SLUG [--title T] [--author A]... [--no-authors] [--suggest [--replace-edit]] [--reset]` prints the title, the authors, their origin and the name the exports get; `obt projects show` shows the translated title.
- The OpenAPI export and the web API types are regenerated.

### E16-6 The title card
As a user, I want to see and fix the title before I export.

**Acceptance criteria**
- The Export screen starts with the title and authors in the target language, their origin and "Files are named “…”" (the real name, with the chosen format's extension).
- **Edit** (title and authors), **Suggest with engine** (asks before replacing an edit) and **Use the original**.
- The Translate screen's activity feed shows the title step.

### E16-7 EPUB → Typst converter
As a developer, I want a pure converter from XHTML to Typst, so that the PDF keeps the book's structure.

**Acceptance criteria**
- `formats/pdf_export/typst_markup.py`: `typst_string`, `typst_lang` (`pt-BR` → `lang: "pt", region: "BR"`), and a `Converter` for headings (levels normalized per document), paragraphs, emphasis, super/subscript, small, underline, strike, external links, line breaks, rules, images and figures, lists, quotes, `pre`/`code`, tables with spans, definition lists, notes in `aside`, `span[lang]`; scripts, styles, inline SVG and MathML dropped with a warning; unknown elements transparent.
- `formats/pdf_export/document.py`: `PdfOptions`, `PdfReport`, `PdfRenderError`; the preamble (document metadata, page and margins, language, justified text, chapters on a new page, page numbers); the spine walk (linear documents first; nav, NCX and the book's own cover page skipped); `ImageStore` (Pillow check, conversion, scaling, neutral names).
- The document: cover → title page → contents → body.
- `EpubInspection` reports the book's own cover page (`cover_page`) and cover image path (`cover_image`).

### E16-8 PDF end to end
As a user, I want to export any book as a PDF.

**Acceptance criteria**
- `typst>=0.15,<0.16` in the core; `pypdf` for tests.
- `render_pdf` compiles in a temporary root, with no packages and no network; Typst errors become `PdfRenderError`.
- `write_book_as_epub` writes any source format as an EPUB; the `pdf` export renders it, writes through a temporary file and deletes the intermediate EPUB. `ExportReport.cover` and `warnings` come from the render; it runs in a worker thread.
- `pdf` is valid for every source format, after the existing ones; `output.pdf` (`page_size`, `toc`).
- The book's own SVG cover is used (Typst draws SVG); SVG images lose their links to other files.
- API: `application/pdf`, `500 pdf_failed`; PDFs are served with a CSP their browser viewers accept. CLI: `--format pdf`, `--cover` for EPUB and PDF.
- `tests/test_licenses.py` pins typst's declared license (ADR 0013); `scripts/wheel_smoke.py` exports a PDF from the installed wheel.

### E16-9 PDF in the Export screen
As a user, I want to export a PDF from the browser.

**Acceptance criteria**
- The PDF format option ("To print, or to read on any screen") for every book.
- With PDF: the "Reading on" choice is hidden; the cover and the page size (A5, A4, Letter, 6×9 in) are shown.
- "Open" opens a PDF inline in a new tab.
- The fake engine script of the e2e suite answers the title ("Três Fábulas de Esopo" / "Esopo"); the specs expect the new names.

### E16-10 Documentation
As a contributor, I want the decisions and the new behaviour written down.

**Acceptance criteria**
- ADRs 0013 and 0014; the ADR and epic indexes.
- [architecture.md](../architecture.md), [user-guide.md](../user-guide.md), [testing.md](../testing.md), the CHANGELOG and the README.

### E16-11 The translated title in the library and the book
As a user, I want to see each book under its title in the language I translate into, from the moment I add it, with the original title still visible.

**Acceptance criteria**
- Adding a book (`POST /api/projects`) asks the engine for the title and authors in the target language (mode `insert`). If the engine fails, takes too long (90 s) or the project is busy, the import still succeeds; the first job asks again.
- `ProjectSummaryOut` (and so `ProjectOut`) has `translated_title` and `translated_authors`, or `null` without a row for the target language.
- The library cards and rows, the sidebar, the command palette, the toolbars, the reader and the generated covers show the translated title and authors. Search matches the original and the translated ones; sorting by title uses the shown title.
- The Translate screen shows the original title in parentheses under the translated title, and the original authors in parentheses after the translated names when they differ, smaller and muted, with the book's `lang`.
- A title saved by a job's title step, or edited on the Export screen, shows without reloading the page.

## Required tests

- [x] File names: a table of rules, a property test (safe, NFC, within the limits, idempotent), the author list shortened before the title, CJK byte budget, combining marks, reserved names; safe and unsafe export names; `safe_upload_name` (`tests/unit/storage/test_filenames.py`).
- [x] Downloads: traversal names are 404; unsafe names (RLO, leading space, 300 bytes) are neither listed nor served; a Unicode name with spaces is listed and served with `filename*` (`tests/api/test_exports.py`).
- [x] Repository: per-language rows, `insert` never replaces, `keep_edit` keeps an edit, delete (`tests/unit/storage/test_book_metadata.py`); migration `0005` on an E15-era database, the `origin` constraint (`tests/unit/storage/test_db.py`).
- [x] The prompt snapshot (`tests/unit/pipeline/snapshots/metadata.txt`); the stage: storage, low effort, empty answer not stored, another number of authors keeps the originals, engine errors propagate (`tests/unit/pipeline/test_metadata.py`).
- [x] Jobs: the first job suggests and the next one does not ask; an edit is never asked about; an empty suggestion is reported; a failed suggestion never stops the job; suggest on demand replaces a suggestion, keeps an edit unless told, refuses while a job runs (`tests/integration/pipeline/test_jobs_metadata.py`).
- [x] EPUB metadata on EPUB 3 and EPUB 2 (roles, NCX, no authors, authors added, unchanged OPF bytes) (`tests/integration/formats/test_epub_metadata.py`); DOCX core properties (`tests/integration/formats/test_docx.py`).
- [x] Export stage: the title before the e-reader pass, bilingual, without the pass, no metadata writers without a row, no file left after a failed write, DOCX, text formats only renamed, the path budget (`tests/integration/pipeline/test_export_metadata.py`).
- [x] API (`tests/api/test_metadata.py`) and CLI (`tests/integration/test_cli_metadata.py`) for show, edit, reset, suggest, `replace_edit`, errors and the export name; the fake script's `book_metadata` (`tests/api/test_fake_script.py`).
- [x] Converter: one case per mapping, tables with spans, injection characters and a property test on `typst_string`, `typst_lang`, every mapping compiles, Arabic compiles (`tests/unit/formats/pdf_export/test_typst_markup.py`).
- [x] Document: the preamble per page size, images (formats, scaling, SVG sizes, SVG links removed, external entities and too-large SVGs refused), the image store, the spine order, contents, raster and SVG covers, the cover page skipped, a `.typ` snapshot (`tests/unit/formats/pdf_export/test_document.py`).
- [x] PDF rendering, read back with pypdf: every fixture tree (title, author, outline, body, cover), the title page, the SVG cover, SVG links outside the book, a chosen cover, page sizes and contents, Arabic, a broken image, Typst failures and warnings, no reads outside the root (`tests/integration/formats/test_pdf_export.py`).
- [x] PDF export from EPUB, EPUB 2, Markdown, text, Word and imported PDF: name, counts equal to the own-format export, metadata, outline, cover; the translated title; the user's cover; no cover; `output.pdf`; system fonts on in production; no temporary files after a failure or a success (`tests/integration/pipeline/test_export_pdf.py`).
- [x] API: build, list and download a PDF; `500 pdf_failed` leaves nothing; PDF for a Markdown book (`tests/api/test_exports.py`); the PDF CSP (`tests/api/test_security.py`). CLI: `translate --format pdf`, `export --format pdf --cover`, `--no-cover` (`tests/integration/test_cli_pipeline.py`).
- [x] `typst`'s reviewed license (`tests/test_licenses.py`); the wheel smoke test exports a PDF (`tests/packaging/test_wheel_smoke.py`).
- [x] Web: the title card (`TitleSection.test.tsx`), encoded names in links (`ExportPage.test.tsx`), the title step in the activity feed, the client's metadata calls, the PDF format label and validity (Vitest).
- [x] E2E: the exports carry the translated title, and an edit renames the next one (`export.spec.ts`); `translate.spec.ts` and `quality.spec.ts` expect the new names.
- [x] E16-11: the suggestion at import is stored and a later job does not ask again; a stored row is kept; engine errors, an unknown engine, a timeout, a locked project and a running job are only logged (`tests/integration/pipeline/test_jobs_metadata.py`). The import returns the translated title and the list carries it; failed or empty suggestions still import; another target language gives `null` (`tests/api/test_metadata.py`). The fake script answers the title without latency (`tests/api/test_fake_script.py`).
- [x] E16-11 web: the title helpers (`bookTitle.test.ts`), search and sort (`libraryView.test.ts`), the library card (`LibraryPage.test.tsx`), the header with the originals and the refresh after the job's title step (`TranslatePage.test.tsx`), the metadata stage on the stream (`jobStream.test.ts`); E2E: an added book shows the translated title in the book and the library (`import-sheet.spec.ts`).
- [x] Web: the PDF options on the Export screen (page size, contents, cover, no "Reading on", open in a new tab), the PDF page size in the book settings, PDFs never opened by the reader, Preview builds a format it can show (`ExportPage.test.tsx`, `BookSettingsSheet.test.tsx`, `files.test.ts`, `PreviewPage.test.tsx`); `pdf.spec.ts` end to end (page size saved, exact name, inline `application/pdf`, new-tab link, download).

## Deliverables

- `src/openbooktranslation/storage/filenames.py`, `storage/migrations/0005_book_metadata.sql`, `storage/repository.py` (`book_metadata`)
- `pipeline/prompts/metadata.j2`, `pipeline/stages/metadata.py`, `pipeline/jobs.py` (`_suggest_metadata_first`, `suggest_metadata`), `pipeline/config.py` (`pdf`, `PdfConfig`), `pipeline/stages/rebuild.py`
- `formats/epub/metadata.py`, `formats/docx.py` (`set_docx_metadata`), `formats/base.py` (`write_book_as_epub`), `formats/pdf_export/`
- `server/routers/metadata.py`, `server/routers/exports.py`, `server/security.py` (PDF CSP), `server/errors.py`, `server/schemas.py`, `server/fake_script.py`
- `cli.py` (`obt metadata`, `--format pdf`)
- `web/src/features/export/TitleSection.tsx`, `ExportPage.tsx`, `web/src/lib/format.ts`, the API client and types
- E16-11: `pipeline/jobs.py` (`suggest_metadata_on_import`), `server/routers/projects.py`, `web/src/lib/bookTitle.ts` and the screens that show a book's title
- ADRs 0013 and 0014, and this epic

## Definition of Done

- [ ] Global DoD ([docs/epics/README.md](README.md#definition-of-done))
- [x] `typst`'s license reviewed and pinned (ADR 0013, `tests/test_licenses.py`)
- [ ] Manual check with `obt serve` and the fake engine (needs the user): import `public-domain-short`, translate, edit the title on the Export screen, export EPUB and PDF and check the names; open the PDF inline in a real browser (cover, title page, contents, hyphenation in pt-BR) with the PDF CSP; check `dc:title` in the EPUB.
- [ ] Manual check of the title prompt with a real engine (a well-known book with an established translated title; a non-Latin target language).

## Kick-off prompt

> Implement epic E16 following docs/epics/E16-pdf-export-and-translated-titles.md, ADR 0013 and ADR 0014.

## Notes / follow-ups

- **Status (2026-12-05):** every story (E16-1 to E16-10) is implemented with its tests. The epic stays *In progress* until the manual checks of the Definition of Done are done (the global DoD asks for demonstrated acceptance criteria).
- **Preview builds a readable format:** with PDF (or Word) as a book's default output, Preview's "Build an export" asks for an EPUB (or the book's own text format) instead, so the reader can show what it built.
- **The book's own SVG cover** (E16-8, after review): the PDF uses it (the EPUB keeps it, with E11's warning). SVG images lose their `href`s to other files before Typst sees them: Typst reads in-root links (the other assets) and fails the whole PDF on a link it cannot follow (outside the root, absolute, a URL). Links into the SVG and embedded bitmaps are kept; SVGs with external entities or over 10 MB are left out with a warning. A user-chosen cover is never SVG (uploads accept JPEG, PNG, WebP and GIF).
- **Same name in two languages:** a title identical in two target languages gives both exports the same name, and the second overwrites the first. Add a language suffix when the name is taken by another language's export.
- **Fonts for other scripts:** the embedded fonts cover Latin, Greek, Cyrillic, Armenian and Georgian. Arabic, Hebrew, Devanagari, CJK, Korean and Thai need system fonts. Add a `font_paths` setting, or bundle a Noto subset as an optional extra.
- **CSS:** the PDF ignores the book's CSS (alignment, small caps, drop caps, colours). Map a few common properties.
- **Internal links and footnotes:** links inside the book and footnote references are plain text in the PDF. Turn them into Typst labels and links, and footnotes into `footnote`.
- **Long books:** the PDF is rendered inside `POST /exports` (in a worker thread), so the request stays open for the whole render. Make it a background export job with progress.
- **Page count:** `ExportReport.pages` is `None` for PDFs; report the PDF's page count.
- **E16-11 (2026-12-07):** the title is also asked when a book is added, and the UI shows it everywhere (ADR 0014 amendment). The first suggestion comes before the analysis, so it does not see the glossary.
- **Repeated suggestion:** when the engine suggests no title, nothing is stored, so every job asks again (one cheap request). Remember an empty answer per language if this costs too much.
- **Bilingual title:** the bilingual EPUB gets the translated title only. Consider an "Original / Translation" `dc:title` or an alternate-script refinement.
- **Old exports:** exports made before E16 keep their `<slug>.<target>.<ext>` names in `output/`; nothing renames or deletes them.
- **Not yet checked by hand:** the inline PDF in Firefox and Chrome with the PDF CSP (`frame-ancestors 'self'` only), and the title prompt with a real engine.
