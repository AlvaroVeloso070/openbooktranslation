# E11 — E-reader optimized EPUB export (Kindle, Kobo)

**Status:** Done · **Depends on:** E01, E04, E05, E06, E08 · **MVP:** no

## Goal

Every exported EPUB works well on Kindle (Send to Kindle) and Kobo:

- the cover shows in the library and fills the screen;
- the progress shows as "Page x of y" instead of "Location x of y";
- the navigation and metadata are complete.

Users can choose a cover image for books that have none, or replace the book's own cover.

## Context

- [ADR 0008](../adr/0008-ereader-optimization-pass.md): the separate optimization pass, generated page numbers, the EPUB 2 upgrade, and Pillow.
- [ADR 0003](../adr/0003-epub-in-place-xhtml-rewrite-zip-lxml.md): the in-place writer whose output is optimized.
- [Architecture §3–§4](../architecture.md): the rebuild stage and `output.ereader`.

## Scope

**In:**
- An optimization pass over `epub`, `bilingual-epub` and DOCX → `epub` exports:
  - cover detection and normalization, and a full-screen cover page;
  - generated page numbers (nav `page-list`, NCX `pageList`);
  - an NCX for EPUB 3 books, landmarks and guide;
  - a new identifier, `dcterms:modified` and languages;
  - the EPUB 2 → EPUB 3 upgrade;
  - hygiene fixes for Send to Kindle.
- A cover chosen by the user: CLI (`obt export --cover/--no-cover`), API (`PUT/GET/DELETE /api/projects/{slug}/cover`) and the Export screen.
- Settings under `output.ereader`, shown on the Configure screen.

**Out:**
- Kobo `.kepub.epub` output.
- An Adobe `page-map.xml`.
- Automatic typographic covers.

These are listed under follow-ups below.

## Stories

### E11-1 Page numbers on e-readers
As a reader, I want Kindle and Kobo to show pages, not locations, so that I know where I am in the book.

**Acceptance criteria**
- Every linear spine document starts a page.
- A new page starts at the first block after every `chars_per_page` characters (default 1850).
- Markers go between blocks; inside a list item or table cell where a `span` cannot sit between blocks.
- The nav `page-list` (hidden) and the NCX `pageList` list every page with numeric labels; the last label is the page count.
- Page breaks from the source lose their page-break semantics; their ids are kept.
- `page_numbers: off` leaves pagination alone.

### E11-2 A cover that works
As a reader, I want the cover to show in my device library and fill the screen.

**Acceptance criteria**
- The cover image is found in this order:
  1. the `cover-image` property;
  2. `<meta name="cover">`;
  3. the guide or landmarks cover page;
  4. an image-only first page;
  5. an image named "cover".
- It is marked with both `cover-image` and `<meta name="cover">`.
- It is re-encoded only when needed: format other than JPEG/PNG, CMYK or palette, progressive, EXIF, or larger than 1600×2560.
- An image-only cover page is rewritten as an SVG-wrapped, full-screen page; without one, `obt-cover.xhtml` is added first in the spine.
- SVG covers are kept with a warning.

### E11-3 Choose a cover
As a user, I want to set or replace the cover of my exports.

**Acceptance criteria**
- `obt export --cover IMAGE` stores the image normalized in the project and uses it; later exports keep using it; `--no-cover` forgets it.
- The API stores, serves and deletes the cover (413 when too large, 415 when not an image).
- The project details carry `cover_url`.
- The Export screen shows the cover with Choose / Remove buttons and the result of the last export (pages, cover, warnings).

### E11-4 Navigation, metadata and EPUB 2
As a reader with an older book, I want the same experience as with a modern one.

**Acceptance criteria**
- EPUB 2 books become EPUB 3 (`upgrade_epub2`), keeping their NCX:
  - OPF 2 attributes become refinements;
  - documents get the HTML5 doctype;
  - `<a name>` becomes an `id`;
  - a navigation document is built from the NCX.
- EPUB 3 books without an NCX get one, with the same hierarchy as the nav.
- Landmarks and guide gain the cover and the start of the text, labelled with text from the book.
- The book gets a stable identifier of its own; the original goes to `dc:source`, and the NCX `dtb:uid` follows it.
- Every XHTML document has an XML declaration and the right language. `img` without `src` is removed, and links to a `body` id point to the file.

## Required tests

- [x] Cover normalization:
  - a clean JPEG or PNG is kept byte-for-byte;
  - CMYK, progressive, EXIF orientation, alpha, too large, WebP and GIF are fixed;
  - unreadable and huge images are refused (`tests/unit/formats/epub/test_cover.py`).
