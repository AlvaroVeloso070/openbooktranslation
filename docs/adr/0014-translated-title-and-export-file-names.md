# ADR 0014: The translated title and authors, and the export file names

- **Status:** Accepted (amends [0005](0005-local-storage-project-folder-sqlite.md): the names of the files in `output/`; everything else in 0005 stands)
- **Date:** 2026-12-05

## Context

Until E16 the title and the authors were never translated. Every export kept the original `dc:title` (no prompt ever saw the title), and every file was named after the project slug and the target language: `output/<slug>.<target>.<ext>` (for example `three-fables-of-aesop.pt-BR.epub`). The reader of a Portuguese translation got a book called "Three Fables of Aesop" in their library, in a file named after an ASCII slug.

The user asked for the files to be named **"Title - Author"** in the target language, and for the same title and authors to be inside the books. A title is a creative choice (an already published translation has an established title; author names are transliterated, not translated), so it needs the engine, and it must be editable.

## Decision

1. **The engine suggests the title and authors once per target language, at the start of a translation job.**
   - The suggestion runs after the analysis (so the glossary it builds can reach the prompt) and before the first chunk: one `complete_json` request with low effort (`pipeline/prompts/metadata.j2`: the original title and authors, the book's declared language, up to 20 chapter titles, the glossary entries that occur in the title or the authors, and the user's style prompt). It asks for the title "as a publisher would print it" (the established title when there is one), and for exactly one entry per author, kept or transliterated, never translated.
   - It never fails or pauses the job. Any engine error, rate limits and sign-in errors included, becomes a `stage.failed` event with `stage: "metadata"` and the job goes on (`stage.started` / `stage.completed` otherwise).
   - An empty answer (no title) is not stored. When the engine returns another number of authors than the book has, the original names are kept.
