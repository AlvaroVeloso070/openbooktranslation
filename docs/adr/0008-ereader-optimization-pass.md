# ADR 0008: Optimize EPUB exports for e-readers in a separate pass

- **Status:** Accepted
- **Date:** 2026-12-04

## Context

Translated EPUBs are read on Kindle (through Send to Kindle) and Kobo devices. The writers of [ADR 0003](0003-epub-in-place-xhtml-rewrite-zip-lxml.md) copy the original package almost unchanged, and the builder (E08) writes a minimal EPUB 3. On devices this shows up as:

- **Covers.** Covers go missing or are badly framed. Kindle needs both `properties="cover-image"` and `<meta name="cover">`, and it chokes on CMYK or progressive JPEGs and EXIF data. A cover page without an SVG wrapper is cropped or shrunk.
- **Progress shown as locations.** Kindle shows "Location x of y" because the book has no page list. Send to Kindle turns an EPUB 3 `page-list` into "Page x of y" when every label is a number. It takes the last label as the page count.
- **Old EPUB 2 books.** They have no navigation document, so they cannot carry an EPUB 3 page list.
- **Same identity as the original.** The translation keeps the original's `dc:identifier` and `dcterms:modified`, so a device library can mix it up with the original.

## Decision

- **A separate pass.** Every EPUB export (`epub`, `bilingual-epub`, DOCX → `epub`) goes through `formats/epub/ereader.py` after its writer: `optimize_epub(source, out, options)`. The writers stay as they are; the pass works on any EPUB they produce.
- **Structure changes allowed for exports.** This amends ADR 0003's "copy every entry unchanged" for exports only (the stored source is never touched). The pass may:
  - add or rewrite the cover page;
  - add a navigation document (EPUB 2 → EPUB 3), an NCX (EPUB 3 without one), landmarks, guide references and a page list;
  - insert page-break markers between blocks;
  - change the OPF metadata: a new stable identifier (the original goes to `dc:source`), `dcterms:modified`, `xml:lang`;
  - normalize the cover image.
- **Generated page numbers.** Page numbers come from the translated text: `chars_per_page` (default 1850) characters per page, and each spine document starts a page. Markers sit between blocks, so a re-imported export segments like its source. Page breaks from the source (another edition's numbers) are neutralized, and the segmenter never translates `page-list` labels.
- **EPUB 2 upgrade.** EPUB 2 books are upgraded to EPUB 3 by default (`output.ereader.upgrade_epub2`):
  - OPF 2 attributes become `meta refines`;
  - documents get the HTML5 doctype, and markup HTML5 rejects is fixed (HTML 4 presentational attributes and elements become CSS; added 2026-12-21, after real books exported with new epubcheck errors);
  - a navigation document is built from the NCX, which is kept.
- **Pillow.** Cover images are handled with Pillow (license MIT-CMU, a permissive HPND variant, added to the license allowlist). A cover is re-encoded only when it needs it, as a baseline RGB JPEG without EXIF that fits 1600×2560. SVG covers are kept with a warning; no rasterizer with a compatible license is worth the weight.
- **The user's cover.** The cover chosen by the user is stored normalized in the project folder (`cover.jpg` or `cover.png`) and replaces the book's own cover in every export.
- **Settings.** Everything is configurable under `output.ereader` in `pipeline.yaml`, and on by default.

## Consequences

- **Re-exporting is stable.** Exports are deterministic for a given time stamp, and optimizing an optimized book gives the same book.
- **epubcheck stays clean.** The optimized fixture books pass epubcheck 5 with no warnings.
- **More files in exports.** They gain a few `obt-` files (`obt-toc.ncx`, `obt-nav.xhtml`, `obt-cover.xhtml`, `obt-cover.jpg`) and `obt-page-N` ids.
- **Kindle behaviour is not guaranteed.** Send to Kindle's use of the page list is not documented by Amazon. It relies on community reports, and it must be checked on a device or in Kindle Previewer.
- **The upgrade is best effort.** Unusual XHTML 1.1 markup may still be invalid HTML5; devices render it anyway.