- [x] Page breaks:
  - each linear document starts a page;
  - pages follow the amount of text, and long blocks carry over;
  - markers go inside list items, and inside the heading and links of a contents page;
  - documents without blocks get their marker in the body;
  - HTML (non-XML) documents are paginated;
  - the page list and NCX `pageList` are correct, and `playOrder` follows the reading order (`tests/integration/formats/test_epub_ereader.py`).
- [x] Source page numbers are neutralized; `page_numbers: off` changes nothing.
- [x] Re-reading an optimized book gives the same blocks.
- [x] Optimizing twice gives the same book, with and without a chosen cover.
- [x] All six cover detection paths. A chosen cover replaces or adds a cover. An unusable chosen cover and an unreadable cover are reported. SVG covers give a warning. A text page that shows the cover is left alone.
- [x] An NCX is added to EPUB 3 books, with nesting. Landmarks and guide are added; existing landmarks are kept; front matter is skipped.
- [x] EPUB 2 upgrade:
  - roles, file-as, events and named anchors are converted;
  - a book without an NCX still gets both tables of contents;
  - markup HTML5 rejects is fixed (meta, titles, `type` on links, table summaries, one `dc:date`, `xsi:type`, presentational HTML 4 to CSS), and passes epubcheck;
  - well-formed documents declared `text/html` get the XHTML media type;
  - with `upgrade_epub2: false` the book stays EPUB 2.
- [x] Hygiene:
  - identifiers are stable and distinct per language and bilingual;
  - `identifier-type` refinements are dropped;
  - a missing identifier is added;
  - modified date and languages are set (bilingual books keep theirs);
  - XML declarations are added;
  - empty `img` elements are removed;
  - links to a `body` id point to the file.
- [x] epubcheck (no warnings) on every fixture tree, EPUB 2 kept as EPUB 2, a cover page, and chosen covers (`-m epubcheck`).
- [x] Export stage:
  - reports pages, cover and warnings;
  - the optimization can be turned off;
  - options come from `pipeline.yaml`;
  - other formats are not optimized;
  - bilingual exports are optimized;
  - chosen covers are stored, replaced, removed and refused;
  - DOCX → EPUB exports are optimized.
- [x] CLI: report lines; `--cover` is used and kept; `--no-cover`; unusable or conflicting options exit with 2.
- [x] API: export report fields; cover upload, show, use and remove; normalization; 415; 413.
- [x] Config `output.ereader` defaults and limits; `ProjectPaths.cover`; the segmenter skips `page-list`.
- [x] Web: the Export screen's cover block and export result; the Configure screen's e-reader settings (Vitest).

## Deliverables

- `src/openbooktranslation/formats/epub/ereader.py`
- `src/openbooktranslation/formats/epub/cover.py`
- `pipeline/config.py` (`EreaderConfig`)
- `pipeline/stages/rebuild.py` (`set_cover`, `remove_cover`)
- `storage/paths.py` (`cover`)
- the CLI options
- the cover routes in `server/routers/exports.py`
- `ExportScreen.svelte` and the Configure form
- ADR 0008, and this epic

## Definition of Done

- [x] Global DoD ([docs/epics/README.md](README.md#definition-of-done))
- [x] Pillow's license (MIT-CMU) accepted through ADR 0008 and the license allowlist
- [ ] Manual check on devices (needs the user):
  - an EPUB 3, an EPUB 2 and a DOCX export in Kindle Previewer 3;
  - Send to Kindle: cover thumbnail, and "Page x of y" after choosing "Page in book";
  - a Kobo: cover and page count.

## Kick-off prompt

> Implement epic E11 following docs/epics/E11-ereader-optimized-export.md and ADR 0008.

## Notes / follow-ups

- **Kobo kepub:** a `kepub` output format (`.kepub.epub`, `koboSpan` spans) gives faster rendering and reading statistics on Kobo.
- **Adobe `page-map.xml`:** Kobo's EPUB renderer (RMSDK) could use it to show the same page numbers as Kindle. It was left out because epubcheck warns about the `page-map` spine attribute.
- **Automatic typographic cover:** a title/author cover for books that have none.
- **SVG covers:** rasterizing them needs a rasterizer with a compatible license. Until then, users choose a raster cover.
- **Send to Kindle:** if it ever ignores the page list on some devices, try the KFX route (calibre KFX Output). That would be a user-side tool, not a dependency.
