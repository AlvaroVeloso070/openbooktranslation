# E01: Document model and formats (EPUB, TXT, MD)

**Status:** Done · **Depends on:** E00 · **MVP:** yes

## Goal

Read a book into the normalized model (`Book → Document → Block` with inline placeholders) and write it back with translations applied, keeping everything else byte-for-byte where possible. After this epic, an identity "translation" of an EPUB produces an equivalent, valid EPUB.

## Context

- [architecture.md §3](../architecture.md#3-domain-model): domain model, placeholders, segmentation rules
- [architecture.md §4 (rebuild)](../architecture.md#4-pipeline)
- [ADR 0003](../adr/0003-epub-in-place-xhtml-rewrite-zip-lxml.md): zipfile + lxml, in-place rewrite
- [testing.md](../testing.md): fixtures, the `epubcheck` marker

## Scope

**In:**
- `model.py`
- `placeholders.py`
- `formats/base.py` (Reader and Writer protocols, registry)
- `formats/epub/{reader,segmenter,writer,ncx}.py`
- `formats/text.py` (TXT and Markdown)
- token estimation helper
- DRM detection

**Out:**
- Persistence (E02)
- LLM calls (E03)
- Bilingual output (E07)
- PDF and DOCX (E08)

## Stories

### E01-1 Domain model
As a developer, I want typed models for books, so that every layer speaks the same language.

**Acceptance criteria**
- `InlineSpan`, `Block`, `Document` and `Book` are pydantic models, as specified in architecture §3.
- Block ids are stable and deterministic: the same input gives the same ids.
- `estimate_tokens(text)` is a cheap heuristic (chars/4 with a CJK adjustment). It is documented as an estimate and can be swapped later.

### E01-2 Placeholder codec
As the pipeline, I want inline markup turned into placeholders and back, so that the LLM sees clean text and formatting survives.

**Acceptance criteria**
- Encodes paired inline elements as `⟦n⟧…⟦/n⟧` and void elements as `⟦n/⟧`, numbered in document order starting at 1.
- `decode(text, spans)` rebuilds the lxml children: element text and tails, attributes, namespaces.
- `validate(translated, spans)` returns a list of typed problems:
  - missing, duplicated or unknown placeholders
  - bad nesting
  - stray `⟦` or `⟧`
- Literal `⟦` and `⟧` characters in the source are escaped so they cannot collide.

### E01-3 EPUB reader
As a user, I want my EPUB 2 or 3 opened correctly, so that every chapter is found in reading order.

**Acceptance criteria**
- Follows `META-INF/container.xml` to the OPF, then reads the manifest, spine order and metadata (`dc:title`, `dc:creator`, `dc:language`).
- Resolves relative hrefs, including URL-encoded ones.
- Rejects DRM or encrypted content (`META-INF/encryption.xml` covering spine items) with `UnsupportedBookError("encrypted")`.
- Rejects zip-slip paths and absurd sizes (configurable limit) with clear errors.
- Tolerates common real-world quirks: a missing `nav`, XHTML served with an HTML doctype, and a BOM. When the strict XML parse fails, it falls back to the `lxml.html` parser and logs a warning.

### E01-4 Segmenter
As the pipeline, I want each document split into translatable blocks, so that chunks map cleanly back to XHTML.

**Acceptance criteria**
- Implements the segmentation rules in architecture §3:
  - block tags
  - deepest block holding text
  - mixed content split into text runs
  - skip list (including `translate="no"`, `pre`, `code`, `script`, `style`, `math`, `svg`)
  - extra `skip_selectors`
- Sets each block's `kind`, `locator` (xpath), `source`, `spans` and `tokens`.
- `nav.xhtml` is segmented. NCX `navLabel/text` entries become `toc_label` blocks (`ncx.py`).

### E01-5 EPUB writer (in-place rewrite)
As a user, I want the translated EPUB to look exactly like the original, so that only the language changes.

**Acceptance criteria**
- `write_epub(source_path, book, translations: dict[block_id, str], out_path, target_language)`:
  - rewrites only the affected XHTML, nav and NCX files
  - sets `dc:language` in the OPF
  - copies every other entry unchanged
- `mimetype` comes first and is stored without compression; other entries keep their original compression.
- Blocks with no translation keep the source text. The writer returns a report listing untranslated block ids.
- Leading and trailing whitespace and the XML declaration and doctype of each document are preserved.

### E01-6 TXT and Markdown
As a user, I want plain-text and Markdown books supported, so that simple sources work too.

**Acceptance criteria**
- **TXT:** documents are split on configurable chapter heading patterns (default: lines matching `^(chapter|capítulo|chapitre|kapitel)\b` case-insensitively, or `^#+ `); otherwise the whole file is one document. Blocks are paragraphs separated by blank lines.
- **Markdown:** parsed with `markdown-it-py`. Headings, paragraphs, list items and blockquotes become blocks. Inline emphasis, links and code are placeholdered; fenced code blocks are skipped.
- Writers rebuild the file with the translations in place.

## Required tests
- [x] **Model:** ids are deterministic across two reads of the same file; `estimate_tokens` is monotonic and handles CJK.
- [x] **Placeholders (unit):** nested `em`/`strong`/`a`/`sup`; void `br` and `img`; attributes and namespaces preserved; literal `⟦` escaped.
- [x] **Placeholders (Hypothesis):** for generated inline trees, `decode(encode(x)) == x` structurally; `validate` accepts any permutation that keeps nesting valid and rejects drops and duplicates.
- [x] **Reader:** EPUB 3 fixture (spine order, metadata); EPUB 2 + NCX fixture; missing nav; HTML-doctype fallback; URL-encoded hrefs.
- [x] **Reader security:** encrypted fixture → `UnsupportedBookError`; zip-slip entry rejected; size limit enforced.
- [x] **Segmenter:** golden test on `inline-heavy` (block count, kinds, sources); skip rules (`pre`, `code`, `translate="no"`, custom selector); mixed-content runs.
- [x] **Writer round-trip:** identity translations produce a canonicalized-equivalent XHTML for every document (C14N comparison); non-XHTML entries are byte-identical; `mimetype` comes first and is uncompressed.
- [x] **Writer with translation:** "prefix" translations appear in the output at the right locators; `dc:language` is updated; untranslated blocks are reported and keep the source.
- [x] **NCX:** labels are translated in `toc.ncx`.
- [x] **TXT and Markdown:** chapter splitting; paragraph blocks; Markdown inline placeholders; fenced code untouched; identity round-trip equals the input (modulo trailing newline).
- [x] **`@pytest.mark.epubcheck`:** epubcheck reports no errors on the round-tripped and prefix-translated outputs of every EPUB fixture.

## Deliverables

- `model.py`, `placeholders.py`, `formats/**`
- fixtures under `tests/fixtures/books/` and `tests/fixtures/text/`
- a fixture helper that zips unpacked EPUB trees
- one small public-domain Gutenberg EPUB (with its license header)

## Definition of Done
- [x] Global [Definition of Done](README.md#definition-of-done)
- [x] `lxml` and `markdown-it-py` added; no `ebooklib` or `PyMuPDF`.
- [x] Architecture §3 updated if the segmentation rules changed during implementation.

## Kick-off prompt
> Implement epic E01 described in `docs/epics/E01-document-model-and-formats.md`. Read `docs/architecture.md` §3–4 and ADR 0003 first. Start with the placeholder codec and its Hypothesis tests, then reader → segmenter → writer, with round-trip tests at each step. Keep the default test run offline; epubcheck tests use the `epubcheck` marker.

## Notes / follow-ups
- **Deviations / decisions taken in E01:**
  - **Gutenberg fixture:** the session could not download files, so instead of a checked-in `gutenberg-short.epub` there is a generated tree, `tests/fixtures/books/public-domain-short/` (Aesop retellings, CC0, EPUB 3 with nav *and* NCX like Gutenberg output). All fixtures are unpacked trees zipped at test time by `tests/helpers/books.py`; there are no binary fixtures.
  - **`InlineSpan` gained two optional fields:** `nsmap` (namespace declarations made on the element itself) and `raw` (verbatim content of opaque spans). Skipped inline elements (`code`, `math`, `translate="no"`, pagebreaks, custom selectors), comments and processing instructions become opaque void placeholders.
  - **Placeholder errors:** `decode()` raises `placeholders.PlaceholderError` (with typed `PlaceholderProblem`s). Mapping it to `InvalidOutput` belongs to the engine/pipeline layer (E03/E04); E01 does not import `engines/`.
  - **Locators** are element paths of local names (`/html[1]/body[1]/p[3]`, `#k` for mixed-content runs), not general XPath. The writer re-segments the documents it rewrites and checks every block's id and source (`BookMismatchError` if the book was read with other options or the file changed).
  - **Nav labels:** inside a `nav`, each `li`'s `a`/`span` label is its own `toc_label` block. Without this, a translation that moves text outside the link produced an invalid nav document (caught by epubcheck).
  - **Writer details:** blocks whose translation equals the source are left untouched, so identity round-trips are byte-identical; invalid translations keep the source and are listed in `WriteReport.invalid`; `xml:lang`/`lang` on the root of rewritten XHTML documents is set to the target language; empty non-void XHTML elements are serialized with an end tag (`<a id="x"></a>`); an XHTML 1.1 doctype leaves named entities (`&nbsp;`) unexpanded, so the reader resolves them from the HTML5 entity table (unknown ones trigger the HTML fallback).
  - **Readers/writers** take an optional `FormatOptions` (`segmentation`, `limits`, `chapter_patterns`); writers accept it too because they re-segment. Defaults: 10 000 entries, 256 MiB per entry, 1 GiB total.
  - **TXT/Markdown:** documents are `main` (single) or `main-0000`, `main-0001`, ... when split. Markdown is split at level-1 headings (ATX `#` and setext `===`). Translated blocks are written as one line (no re-wrapping); Markdown text is backslash-escaped, link hrefs are written in markdown-it's normalized (percent-encoded) form, and tables, fenced/indented code and HTML blocks are left untouched.
  - Dependencies: `lxml`, `markdown-it-py`, `cssselect` (BSD-3, for `skip_selectors`); dev: `types-lxml`.
- **Follow-ups for later epics:**
  - E02: persist `Book`/`Block` as produced here (spans are JSON, including `nsmap`/`raw`); store the `FormatOptions` used at import so the writer can be called with the same options at export.
  - E03/E04: map `PlaceholderError` to `InvalidOutput`; call `validate()` before storing a translation and on manual edits (E05 `PATCH`).
  - E04: pass `pipeline.yaml` `segmentation.skip_selectors` into `SegmentOptions`; expose `chapter_patterns` for TXT if useful.
  - E06: the Review UI can show `InlineSpan.raw` (e.g. the code inside an opaque `⟦n/⟧` chip).
  - E07: bilingual output can reuse `segmenter.Target` (container and inline nodes) to insert the translation next to the source.
  - Later: add a real Gutenberg EPUB fixture; translate Markdown table cells; re-wrap translated TXT paragraphs to the original width; optionally translate `<title>`, `alt` text and the NCX `docTitle`.