2. **Stored per target language, in the project database** (`book_metadata`, migration `0005`): `language` (primary key), `title`, `authors` (JSON list), `origin` (`engine` or `user`), the `engine` and `model` that suggested it, `updated_at`. Changing the target language starts from the original title again; going back finds the earlier row.
3. **A user's edit is never overwritten.** Saves have three modes:
   - `insert` (the job's suggestion): writes only when the language has no row (`ON CONFLICT DO NOTHING`);
   - `keep_edit` (suggest again): replaces an engine row, never a user row;
   - `replace` (the user's edit, or suggest again with `replace_edit`): always writes.

   Asking for a new suggestion while the user's edit is stored, without `replace_edit`, is refused: `409 metadata_edited` in the API, an error in the CLI.
4. **Suggest again, edit or reset on demand.** API: `GET`, `PUT` and `DELETE /api/projects/{slug}/metadata` (the response includes `file_stem`, the name the exports get) and `POST /api/projects/{slug}/metadata/suggest` (`{"replace_edit": true}`; `502 suggestion_failed` when the engine fails or suggests nothing; `409` while a job runs). CLI: `obt metadata SLUG [--title T] [--author A]... [--no-authors] [--suggest [--replace-edit]] [--reset]`. The Export screen has a title card with Edit, **Suggest with engine** and **Use the original**. Without a stored row, exports use the original title and authors.
5. **Written inside the files where the format has a place for them:**
   - EPUB (`epub`, `bilingual-epub`, DOCX → `epub`): the main `dc:title`, the `dc:creator` elements with the `aut` role or no role (other roles, such as illustrators and translators, are kept), the NCX `docTitle`/`docAuthor`; the sort keys and alternate-script forms of the old title and names are dropped. This happens before the e-reader pass ([ADR 0008](0008-ereader-optimization-pass.md)), so the cover page, the navigation and the NCX it builds use the new title. Without a stored row, the EPUB is written exactly as before.
   - DOCX: the core properties `title` and `author` (names joined with `"; "`).
   - PDF ([ADR 0013](0013-pdf-export-with-typst.md)): the document's `/Title` and `/Author`, and the title page, with the translated or the original title and authors.
   - Markdown and text: not inside the file (there is no metadata block); only the file name.
6. **File names** (`storage/filenames.py`): `output/<title> - <authors>.<ext>`, the same name on disk and in the download (`Content-Disposition` with `filename*`).
   - The text is NFC-normalized and runs of whitespace become one space. Control characters, format characters (bidi overrides, zero-width spaces), surrogates, private-use and unassigned characters are dropped, except the zero-width non-joiner and joiner (U+200C, U+200D) that Persian and Indic spellings need.
   - Characters some system refuses are replaced: `:` → ` -` ("Title: Sub" → "Title - Sub"), `/`, `\` and `|` → `-`, `"` → `'`; `?`, `*`, `<` and `>` are dropped.
   - Leading dots, spaces and hyphens and trailing dots and spaces are stripped (a leading dot hides a file; Windows drops trailing dots and spaces).
   - Authors are cleaned the same way, and case-insensitive duplicates and empty names are dropped. One to three authors are joined with `", "`; more than three become `"<first> et al."`; without authors the name is the title alone.
   - Length: at most 150 characters and 184 UTF-8 bytes for the stem (room for `.bilingual.epub` and the writer's temporary suffix within the usual 255-byte limit), and the whole path within Windows' 259 characters: the stem may have `259 − len(output folder) − 1 − 38` characters (38: the longest temporary file name around the stem), never fewer than 40. When the name is too long, the author list is shortened first (all authors, then `"<first> et al."`, then the first author), then the title is cut at a word boundary, never inside a letter and its combining marks or a joined sequence.
   - A name Windows reserves for a device (`CON`, `NUL`, `COM1`…, with any extension) gets a `_` prefix. A book with no usable title is named `book`.
   - The bilingual EPUB is `"<name>.bilingual.epub"`.
   - The cleaning is idempotent. The download route accepts any name that passes the same rules (`is_safe_export_name`: a plain file name of 1–255 bytes, no separators or NUL, no control or invisible format characters, not hidden, no leading or trailing space or dot, not a device name) and still checks that the resolved path is a file directly inside `output/`.
   - Text projects without a title are named after the file the user imported, not after the stored copy (`source`).

## Consequences

- Exports read naturally in a file manager and an e-reader library: `Três Fábulas de Esopo - Esopo.epub`, with the same title inside.
- **One extra engine request per target language**, before the first chunk of the first job. When the engine suggests nothing, no row is stored, so the next job asks again.
- **Two target languages with the same title share a name**, so the second export overwrites the first in `output/` (for example a title kept unchanged in two languages). A language suffix on collision is a follow-up.
- **Old names are gone.** Exports made before E16 keep their `<slug>.<target>.<ext>` names in `output/` (they are still listed and served); new exports use the new names. Scripts that relied on the old names should pass `--out` to `obt export` / `obt translate`.
- Names may contain spaces and any letter, so the UI encodes them in links (`?export=<name>`) and the API serves them with RFC 6266 `filename*`.
- The bilingual EPUB gets only the translated title, not an "Original / Translation" pair.
- The prompt was checked only with the fake engine; its wording with real engines needs a manual check.

## Amendment (2026-12-07): asked at import, shown everywhere

- **When a book is added** (`POST /api/projects`), the server asks for the title and authors once, right after the project is created (`JobManager.suggest_metadata_on_import`, mode `insert`). This is the same request as decision 1, but it comes before any analysis, so no glossary reaches it.
  - The import never fails because of it. An engine error, an unknown engine, a busy or locked project, or no answer within 90 seconds is only logged.
  - The job keeps its title step (decision 1) as the fallback: it asks when the import got nothing, and skips when a row exists.
  - The CLI is unchanged: `obt translate` starts a job at once, and the job asks.
- **The UI shows the translated title and authors** instead of the original ones everywhere: the library, the sidebar, the command palette, the toolbars and the reader. The project summary (`ProjectSummaryOut`) carries `translated_title` and `translated_authors`, or `null` while the target language has no row.
  - The book's Translate screen adds the original title, and the original authors when they differ (for example names in Cyrillic), in parentheses, smaller and in a muted colour.
  - Searches match both the translated and the original title and names.
- **Consequences:**
  - The import takes one short engine request longer.
  - A first suggestion no longer benefits from the glossary. **Suggest with engine** on the Export screen asks again with it.

## Alternatives considered

- **Ask at import in the background** (amendment): the import would return at once, but the library and the book would have to poll for the title, and the request could collide with a job started right after the import.
- **Translate the title with the first chunk:** saves a request, but couples the title to the chunk contract and to its retries, and the title would come late for a job that pauses early.
- **Keep the slug-based names and translate only inside the files:** the user asked for readable names.
- **Transliterate names to ASCII:** safe everywhere, but wrong for most target languages; modern file systems handle Unicode names, so only the characters some system refuses are replaced.
- **Store the title in `pipeline.yaml`:** it is book data that changes per target language and has an origin (engine or user), like translations, so it lives in the database next to them.
