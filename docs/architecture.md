# Architecture

This document is the technical reference for OpenBookTranslation. The epics in [epics/](epics/README.md) implement it. If an implementation has to diverge, update this document (and add an ADR if the change is significant).

## 1. Overview

```
┌──────────────────────── Browser (127.0.0.1) ────────────────────────┐
│ React static SPA (Vite)                                             │
│ Library │ Translate (SSE) │ Review │ Preview │ Export │ Settings    │
└───────────────▲─────────────────────────────────────────────────────┘
                │ REST (JSON) + Server-Sent Events
┌───────────────┴──────────────── FastAPI (server/) ──────────────────┐
│ Routers: projects, pipeline, jobs, blocks, exports, engines         │
│ JobManager ──► PipelineRunner ──► Stages ──► Engine (adapter)       │
│      │               │                          │                   │
│      ▼               ▼                          ▼                   │
│  EventBus      ProjectStore (SQLite + folder)   claude-agent-sdk /  │
│                                                 anthropic / fake    │
└─────────────────────────────────────────────────────────────────────┘
```

- One Python process serves the API, the static UI and the background jobs. It uses asyncio tasks; there is no external queue.
- The same core is exposed through a CLI (`obt`) for headless use.
- Everything is stored on the user's disk, one folder per project.

## 2. Package layout

```
src/openbooktranslation/
  __init__.py             # __version__ (from package metadata)
  __main__.py             # python -m openbooktranslation
  cli.py                  # typer app: version, doctor, translate, projects, export, analyze, qa, serve, engines
  settings.py             # app settings (platformdirs paths, env overrides, settings.yaml)
  logging.py              # configure_logging: stderr + rotating <data_dir>/logs/obt.log
  model.py                # Book, Document, Block, InlineSpan (pydantic), estimate_tokens
  xmlutil.py              # safe lxml parsing (+ lxml.html fallback), prolog-preserving serialization
  formats/
    base.py               # Reader / Writer protocols, options, format registry
    errors.py             # InvalidBook, UnsupportedBook("encrypted"), UnsafeBook, BookTooLarge, BookMismatch
    epub/
      reader.py           # container.xml → OPF → spine → XHTML docs
      segmenter.py        # XHTML → Blocks (+ inline placeholders)
      writer.py           # Blocks + translations → new EPUB (in-place rewrite)
      bilingual.py        # (E07) bilingual-epub: each original block followed by its translation
      ereader.py          # (E11) e-reader pass over EPUB exports: cover, page list, NCX, EPUB 2 → 3
      cover.py            # (E11) cover image normalization (Pillow) and the full-screen cover page
      ncx.py              # toc.ncx labels (EPUB 2)
      builder.py          # (E08) a new EPUB 3 from any Book (DOCX → EPUB, PDF import)
    text.py               # TXT / Markdown reader & writer
    pdf.py                # (E08, `pdf` extra) docling → Book → EPUB, at import
    docx.py               # (E08) python-docx reader & in-place writer
  placeholders.py         # encode / decode / validate inline placeholders
  storage/
    paths.py              # data dir, project folder layout, slugs
    db.py                 # SQLite connection, migrations (PRAGMA user_version)
    migrations/           # 0001_init.sql, 0002_source_checksum.sql, 0003_quality.sql (E07)
    errors.py             # InvalidTransition, UnknownBlockError, UnknownJobError, ProjectNotFoundError, ProjectLockedError
    lock.py               # ProjectLock: per-project lock file (one writer process per project)
    repository.py         # typed async queries + state transitions: blocks, translations, jobs, usage
    project.py            # ProjectStore: create (import) / open / list / delete; Project
  engines/
    base.py               # Engine protocol, request/result models
    errors.py             # RateLimited, AuthRequired, EngineUnavailable, InvalidOutput, EngineError
    registry.py           # engine id → factory, capability metadata
    fake.py               # FakeEngine (identity / prefix / scripted / failing)
    claude_subscription.py# claude-agent-sdk based
    anthropic_api.py      # anthropic SDK based
    locate.py             # (E15) find the vendor tools outside PATH; child_env
    install/              # (E15) recipes.py, plan.py, runner.py, terminal.py, signin.py, log.py
  pipeline/
    config.py             # PipelineConfig (pydantic, typed sections) + YAML load/save, presets, JSON schema
    glossary.py           # GlossaryEntry + glossary.yaml load/save
    presets/              # fast.yaml, quality.yaml
    chunker.py            # token-budget chunking + continuity context
    prompts/              # jinja2 templates + render functions: translate.j2, analyze.j2, review.j2
    stages/               # translate.py, rebuild.py (export), analyze.py, review.py (E07)
    runner.py             # PipelineRunner: plans chunks, runs the translate stage with N workers, emits events
    events.py             # event models + in-process EventBus
    jobs.py               # JobManager: start/pause/resume/cancel, auto-resume, crash recovery
  qa/                     # (E07) deterministic checks: placeholders, length, untranslated, glossary, artifacts
  server/
    app.py                # create_app: FastAPI factory, error handlers, static mount with SPA fallback
    security.py           # LocalSecurityMiddleware: Host/Origin checks, body limit, security headers
    errors.py             # uniform error body + domain exception → HTTP status mapping
    schemas.py            # request/response models (the OpenAPI contract for web/)
    state.py              # AppState (settings, ProjectStore, JobManager, EngineRegistry) + dependencies
    sse.py                # job event stream: snapshot, Last-Event-ID replay, heartbeats
    health.py             # engine health cache (30 s)
    fake_script.py        # test-only scripted fake engine (OBT_FAKE_ENGINE_SCRIPT)
    fake_setup.py         # (E15) simulated engine setup under --engine-override fake
    model_pull.py         # (E15) one Ollama model download at a time, with its progress log
    serve.py              # `obt serve`: bind checks, uvicorn, browser
    openapi.py            # exports the schema to web/src/lib/api/openapi.json
    routers/              # system.py, engine_setup.py, credentials.py, settings.py, projects.py, blocks.py, config.py, jobs.py, exports.py, quality.py
    static/               # built frontend (generated; git-ignored; shipped in the wheel)
web/                      # React + Vite source (ADR 0009)
scripts/                  # build and release helpers: hatch_build.py, check_dist.py, wheel_smoke.py, release_notes.py
tests/                    # mirrors src/ ; fixtures/ ; contract/ ; packaging/ ; e2e lives in web/
```

**Packaging** (E10): the build backend is hatchling, with the version taken from the git tag by `hatch-vcs` (`v0.1.0` → `0.1.0`; `__version__` reads the installed metadata). `server/static/` is declared as a build *artifact*, so the git-ignored UI build goes into both the wheel and the sdist; the sdist also carries the `web/` sources. A build hook (`scripts/hatch_build.py`) fails the sdist/wheel build when `static/index.html` is missing, after trying `pnpm -C web install --frozen-lockfile && pnpm -C web build` when pnpm is available; editable installs skip it. The result runs with `uvx openbooktranslation serve`, without Node.js. Releases: see [CONTRIBUTING.md](../CONTRIBUTING.md#releasing).

## 3. Domain model

```python
class InlineSpan(BaseModel):          # an inline element replaced by a placeholder
    n: int                            # placeholder number, unique within the block
    tag: str                          # qualified tag name, e.g. "{http://www.w3.org/1999/xhtml}em"
    attrs: dict[str, str]
    void: bool                        # <br/>, <img/> → ⟦n/⟧ ; otherwise ⟦n⟧…⟦/n⟧
    nsmap: dict[str, str]             # namespace declarations made on the element itself
    raw: str | None                   # opaque content restored verbatim (skipped <code>, comments)

class Block(BaseModel):
    id: str                           # stable: f"{doc_index:04d}-{seq:05d}"
    document_href: str                # path inside the EPUB ("main" for TXT/MD, "main-NNNN" for DOCX)
    seq: int                          # order within the document
    locator: str                      # element path (EPUB) or line range "12-15" (TXT/MD)
    kind: Literal["heading", "paragraph", "list_item", "table_cell", "caption", "toc_label", "other"]
    source: str                       # text with placeholders, whitespace-normalized
    spans: list[InlineSpan]
    tokens: int                       # estimated source tokens

class Document(BaseModel):            # one spine item / chapter
    index: int
    href: str
    title: str | None
    blocks: list[Block]

class Book(BaseModel):
    format: Literal["epub", "txt", "md", "pdf", "docx"]
    title: str
    authors: list[str]
    language: str | None              # from metadata, may be wrong
    documents: list[Document]
```

### Placeholders

Inline markup inside a block (`<em>`, `<strong>`, `<a>`, `<span>`, `<sup>` footnote refs, `<br/>`, inline `<img/>`, and so on) is replaced by numbered placeholders before translation:

```
source:  He said <em>never</em> to <a href="n1.xhtml#f1"><sup>1</sup></a>…
encoded: He said ⟦1⟧never⟦/1⟧ to ⟦2⟧⟦3⟧1⟦/3⟧⟦/2⟧…
```

- The LLM is told to keep every placeholder and allowed to move them; word order changes between languages.
- On decode we check:
  - the same placeholder multiset
  - proper nesting
  - no unknown numbers

  `validate()` returns typed problems (`missing`, `duplicated`, `unknown`, `bad_nesting`, `stray_bracket`);
  `decode()` raises `PlaceholderError`, which the engine layer turns into `InvalidOutput` to trigger a retry.
- Empty elements and opaque content (skipped inline elements such as `<code>`, comments) use void
  placeholders; opaque content is restored verbatim.
- Literal `⟦` and `⟧` in the source are escaped by doubling them (`⟦⟦`, `⟧⟧`).
- `encode(decode(x)) == x` is a property-tested invariant.

### Segmentation rules (EPUB)
- **Block-level tags:** `p, h1–h6, li, dt, dd, blockquote, figcaption, caption, td, th, div, section, aside`.
  Structural containers (`body`, `ul`, `ol`, `table`, `tr`, `figure`, `nav`, `pre`, ...) and inline elements
  that contain block-level elements also separate blocks, but are not blocks themselves.
- **A block** is the deepest block-level element that directly contains non-whitespace text. When a block element mixes direct text with nested block elements, each contiguous text run becomes its own block (`kind="other"`).
- **Skipped:** `script, style, pre, code, math, svg`, any element with `translate="no"`, `epub:type="pagebreak"` and the `page-list` navigation (page numbers; E11). The skip list is configurable (`skip_tags`, plus CSS `skip_selectors`, where a bare type selector matches any namespace). A skipped element *inside* a block becomes an opaque `⟦n/⟧` placeholder.
- **Navigation:** `nav.xhtml` (EPUB 3) is segmented like any document, except that inside a `nav` the `a`/`span` label of each `li` is its own `toc_label` block (EPUB allows nothing else in a navigation `li`, so text cannot drift outside the link). `toc.ncx` `navLabel/text` entries (EPUB 2) become `toc_label` blocks; `pageList` labels are not translated.
- **Locators** are element paths of local names, e.g. `/html[1]/body[1]/section[1]/p[3]`; a text run of a mixed-content element gets a `#k` suffix (the run after its k-th block-level child).
- **Documents** of an EPUB: the XHTML spine items in reading order, then the nav document if it is not in the spine, then `toc.ncx`.
- Whitespace (XML whitespace only; NBSP is kept) is normalized for the LLM. The writer restores leading and trailing whitespace from the original.
- The writer re-segments each document it rewrites (with the same options) and only touches blocks whose translation differs from the source; documents without such blocks are copied byte for byte. It also updates `xml:lang`/`lang` on the root of rewritten documents.
- When strict XML parsing fails (HTML doctype, tag soup), the reader falls back to `lxml.html` and logs a warning; such documents are written back with the HTML serializer.

### Other formats (E08)

- **Registry:** a `BookFormatHandler` may declare `exporters` (other output formats it can be written as, e.g. DOCX → EPUB through the builder), a `converter` and `import_as` (PDF: converted to EPUB at import).
- **EPUB builder** (`formats/epub/builder.py`): writes a new EPUB 3 from a `Book` and its translations: `mimetype`, `container.xml`, `EPUB/package.opf` (a stable `urn:uuid` identifier, title, authors, language, `dcterms:modified`), `nav.xhtml` (one entry per document, named by its first heading), `style.css`, one `EPUB/text/chapter-NNNN.xhtml` per document and `EPUB/images/`. The structure comes from the block locators (element paths: lists, tables, figures, blockquotes, asides); line-range locators (TXT/MD) fall back to the block kind. Spans become XHTML (`em`, `strong`, `a` with `http(s)`/`mailto` links only, `img`, `br`, ...). An invalid translation falls back to the source and is reported.
- **DOCX** (`formats/docx.py`, python-docx): paragraphs of the body, tables (`table[t]/tr[r]/td[c]/p[i]`), content controls and quotes become blocks; a level-1 heading (or the Title style) starts a document (`main-NNNN`). Headings come from the styles (`Title`, `Heading N`, outline levels), lists from the numbering. In each paragraph the most common run formatting is the base; other runs become spans that carry their `w:rPr`, hyperlinks become `a` spans, and tabs, breaks, images, fields and bookmarks become void placeholders. The writer rebuilds the runs of changed paragraphs in place (same `w:rPr`), and sets the language on the document defaults and core properties. Headers, footers, footnotes, comments and text boxes are not translated.
- **PDF** (`formats/pdf.py`, `pdf` extra, [ADR 0007](adr/0007-pdf-import-via-docling-converted-to-epub.md)): docling converts the pages in batches of 8 (progress after each batch) in a worker thread; the export is mapped to a `Book`: running headers and footers (same text on three or more pages) and page numbers are dropped, chapters start at the title or at the top-level section headers, footnotes move to an `aside` at the end of their chapter, and pictures are kept as images with their captions. The builder writes it as `source.epub`, and the project is an EPUB project from then on (`source_sha256` is the PDF's checksum, so re-importing the PDF finds the project). Without the extra, `MissingExtraError` (an `UnsupportedBookError("install openbooktranslation[pdf]")`) is raised: API `415 missing_extra`, CLI exit code 1.

### Translation state

```
pending ──► in_progress ──► done
   ▲             │             │
   │             ▼             ▼ (user edit)
   └──────── failed          edited   (never overwritten by the pipeline)

done / failed / edited ──(requeue: user asks to retranslate)──► pending
```

The repository (`storage/repository.py`) enforces it. Batch operations are atomic: an illegal
transition raises `InvalidTransition` (listing the offending blocks) and writes nothing.

| from \ operation | `mark_in_progress` | `save_translations` | `mark_failed` | `edit_translation` | `reset_stale_in_progress` | `requeue` |
|---|---|---|---|---|---|---|
| `pending` | `in_progress` | illegal | illegal | `edited` | unchanged | unchanged |
| `in_progress` | illegal | `done` | `failed` | `edited` | `pending` | illegal |
| `done` | illegal | illegal | illegal | `edited` | unchanged | `pending` |
| `failed` | `in_progress` | illegal | illegal | `edited` | unchanged | `pending` |
| `edited` | illegal | skipped | skipped | `edited` | unchanged | `pending` |

- A job translates `pending` and `failed` blocks, so `failed → in_progress` is direct (the
  `failed → pending` arrow above is the same thing seen from the job's side).
- A manual edit is allowed from every state. *Skipped* means a pipeline result for a block the
  user edited while its chunk was in flight is dropped: the edit wins.
- `mark_in_progress` counts an attempt (`attempts + 1`); `save_translations` clears `error`.
- `requeue` is the user-driven way back (retranslating a block). It keeps the old `text` and
  `attempts` until the new translation lands and clears `error`; an `in_progress` block cannot be
  requeued (a job owns it).

## 4. Pipeline

| Stage | Optional | Input → Output | Notes |
|---|---|---|---|
| **ingest** | no | file → `Book` | Format detected by extension and magic. DRM-protected EPUBs are rejected with a clear error. A PDF is converted to EPUB first (see [Other formats](#other-formats-e08)). |
| **normalize** | no | `Book` → blocks in SQLite | Runs once, at project import. Idempotent. |
| **analyze** | yes (E07) | sample of blocks → `glossary.yaml`, style notes | Runs before a job's first translation, or on demand. The user can edit the result before translating. |
| **chunk** | no | pending blocks → `Chunk[]` | Deterministic. Packs blocks up to `chunk_tokens` without splitting a block (a single oversized block is its own chunk) and never crosses a document boundary. |
| **translate** | no | `Chunk` → translations | Uses the engine. Validates JSON and placeholders, retries up to `max_retries`, then marks blocks `failed`. |
| **review** | yes (E07) | translations → QA findings, optional LLM revision | Deterministic checks first (placeholders, length ratio, untranslated text, glossary, artifacts), then the optional LLM pass. |
| **rebuild** | no | blocks + translations → output file | `epub`, `bilingual-epub` (E07), `md`, `txt`, `docx`. Untranslated blocks keep the source text and are reported. EPUB outputs then go through the e-reader pass (E11, `output.ereader`). |

### Chunk context

Each translate request carries:
- the system prompt: role, source and target language, style prompt, glossary entries relevant to the chunk
- the previous `context.previous_blocks` source/translation pairs, for continuity
- the style notes of the analyze stage (E07), when there are any
- the chunk itself, as JSON

### Translate request and response contract

```json
// user content (chunk)
{"blocks": [{"id": "0003-00012", "text": "He said ⟦1⟧never⟦/1⟧ …"}, ...]}
// expected model output (JSON only)
{"translations": [{"id": "0003-00012", "text": "Ele disse ⟦1⟧nunca⟦/1⟧ …"}, ...]}
```

The output is validated with pydantic:
- the set of ids must match the request exactly
- every text must pass placeholder validation

If the engine supports structured output (JSON schema), use it; otherwise parse and validate the JSON.

### Pipeline config (`pipeline.yaml`)

```yaml
version: 1
source_language: auto          # or BCP-47, e.g. en
target_language: pt-BR
engine:
  id: claude-subscription      # claude-subscription | anthropic-api | fake | (later) codex-cli | gemini-cli | ollama
  model: claude-opus-5-5
  effort: medium               # low | medium | high (mapped per engine; ignored if unsupported)
  concurrency: 1               # parallel chunk requests; keep 1–2 for subscriptions
stages:
  analyze:
    enabled: false
    sample_tokens: 600         # opening of each chapter sent to the analysis
    max_total_tokens: 24000    # cap over the whole book
    style_notes: ""            # written by the analysis (editable); sent with every translate request
  translate:
    chunk_tokens: 2000
    max_retries: 2
    context: { previous_blocks: 3 }
    style_prompt: ""           # free text, e.g. "keep archaic tone; translate idioms naturally"
  review:
    enabled: false             # deterministic QA checks after each job
    llm_pass: false            # then ask the engine to correct flagged blocks
    llm_scope: findings        # findings | all
    length_ratio: { min: 0.5, max: 2.0, pairs: {} }   # pairs: {"en:ja": {min, max}}
    min_detect_chars: 40       # no language detection below this length
output:
  format: epub                 # epub | bilingual-epub | md | txt | docx
  bilingual: { headings: both, css: null }  # headings: both | translation; css replaces the default
  ereader:                     # (E11) EPUB exports for Kindle and Kobo
    enabled: true
    page_numbers: synthetic    # synthetic | off
    chars_per_page: 1850       # 500–10 000
    normalize_cover: true      # re-encode covers e-readers may not show
    upgrade_epub2: true        # EPUB 2 → EPUB 3, so the page list works
segmentation:
  skip_selectors: []           # extra CSS selectors to skip
```

**Presets:**
- `fast`: effort `low`; analyze and review off.
- `quality`: effort `high`; analyze on, review on with the LLM pass.

Presets are copied into the project's `pipeline.yaml` and edited there. `PipelineConfig` (`pipeline/config.py`) types every section and rejects unknown keys, naming the allowed keys and the closest match (`stages.translate.chunk_token: unknown key; ... (did you mean 'chunk_tokens'?)`). Other checks: `version` is 1; languages have a BCP 47 shape (`source_language` may be `auto`); `engine.id` is a registered engine; `engine.concurrency` is 1–16; `chunk_tokens` is 1–200 000; `max_retries` is 0–10; `context.previous_blocks` is 0–50; `style_prompt` is at most 10 000 characters. `pipeline_json_schema()` exports the JSON schema for the UI. `save_config` rewrites the file from the model and keeps only its leading comment block.

- **Output format** must match the source (`epub` → `epub` or `bilingual-epub`, `md` → `md`, `txt` → `txt`), except that a DOCX book can also be written as EPUB (`docx` → `docx`, `epub`). A PDF is stored as EPUB, so its outputs are the EPUB ones, `bilingual-epub` included. At import, a preset's `epub` is switched to the source's own format for TXT, Markdown and DOCX books.
- **`segmentation.skip_selectors`** are applied when the book is imported (segmentation happens once; the stored `FormatOptions` are reused at export). Changing them later has no effect until a re-import; export logs a warning when they differ.

### Chunking, prompts and the translate stage
- `make_chunks(blocks, chunk_tokens)` packs the pending and failed blocks greedily, in reading order, using the estimated `Block.tokens`.
- `build_context()` takes the last `previous_blocks` `done` or `edited` blocks of the same document before the chunk (`Repository.translated_before`).
- `prompts/translate.j2` renders the system prompt: role; source and target language; the style prompt; the glossary entries whose term occurs in the chunk (case-insensitive, whole words for spaced scripts, placeholders ignored); the placeholder rules; the output contract. Rendered prompts stay under 64 KiB (the `claude` CLI receives the system prompt as one command-line argument, capped at 128 KiB on Linux); glossary entries that do not fit are dropped from the end, with a warning.
- **Per chunk:** `mark_in_progress` (blocks edited since the chunk was planned are skipped) → `engine.translate` → every translation is checked against the block's stored spans (`placeholders.parse`; a `PlaceholderError` becomes `InvalidOutput(placeholders)`) → `save_translations` + `record_usage`.
- **`InvalidOutput`:** the chunk is retried up to `max_retries` times; then it is split in half once and each half gets one attempt; what still fails is marked `failed`. A single-block chunk is not split.
- **Other `EngineError`s** (`EngineUnavailable`, `ContentRefused`, ...) mark the chunk's blocks `failed` at once and the job goes on. `RateLimited` and `AuthRequired` stop the dispatch of new chunks; the in-flight chunks finish, then the job pauses.
- `engine.concurrency` workers pull chunks in reading order. A failed block is retried by the next job (or resume).

### Quality stages (E07)
- **Analyze** (`stages/analyze.py`, `prompts/analyze.j2`): `sample_blocks` takes every heading plus the opening blocks of each chapter, up to `min(sample_tokens, max_total_tokens / chapters)` tokens per chapter (the first block always). One `engine.complete_json` call returns `{terms: [{term, translation, note, kind: name|place|term}], style_notes}` (at most 150 terms; the known glossary terms are sent so they are not proposed again). `merge_glossary` appends new terms (case-insensitive) with `source: analyze` and never overwrites an entry; the style notes go to `stages.analyze.style_notes` and into the translate prompt. `project.analyzed_at` records the run. A job runs the analysis first when `analyze.enabled` and the project was never analyzed; a failed analysis (`stage.failed`) does not stop the job, except `RateLimited`/`AuthRequired`, which pause it as usual. `obt analyze` and `POST .../analyze` run it on demand.
- **QA checks** (`qa/`, pure functions over `QAInput` + `QAContext`): `placeholders` (re-validation, error), `length_ratio` (plain-text length ratio outside the bounds for the language pair: `length_ratio.pairs["src:tgt"]`, then primary subtags, then built-in bounds for Chinese, Japanese and Korean, then the default; sources under 20 characters are skipped; warning), `untranslated` (text identical to the source, or detected as the source language with ≥ 0.75 confidence by lingua; detection is skipped below `min_detect_chars`, when the source language is `auto` and unknown, when both languages share a primary subtag, or when the optional `qa` extra is missing; warning), `glossary` (a relevant term's rendering is missing from the translation; warning), `artifacts` (JSON, code fences, markup tags or block ids that are not in the source; error). Findings replace the earlier findings of the blocks checked (`qa_findings`). A manual edit or a retranslation deletes the block's findings and, with `review.enabled`, checks the block again.
- **Findings for readers (E12):** each check writes one or two sentences for a reader ("“fox” should be translated as “raposa”.", "The translation is much shorter than the original (38%).") and the facts behind them in `data`: `glossary` {`term`, `rendering`}; `length_ratio` {`ratio`, `min`, `max`}; `placeholders` {`missing`, `extra`: lists of placeholders, one entry per extra occurrence}; `untranslated` {`detected_language`, `confidence`} (`detected_language: null` when the text is identical to the original); `artifacts` {`match`: the first matched text, at most 80 characters}. Findings stored before E12 keep their message and have empty data.
- **Dismissals (E12):** the user can mark a finding as fine (`qa_dismissals`: `block_id`, `check`, the SHA-256 of the translation it applies to, `created_at`). It holds while the translation is unchanged: a QA re-run keeps it, and an edit, a new translation or an LLM revision deletes it (and the hash check covers any other change). Dismissed findings stay on the block with `dismissed: true`, and are left out of finding summaries, finding lists, the blocks' `check` filter, the QA run counts (`QAOut`, `stage.completed`) and the LLM review pass, unless `include_dismissed` asks for them.
- **LLM review** (`stages/review.py`, `prompts/review.j2`): after the checks, with `llm_pass`, the `done` blocks with findings the user did not dismiss (or all `done` blocks with `llm_scope: all`) are sent in chunks of `chunk_tokens / 2` with their source, translation and the messages of those findings. The answer uses the translate output contract; a correction is applied only when its placeholders validate, the block is still `done` and its text has not changed meanwhile (`revise_translations`), so `edited` blocks are never touched. Applied corrections are stored in `revisions` (old and new text, job, engine, model) and emitted as `chunk.revised`; the revised blocks are checked again. `InvalidOutput` discards the chunk; other engine errors skip it; `RateLimited`/`AuthRequired` pause the job, and the resumed job skips the blocks it already revised.
- **E-reader pass** (E11, `formats/epub/ereader.py`, [ADR 0008](adr/0008-ereader-optimization-pass.md)): every EPUB export (`epub`, `bilingual-epub`, DOCX → `epub`) is rewritten for Kindle (Send to Kindle) and Kobo unless `output.ereader.enabled` is off. It works on the archive the writer produced; what it adds uses `obt-` ids and file names, and running it twice gives the same book.
  - **Hygiene:** XML declaration with the encoding on every XHTML document; the book's language on every root (bilingual books keep their documents' languages); `dcterms:modified`; a stable identifier of its own (uuid5 of the original identifier, language and variant; the original goes to `dc:source` with id `obt-source`; the NCX `dtb:uid` follows); `img` without `src` removed; links to a `body` id point to the file.
  - **EPUB 2 → 3** (`upgrade_epub2`): `opf:role`/`opf:file-as` become `meta refines`, other `opf:` attributes are dropped, documents get `<!DOCTYPE html>` and `<a name>` becomes `id`; `obt-nav.xhtml` is built from the NCX (or the spine), which is kept.
  - **Navigation:** an EPUB 3 book without NCX gets `obt-toc.ncx` (from the nav `toc`); landmarks and the OPF `guide` get `cover` and the start of the text (the first linear document that is not cover, nav or front matter), labelled with text from the book. `svg`/`mathml` manifest properties follow the content.
  - **Cover** (`formats/epub/cover.py`): the user's image (`cover.jpg`/`cover.png` in the project, set with `obt export --cover` or `PUT .../cover`) or the book's (`cover-image` property, `<meta name="cover">`, guide/landmarks cover page, image-only first page, an image named "cover"). It is re-encoded with Pillow only when needed (not JPEG/PNG, CMYK or palette, progressive, EXIF, over 1600×2560) as a baseline RGB JPEG; marked with `cover-image` and `<meta name="cover">`; shown by an SVG-wrapped page (`viewBox` = image size, `xMidYMid meet`) that replaces an image-only cover page or is added first in the spine (`obt-cover.xhtml`). SVG covers are kept with a warning.
  - **Page numbers** (`page_numbers: synthetic`): page breaks from the source lose their semantics (ids kept). Each linear spine document starts a page, and a new page starts at the first block after every `chars_per_page` characters. Markers (`<span epub:type="pagebreak" role="doc-pagebreak" id="obt-page-N" aria-label="N">`) go between blocks (inside the block in lists, tables and XHTML 1.1 non-flow containers), so re-imported exports segment like their source. A hidden nav `page-list` and an NCX `pageList` list the pages with numeric labels; NCX `playOrder` is renumbered in reading order.
- **Bilingual EPUB** (`formats/epub/bilingual.py`): each translated block element (`p`, `div`, `blockquote`, ...) is followed by a clone holding the translation (`class="obt-translation"`, `lang`/`xml:lang` for the target, ids removed); list items, table cells and mixed runs get an inline `<span class="obt-translation obt-block">` instead. Headings, nav labels and NCX labels become "Original / Translation" (`headings: both`) or the translation only. A stylesheet (`obt-bilingual.css`, or `output.bilingual.css`) is added to the manifest and linked from every modified document, and the target language is added as a second `dc:language`. Untranslated blocks are left alone.

### Jobs, events and resilience
- A **job** runs the pipeline over every block that is `pending` or `failed`. Blocks that are `done` or `edited` are never resent.
- Re-running after a crash is safe. Blocks left `in_progress` by a dead process are reset to `pending` at startup.
- **On `RateLimited(retry_after)`:**
  1. the job goes to `paused` with `reason="rate_limited"` and `resume_after`
  2. the UI shows a banner
  3. auto-resume is optional
- **On `AuthRequired`:** the job pauses and the UI tells the user to run `claude` and `/login`. We never automate login.
- **Cancel:** finish the in-flight request, then stop. Completed work is kept.
- **One running job per project** (`JobAlreadyRunning`). The job row's `config` column holds a `JobSpec`: the pipeline configuration the job started with and its `scope` (document indexes, or `null` for the whole book). Resume keeps the scope and uses the current `pipeline.yaml`, so a fix (another engine, a new model) applies.
- **Pause reasons:** `user`, `rate_limited` (with `resume_after = now + retry_after` when the engine reports it; auto-resume is a `JobManager(auto_resume=True)` option), `auth_required`. On pause, the blocks of the interrupted chunk go back to `pending`.
- **Retranslate** (`JobManager.retranslate(project, block_ids, force=, timeout=, notes=, model=)`): a one-chunk job over the given blocks (the job's `config` holds `blocks`). `notes` (block id → reviewer guidance, E12) go into those blocks' `BlockIn.note` and are never stored; `model` replaces the engine's model for this job only (the job's snapshot records it, `pipeline.yaml` is unchanged). It requeues them, runs the translate stage once and returns a `RetranslateOutcome` (job row, done/failed ids, engine error). Edited blocks need `force` (`BlockEditedError` otherwise). It never pauses: `RateLimited`/`AuthRequired` fail the job, put the blocks back to `pending` and are re-raised; a timeout fails the job the same way (`RetranslateTimeout`).
- **Project lock:** while a job runs (and during recovery, retranslation and cancelling a paused job) the `JobManager` holds `<project>/.lock` (`fcntl.flock`; `msvcrt` on Windows). Another process (e.g. `obt translate` next to `obt serve`) gets `ProjectLockedError` instead of treating the live job as stale; read-only callers skip recovery (`ensure_recovered()` returns `False`). Deleting a project also takes the lock.
- **Recovery** runs the first time a `JobManager` touches a project: `reset_stale_in_progress()`, then `interrupt_running_jobs()` marks jobs left `running` as `interrupted`. A cancelled job task (process shutdown) cleans up nothing, so shutdown and crash take the same recovery path.
- **Quality stages in a job:** `analyze` (above) runs before the first chunk; `review` runs after a job whose translation completed (not after a pause or cancel), when `review.enabled`.
- **Completed with failures:** a job whose chunks all ran is `completed` even if some blocks `failed`; the counts are in the `job.completed` event. `failed` is for unexpected errors (a bug, a storage error); the error is stored in `jobs.reason`.
- **Events** go on an in-process `EventBus`, and SSE streams them to the UI:
  - `job.started`, `job.progress {done, total}`, `chunk.completed {block_ids, tokens, usage, model}` (`tokens`: the chunk's estimated source tokens, E12, for a time-left estimate), `chunk.failed {block_ids, error}`
  - `job.paused {reason, resume_after}`, `job.resumed`, `job.completed`, `job.failed`, `job.cancelled`
  - E07: `stage.started {stage, llm_pass?}`, `stage.completed {stage, ...}` (analyze: `added`, `proposed`; review: `checked`, `findings`, `flagged`, `sent`, `revised`, `discarded`), `stage.failed {stage, error, kind}`, `chunk.revised {block_ids}` (a progress event)
  - every event has `seq` (bus-wide order), `type`, `project` (slug), `job_id`, `at` and `data`. `job.started`, `job.progress`, `job.paused` and the terminal events carry `{done, failed, pending, total}` for the job's scope (`done` counts edited blocks); `chunk.failed` also carries `kind` (the error class); `job.paused` carries `message`/`hint` when the engine gave them.
  - each subscriber has a bounded queue (default 256). A slow subscriber loses the oldest *progress* events (`job.progress`, `chunk.completed`, `chunk.failed`) first; lifecycle events (`job.started`, `job.paused`, `job.resumed`, `job.completed`, `job.failed`, `job.cancelled`) are never dropped.

### CLI (headless use)
- `obt translate FILE --to LANG [--engine ID] [--model M] [--preset fast|quality] [--format epub|bilingual-epub|md|txt] [--out PATH]`
  - reuses the most recent project with the same source contents (SHA-256) and target language; otherwise imports a new one. `--engine`/`--model` are saved into `pipeline.yaml`; `--preset` only applies to new projects. Without them, new projects take the app settings (E12): `default_target_language` (without it `--to` is required), `default_preset` (else `fast`), `default_engine`/`default_model` and `pipeline_defaults`, applied over the preset.
  - runs the job (resuming a paused one) with a progress bar on stderr, then exports.
  - exit codes: `0` done (failed blocks are listed with a resume hint), `75` (`EX_TEMPFAIL`) paused on a usage/rate limit (the resume time is printed), `77` (`EX_NOPERM`) the engine needs a login, `1` job failed, `2` usage error, `130` interrupted.
  - `obt translate --resume SLUG` continues a project (its paused job, or a new job over the pending and failed blocks).
- `obt projects list|show SLUG|delete SLUG [--yes]`, `obt export SLUG [--format] [--out] [--cover IMAGE | --no-cover]`.
- `obt analyze SLUG` runs the analyze stage and lists the new glossary entries and the style notes; `obt qa SLUG [--limit N]` runs the QA checks and lists the findings (exit codes as for `translate`: 75, 77, 1).
- `obt doctor [--engine ID]` runs `health()` on every engine (the `claude-subscription` and `gemini-cli` probes send one tiny request; `codex-cli` runs `codex login status`; `ollama` lists the installed models). For `anthropic-api` it also prints where the credentials come from (never the key).
- `obt engines key set [ENGINE] [--stdin]` saves an API key in the OS keychain (E12, [ADR 0010](adr/0010-api-key-in-os-keychain.md)); the key is read from a hidden prompt (`getpass`) or, with `--stdin`, from standard input, never from an argument. `obt engines key remove [ENGINE]` and `obt engines key status [ENGINE]` mirror the API. `ENGINE` defaults to `anthropic-api`, the only engine with a key; others are usage errors (exit 2), as is a malformed key; no keychain or a keychain failure exits 1.
- The `fake` engine runs in `prefix` mode with `"[<target>] "` when built by the job manager, so demos show visibly changed text.

## 5. Engines

```python
class TranslationRequest(BaseModel):
    system: str                      # rendered system prompt
    context: list[tuple[str, str]]   # previous (source, translation) pairs
    blocks: list[BlockIn]            # id + text; ids unique, at least one block
    model: str
    effort: Literal["low", "medium", "high"] | None

class TranslationResult(BaseModel):
    translations: dict[str, str]     # block id → text (already validated)
    usage: Usage | None              # input/output/cache-read/cache-write tokens (+ cost when reported); None if not reported
    model: str | None                # the model that actually served the call, when known

class Engine(Protocol):
    id: ClassVar[str]
    capabilities: ClassVar[EngineCapabilities]   # structured_output, reports_usage, supports_effort, subscription_based
    async def health(self) -> EngineHealth: ...  # status ok | not_installed | auth_required | error, + message, hint
    async def translate(self, req: TranslationRequest) -> TranslationResult: ...
    async def complete_json[M: BaseModel](self, system: str, user: str, schema: type[M], *,
                                          model: str | None = None, effort: Effort | None = None) -> M: ...  # analyze/review stages
```

- Errors (`engines/errors.py`): `RateLimited(retry_after: float | None)`, `AuthRequired(hint)`, `EngineUnavailable`, `InvalidOutput(reason, details)`, `ContentRefused(category)` (a `refusal` stop reason) and the base `EngineError`.
- **Output contract.** `render_user_message()` (`engines/base.py`) sends a fixed output instruction plus the chunk as JSON (`{"context": [...], "blocks": [...]}`), then, for a block with a reviewer note (`BlockIn.note`, at most 2000 characters, E12), a "Reviewer guidance for block <id>" paragraph. `parse_translation_output()` (`engines/output.py`) decodes the answer (a fenced code block is tolerated), checks the id set (duplicate, missing, extra) and placeholders, and raises `InvalidOutput` with a precise reason; it never returns a partial result. Placeholder checks delegate to E01's `placeholders.validate` (the expected placeholders are read from the source text); the pipeline re-checks each translation against the block's stored spans before saving it.
- **Registry** (`engines/registry.py`): engine id → factory, display name, `subscription_based`, a setup hint for the UI, capabilities, and `cli_name` (the vendor command of `claude-subscription`, `codex-cli` and `gemini-cli`). Factories import their SDK lazily. An unknown id raises `UnknownEngineError`.
- **Finding the tools** (`engines/locate.py`, E15-1, [ADR 0012](adr/0012-guided-engine-setup.md)): an app started from the macOS Finder, a Linux menu or a Windows shortcut gets a minimal `PATH`, so the CLI engines do not rely on `shutil.which` alone.
  - `find_cli(name, override, *, which, platform, home, env, root)` returns `LocatedTool(path, source)` or `None`. It looks at, in order: the engine's `cli_path` setting (`settings`; an executable file or a folder holding `name`; one that is neither is skipped), `which` (`path`), then the standard install folders of `standard_dirs()` (`standard`):
    - Linux and macOS: `~/.local/bin`, `~/.claude/local` (the Claude CLI's legacy binary folder), npm's global prefix (`npm_config_prefix`, then `~/.npm-global/bin`), `~/.volta/bin`, the newest nvm Node.js (`$NVM_DIR` or `~/.nvm`), Homebrew (`/opt/homebrew/bin` on macOS, `/home/linuxbrew/.linuxbrew/bin` on Linux), `/usr/local/bin`, `/snap/bin` (Linux), `/usr/bin`, and on macOS the Ollama app bundle.
    - Windows: `npm_config_prefix`, `%APPDATA%\npm`, `%USERPROFILE%\.local\bin`, `%LOCALAPPDATA%\Microsoft\WinGet\Links`, `%LOCALAPPDATA%\Programs\Ollama`, `%NVM_SYMLINK%`, `%ProgramFiles%\nodejs`; each `PATHEXT` extension is tried (`.exe`, `.cmd`, ...), never the extensionless npm shell script.
  - Only the existence of an executable file is checked (`stat`, plus the execute bit outside Windows). Nothing in a tool's configuration or credential folders is opened or listed; in `~/.claude/local` only the `claude` executable's own path is checked.
  - `child_env(tool_path, *, env, ...)` copies the environment and puts the tool's folder and the folder of `node` (found the same way) first on `PATH` when they are not on it, since npm-installed CLIs are `#!/usr/bin/env node` scripts. `codex-cli` and `gemini-cli` run with it; `claude-subscription` passes that `PATH` to the SDK in `env`.
  - Each CLI engine takes `cli_path=` (and still `which=`, for tests) and has `locate()`. `pipeline/jobs.py::settings_engine_factory` passes `engines.<id>.cli_path` from the settings to `default_engine_factory`; the server's health checks do the same, and changing the setting drops the engine's cached health. `obt doctor` prints each tool's path and where it was found (`settings`, `PATH`, `standard location`).
- **Guided setup** (`engines/install/`, E15-2 to E15-5, [ADR 0012](adr/0012-guided-engine-setup.md)):
  - **Recipes** (`recipes.py`): `InstallRecipe` (pydantic, frozen) = `id` (`<engine>.<os>.<method>`), `engine_id` (or `node` for the Node.js prerequisite), `tool`, `vendor`, `os` (`linux`, `macos`, `windows`), `method` (`script`, `winget`, `brew`, `npm`), `argv`, `documented_command`, `requires`, `mode` (`background` or `terminal`), `source_url`, `note`. `RECIPES` lists them per engine, most preferred first; `PREREQUISITES` maps `npm` to the Node.js recipes. Only commands from the vendors' own documentation, checked on 2026-12-05 (`CHECKED_ON`; the sources are in the module docstring):

    | Engine | macOS | Linux | Windows |
    |---|---|---|---|
    | `claude-subscription` | `curl -fsSL https://claude.ai/install.sh \| bash`; `brew install --cask claude-code` | the same script | `irm https://claude.ai/install.ps1 \| iex`; `winget install Anthropic.ClaudeCode` (terminal) |
    | `codex-cli` | `curl -fsSL https://chatgpt.com/codex/install.sh \| sh`; `brew install --cask codex`; `npm install -g @openai/codex` | the script; npm | `irm https://chatgpt.com/codex/install.ps1 \| iex` (with `-ExecutionPolicy ByPass`); npm |
    | `gemini-cli` | `npm install -g @google/gemini-cli` (Node.js first: `brew install node`) | npm (Node.js from [nodejs.org](https://nodejs.org/en/download), by hand) | npm (Node.js first: `winget install OpenJS.NodeJS.LTS`, terminal) |
    | `ollama` | `curl -fsSL https://ollama.com/install.sh \| sh` (terminal: may ask for a password) | the same script (terminal: `sudo`) | `irm https://ollama.com/install.ps1 \| iex` (silent, per user) |

    One-liners run exactly as documented through `bash -c` or `powershell -NoProfile -Command`; package managers run as plain argument lists. `winget` recipes are `terminal` mode (it may ask to accept its source agreements). Not used: the Homebrew `gemini-cli` formula (deprecated, disabled on 2026-12-18), WinGet packages for Codex and Ollama, and Homebrew for Ollama (none of them is in that vendor's documentation).
  - **Plan** (`plan.py`): `plan_install(engine_id, platform, which)` is pure. It returns `InstallPlan(status="recipe", recipe)` for the first recipe whose `requires` all exist; a prerequisite's recipe with `next_recipe` = the engine's (Node.js before an npm CLI; plan again afterwards); `manual` with the documentation URL (the prerequisite's when only it is missing) and what is missing; `not_needed` for engines without a tool (`anthropic-api`, `fake`). `tool_which()` checks requirements with `locate.find_cli`, as the runner resolves them.
  - **Runner** (`runner.py`): `InstallRunner` runs a `background` recipe with `argv[0]` located and `child_env`, stdin closed (a prompt fails instead of hanging), stdout and stderr merged, in its own process group, never elevated. One install at a time for the whole app (`InstallRunning`); cancel and the 15-minute timeout kill the group (`killpg`, or `taskkill /F /T` on Windows); a normal exit leaves services the installer started alone. Output lines (escape codes and `\r` redraws removed, at most 2000 characters) and one `finished` event (`succeeded`, `failed` with the exit code, `cancelled`, `timed_out`; `tool_path` = where the tool is found afterwards) go to a `TaskLog` (`log.py`: numbered, bounded to 5000 events, followed by any number of SSE streams). The `on_finished` hook drops the engine's cached health and locates the tool again.
  - **Terminal** (`terminal.py`): `open_terminal(argv, *, platform, which, env, spawn)` starts a window and lets go, with the launcher's stdin, stdout and stderr on the null device: Windows Terminal (`wt new-tab cmd /k ...`), else `cmd /c start "" cmd /k ...`; macOS `osascript` telling Terminal.app to `do script`; Linux the first of `x-terminal-emulator -e`, `ptyxis --new-window --`, `gnome-terminal --`, `konsole -e`, `xfce4-terminal -x`, `kgx --`, `xterm -e`, running `sh -c` so that the window waits for Enter. No display or no terminal: `opened=False` with the command to copy. Used for the sign-in (`signin.py`: `claude`, where the user types `/login`; `codex login`; `gemini`) and for `terminal` recipes.
  - **Ollama models**: `OllamaEngine.pull_model(name)` streams `POST /api/pull` (`PullProgress`: `status`, `digest`, `total`, `completed`); an `error` line or a non-200 answer raises `EngineError`, Ollama unreachable or silent for 10 minutes raises `EngineUnavailable`. `RECOMMENDED_MODEL = "gemma3:4b"` (about 3.4 GB). The engine still never runs the `ollama` binary.
  - **CLI**: `obt engines install <id> [--yes]` prints the command, its vendor and source, asks, and runs it in the current terminal (where `sudo` prompts work); `obt engines login <id> [--open]` prints the sign-in command or opens it in a terminal window; `obt doctor` prints the suggested recipe under each engine that is `not_installed`.
- **Model lists** (`engines/models.py`, E12): `engine_models(info)` gives `{engine, models: [{id, display_name, default}], unavailable_reason}`. The Claude engines, `codex-cli` (`default` only: the CLI's own model) and `gemini-cli` (`auto`, `pro`, `flash`, `flash-lite`) have static lists with exactly one default; `ollama` lists the installed models (`GET /api/tags`, its `default_model` marked), or none with `unavailable_reason` when the server is unreachable.
- Every engine must pass the shared **contract test suite** (`tests/contract/`).

### `claude-subscription` (MVP)
- Uses the official **`claude-agent-sdk`** for Python (`query()`). The SDK runs the user's installed `claude` binary under the user's own login. We pass `cli_path` = the `claude` found by `engines/locate.py` (setting, `PATH`, standard folders), rather than the CLI copy bundled in the SDK wheel.
- **Configured as a pure text-completion call** (`ClaudeAgentOptions`, claude-agent-sdk 0.2.x):
  - `tools=[]` (no built-in tools), `allowed_tools=[]`, `permission_mode="dontAsk"`, `max_turns=1`
  - `system_prompt=<our prompt>`, `model`, `effort`
  - `cwd=<fresh temporary directory>`, removed after the call
  - `setting_sources=[]` (no user, project or local settings), `skills=[]`, `plugins=[]`, `mcp_servers={}` + `strict_mcp_config=True`
  - `verbatim_prompts=True` (no `@path` expansion of book text)
  - `env`: `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` (these only switch features off), plus `PATH` from `child_env`
  - `extra_args`: `--no-session-persistence` (no transcripts of book text on disk), `--disable-slash-commands`
  - `client_app="openbooktranslation/<version>"`
- No structured output: the answer is parsed and validated with `parse_translation_output()`.
- `health()`: `claude` not found (setting, `PATH`, standard folders) → `not_installed` with a setup hint; otherwise a minimal probe (`claude-haiku-5-5`, effort `low`). An auth failure → `auth_required` with the hint "run `claude`, then `/login`". It **never reads credential files** or token environment variables.
- **Error mapping:** a `RateLimitEvent` with status `rejected`, `AssistantMessage.error == "rate_limit"`, `api_error_status == 429` or usage-limit text → `RateLimited` (`retry_after` from `resets_at`, or from `usage limit reached|<epoch>`); `authentication_failed`, 401/403 or login text → `AuthRequired`; `server_error`, 5xx, `ProcessError`, `CLINotFoundError`, `CLIConnectionError` → `EngineUnavailable`; bad output → `InvalidOutput`.
- Usage comes from `ResultMessage.usage` and `total_cost_usd`.
- Concurrency is bounded by a semaphore (default 1). Cancellation closes the SDK's message stream, which terminates the CLI process.
- Legal constraints: [ADR 0002](adr/0002-llm-engines-via-user-owned-cli-no-credentials.md).

### `anthropic-api` (MVP)
- Uses the official `anthropic` SDK; the client is built lazily. **Credentials** (E12, `engines/credentials.py`, [ADR 0010](adr/0010-api-key-in-os-keychain.md)):
  1. `ANTHROPIC_API_KEY` in the environment wins: `AsyncAnthropic()` with **zero arguments**. Only the variable's presence is checked; its value is never read by our code.
  2. else a key the user saved in the OS keychain (`keyring`, service `openbooktranslation`, username `anthropic-api`): `AsyncAnthropic(api_key=...)`.
  3. else zero arguments again, so the SDK's own resolution applies (`ANTHROPIC_AUTH_TOKEN`, an `ant auth login` profile, ...).
  - Only keychains that encrypt secrets are used: macOS Keychain, Windows Credential Locker, Secret Service, KWallet, libsecret. Any other backend (`keyrings.alt` files, `fail`, `null`, a chainer without one of those) means "no keychain" and saving is refused; a chainer is used through its first secure backend directly. A key is 20 to 400 printable ASCII characters without spaces.
  - Saving or removing a key bumps a counter: an engine rebuilds its client on its next call, and the server forgets the cached health of the engine.
  - The key is never logged, never put in an exception message (keychain errors carry only the exception class name), never returned (the status gives its last four characters), never written to `settings.yaml`, a project or the logs.
- Requests go through `client.beta.messages.stream(...)` + `get_final_message()`:
  - `system=[{"type": "text", "text": ..., "cache_control": {"type": "ephemeral"}}]` (the system prompt carries the glossary)
  - `output_config={"format": {"type": "json_schema", "schema": ...}, "effort": ...}`; `complete_json` passes its schema through `anthropic.transform_schema`
  - `max_tokens=64000`; model default `claude-opus-5-5`; thinking is left at the model default (adaptive)
  - for models that support it, the server-side refusal fallback: `betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"` (can be turned off with `refusal_fallback=False`). `TranslationResult.model` reports the model that served the call.
- **Error mapping:** `RateLimitError` → `RateLimited` (`retry-after` header, seconds or HTTP date); `AuthenticationError`, `PermissionDeniedError`, `CredentialsError` → `AuthRequired`; `InternalServerError` (5xx, 529) and `APIConnectionError` → `EngineUnavailable`; other API errors → `EngineError`. `stop_reason == "refusal"` → `ContentRefused` with `stop_details.category`; `max_tokens` → `InvalidOutput(truncated)`.
- `health()` uses `client.models.retrieve(default_model)`, which checks credentials and the model without spending tokens.
- Usage includes cache reads and cache writes.

### `fake`
- **Modes:**
  - `identity`: returns the source unchanged
  - `prefix`: returns `"[xx] " + source`
  - `scripted`: returns a queue of responses or errors
  - `fail`: always fails with a given error
- Used by tests, the e2e suite and UI development.

### CLI engines: the subprocess helper (E09)
- `engines/subprocess_cli.py`: `run_cli(args, *, stdin, timeout, cwd, env, on_line)` spawns the vendor tool with an argument list (never a shell), writes the prompt to stdin, streams stdout lines (JSONL), keeps the tail of stderr, and kills the whole process group (`start_new_session`) on timeout (`CliTimeout`) or cancellation. On Windows the child gets `CREATE_NEW_PROCESS_GROUP` and its process tree is killed with `taskkill /T /F` (npm installs the tools as `.cmd` shims, so `cmd.exe` → `node.exe`). An executable that cannot be started (missing, not executable, not a program) raises `CliNotFound`. Both are `EngineUnavailable`. Without `cwd`, each run gets a fresh temporary directory.
- A non-zero exit is returned (`CliResult.returncode`, `stderr`); each engine maps it, using its JSONL error events first.
- Shared helpers: `json_events()` (JSON lines only) and `retry_after_from_text()` (`try again in 2 hours 5 minutes`, `retry in 30.5s`, `reset after 1h2m3s`, `"retryDelay": "34s"`).
- **Models:** `pipeline.yaml` defaults to a Claude model id. `vendor_model()` (`engines/base.py`) makes the non-Claude engines treat a `claude-*` id, `default` or `auto` as "the tool's own default" (no `--model` flag; Ollama falls back to its `default_model` option, else fails the chunk with a hint).

### `codex-cli` (E09)
- Runs `codex exec --json --color never --sandbox read-only --skip-git-repo-check --ephemeral --ignore-user-config --ignore-rules --cd <empty temp dir> -c web_search="disabled" -c history.persistence="none" -c project_doc_max_bytes=0 -c analytics.enabled=false -c check_for_update_on_startup=false [-c model_reasoning_effort=...] [--model M] [--output-schema <file>] -`.
  - the prompt (our system prompt in `<instructions>`, then the user message) goes through stdin
  - `translate` passes `TRANSLATION_OUTPUT_SCHEMA` as `--output-schema` (structured output); `complete_json` does not (OpenAI's strict schemas reject many pydantic schemas) and parses the answer instead
- Events: the last `item.completed` with an `agent_message` item is the answer; `turn.completed.usage` gives `input_tokens` (minus `cached_input_tokens`, which become cache reads) and `output_tokens`; `turn.failed`/`error` carry failures. A completed turn with an answer wins over transient `error` events (reconnects).
- **Error mapping:** usage-limit/429/quota text → `RateLimited` (`retry_after` from "try again in …"); 401, "log in again", token refresh failures → `AuthRequired` ("run `codex login`"); unknown CLI arguments → `EngineUnavailable` with an update hint; unsupported model → `EngineError`; 5xx, disconnects, crashes without events → `EngineUnavailable`.
- `health()`: `codex` found (`engines/locate.py`), then `codex login status` (exit 0 = signed in). Only the exit status is used; the CLI reads its own credentials, we never open `~/.codex`.
- Concurrency semaphore (default 1); per-call timeout 900 s.

### `gemini-cli` (E09)
- Runs `gemini --output-format stream-json --approval-mode default --extensions none --allowed-mcp-server-names obt-no-mcp-servers [--model M] --prompt "Follow the instructions above."` with the user message on stdin (the CLI appends `--prompt` to it), in an empty temporary directory that holds:
  - `system.md`, our system prompt, selected with `GEMINI_SYSTEM_MD` (a full replacement of the CLI's built-in system prompt)
  - `.gemini/settings.json` (workspace settings, trusted for the run with `GEMINI_CLI_TRUST_WORKSPACE=true`): `tools.core: []` (no built-in tools) plus `tools.exclude` for shell/write/web tools, no `GEMINI.md` context files, skills off, usage statistics and telemetry off, checkpointing off
  - `GEMINI_TELEMETRY_ENABLED=false`, `NO_COLOR=1` in the environment
- Events: assistant `message` deltas are concatenated; `init.model` is the serving model; the final `result` event decides success and carries `stats` (`input` = fresh input tokens, `cached` = cache reads, `output_tokens`). `error` events are non-fatal.
- **Error mapping:** 429/`RESOURCE_EXHAUSTED`/quota text → `RateLimited` (`retry_after` from "retry in 30s" / "reset after 1h2m3s"); exit status 41 or auth text (no auth method, 401/403, invalid key) → `AuthRequired`; unknown arguments → `EngineUnavailable` with an update hint; unknown model → `EngineError`; 5xx, overloaded, crashes without a `result` → `EngineUnavailable`.
- `health()`: `gemini` found (`engines/locate.py`), then a tiny probe (`--model flash-lite`).
- Since 18 June 2026 the Gemini CLI only serves paid Gemini API keys and Gemini Code Assist Standard/Enterprise licenses (Google AI Pro/Ultra and free personal sign-ins moved to the Antigravity CLI), so the engine is not marked `subscription_based`.

### `ollama` (E09)
- HTTP to `OLLAMA_HOST` (same parsing as the `ollama` CLI: `host`, `host:port`, `:port` or a URL; default `http://127.0.0.1:11434`; `0.0.0.0` means this machine) with `httpx2.AsyncClient(trust_env=False)`, so local book text never goes through an environment proxy.
- `POST /api/chat` with `stream: false`, the system and user messages, `format` = the JSON schema of the answer (structured outputs: `TRANSLATION_OUTPUT_SCHEMA`, or the `complete_json` model's schema) and `options.num_ctx` (default 16384; Ollama's own default is too small for a chunk with context). Usage from `prompt_eval_count` / `eval_count`.
- **Error mapping:** connection errors and timeouts → `EngineUnavailable` (with the install/start hint); 404 (model not pulled) → `EngineError` with `ollama pull <model>`; 401/403 → `AuthRequired` (cloud models need `ollama signin`); 429 → `RateLimited` (`Retry-After`); 5xx → `EngineUnavailable`; `done_reason: "length"` → `InvalidOutput(truncated)`.
- `health()`: `GET /api/tags`. Unreachable → `not_installed` with a hint; no models → `error` with `ollama pull <model>`; a configured `default_model` that is not installed → `error` with `ollama pull <model>`; otherwise `ok` listing the installed models.

All CLI and local engines follow ADR 0002: they invoke the vendor's own tool or local server and never touch credentials. Contract-suite tests drive `codex-cli` and `gemini-cli` through stub executables and `ollama` through a mocked transport.

## 6. Storage

```
<data_dir>/                                  # --data-dir > $OBT_DATA_DIR > platformdirs.user_data_dir("openbooktranslation")
  settings.yaml                              # optional app settings: log_level, host, port, max_upload_mb, default_engine,
                                             #   default_model, default_target_language, default_preset, pipeline_defaults (E12),
                                             #   engines.<id>.cli_path (E15-1: where a CLI engine's tool is)
  tmp/                                       # uploads in progress (obt serve)
  logs/obt.log                               # rotating log file
  projects/<slug>/                           # slug: ASCII, lowercase, hyphenated; -2, -3, ... on collision
    source.<ext>                             # original (source.epub / .txt / .md), never modified
    project.sqlite
    pipeline.yaml
    glossary.yaml                            # [{term, translation, note, kind?, source?}] (kind/source: E07)
    .lock                                    # held by the process running a job on the project
    cover.jpg | cover.png                    # (E11) the user's cover for EPUB exports, stored normalized
    cache/book.json, cache/book-cover.jpg|png  # (E12) the book's own cover and linear spine, keyed by the source's size and mtime
    output/<slug>.<target>.<format>          # exports
```

**SQLite schema** (`storage/migrations/0001_init.sql` + `0002_source_checksum.sql` + `0003_quality.sql` + `0004_finding_data_dismissals.sql`, versioned with `PRAGMA user_version`; abridged, see the file for `NOT NULL` constraints and comments):

```sql
CREATE TABLE project   (id INTEGER PRIMARY KEY CHECK (id = 1), slug TEXT, title TEXT, authors TEXT /* JSON */,
                        source_format TEXT, source_file TEXT /* source.epub */, original_filename TEXT,
                        book_language TEXT /* from the metadata */, source_language TEXT, target_language TEXT,
                        format_options TEXT /* JSON FormatOptions used at import */,
                        created_at TEXT, updated_at TEXT,
                        source_sha256 TEXT /* 0002: hex SHA-256 of the source; NULL before E04 */);
CREATE TABLE documents (idx INTEGER PRIMARY KEY, href TEXT UNIQUE, title TEXT);
CREATE TABLE blocks    (id TEXT PRIMARY KEY, document_idx INTEGER REFERENCES documents(idx),
                        seq INTEGER, locator TEXT, kind TEXT, source TEXT, spans TEXT /* JSON */,
                        tokens INTEGER);
CREATE TABLE jobs      (id INTEGER PRIMARY KEY, status TEXT, config TEXT /* JSON JobSpec: {pipeline, scope} */,
                        reason TEXT, resume_after TEXT, started_at TEXT, finished_at TEXT);
CREATE TABLE translations (block_id TEXT PRIMARY KEY REFERENCES blocks(id),
                        status TEXT CHECK (status IN ('pending','in_progress','done','failed','edited')),
                        text TEXT, engine TEXT, model TEXT, job_id INTEGER REFERENCES jobs(id),
                        attempts INTEGER DEFAULT 0, error TEXT, updated_at TEXT);
CREATE TABLE usage     (id INTEGER PRIMARY KEY, job_id INTEGER REFERENCES jobs(id), engine TEXT, model TEXT,
                        input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER,
                        cache_write_tokens INTEGER, cost_usd REAL, created_at TEXT);
CREATE INDEX idx_translations_status ON translations(status);
CREATE UNIQUE INDEX idx_blocks_doc ON blocks(document_idx, seq);
CREATE INDEX idx_usage_job ON usage(job_id);
-- 0003 (E07)
ALTER TABLE project ADD COLUMN analyzed_at TEXT;
CREATE TABLE qa_findings (id INTEGER PRIMARY KEY, block_id TEXT REFERENCES blocks(id), "check" TEXT,
                        severity TEXT CHECK (severity IN ('info','warning','error')), message TEXT, created_at TEXT);
CREATE TABLE revisions (id INTEGER PRIMARY KEY, block_id TEXT REFERENCES blocks(id), job_id INTEGER REFERENCES jobs(id),
                        old_text TEXT, new_text TEXT, engine TEXT, model TEXT, created_at TEXT);
-- 0004 (E12)
ALTER TABLE qa_findings ADD COLUMN data TEXT NOT NULL DEFAULT '{}';   -- JSON facts of the finding
CREATE TABLE qa_dismissals (block_id TEXT REFERENCES blocks(id), "check" TEXT,
                        text_hash TEXT /* SHA-256 of the translation */, created_at TEXT,
                        PRIMARY KEY (block_id, "check"));
```

- **Database:** WAL mode, foreign keys on, timestamps as ISO 8601 UTC strings. Every connection has the SQL function `obt_text_hash(text)` (SHA-256 hex), which tells whether a dismissal still matches the translation.
- **Library extras** (`storage/bookinfo.py`, E12): the cover shown in the library is the chosen one, else the book's own, found in the source EPUB (or the EPUB made from a PDF at import) by the e-reader pass's detection (`inspect_epub`) and normalized like an export's. The result (or "no cover") and the linear spine are cached in `cache/` and rebuilt when the source's size or modification time changes or a file is missing. TXT, Markdown and DOCX sources have no cover of their own. A cover's version is a hash of the image.
- **Migrations** are `NNNN_name.sql` files numbered from `0001` without gaps. `open_db(path)` applies the pending ones in order; each runs in one transaction together with its `user_version` bump, so a failure leaves the database at its previous version. A database newer than the app is refused (`DatabaseTooNewError`).
- **Async access:** the `Repository` runs blocking `sqlite3` calls in a worker thread (`asyncio.to_thread`), each call on a short-lived connection of its own. Reads run in a deferred transaction (a consistent snapshot); writes take the write lock up front (`BEGIN IMMEDIATE`) and are one transaction each. With WAL, reads never block on a writer; writers wait for each other through the busy timeout.
- **Import** (`ProjectStore.create_project`) builds the project in a hidden `projects/.staging-*` folder: copy the source, read and segment it with the stored `FormatOptions`, write `pipeline.yaml` (from the preset) and an empty `glossary.yaml`, create the database with every translation `pending`. The folder is renamed to `projects/<slug>` only when complete and removed on any failure. Delete moves the folder to a hidden `.trash-*` folder before removing it.
- **Languages:** `pipeline.yaml` is the source of truth; `Project.save_pipeline()` mirrors the languages into the `project` row, which the library listing reads. `source_language` in the row is the one given at import, else the one from the book's metadata.
- Only `JobManager` writes during a job. Writes go through the repository layer.

## 7. HTTP API

All routes live under `/api`; `obt serve` also serves the built UI at `/` (unknown paths fall back to `index.html`; `/api/*` never does). JSON in and out. The OpenAPI schema is at `/api/openapi.json` and is exported to `web/src/lib/api/openapi.json` (`uv run python -m openbooktranslation.server.openapi`; a test fails when the file is stale).

| Method & path | Purpose |
|---|---|
| `GET /api/health` | Liveness, app version, `engine_override` |
| `GET /api/engines` · `GET /api/engines/{id}/health` | List engines (capabilities, setup hint); health check, on demand only, cached 30 s |
| `GET /api/engines/{id}/models` | Models of an engine (E12): `{engine, models: [{id, display_name, default}], unavailable_reason}` |
| `GET /api/engines/{id}/install-plan` | How the engine's tool would be installed here (E15): `{engine, status: recipe\|manual\|not_needed, recipe, next_recipe, manual_url, message, simulated}`; a recipe is `{id, engine_id, tool, vendor, os, method, command, documented_command, requires, mode: background\|terminal, source_url, note}` |
| `POST /api/engines/{id}/install` · `GET` · `DELETE` | Run the plan's recipe (`{"recipe_id"}`; 202 with `{id, engine, recipe, status, exit_code, message, tool_path, terminal, started_at, finished_at}`; a `terminal` recipe answers `terminal_opened` or `not_opened` at once); the engine's latest install (404 `install_not_found`); cancel (409 `install_not_running`). 409 `plan_changed`, `install_running`. Strict `Origin` (below) |
| `GET /api/engines/{id}/install/events` | **SSE** of the latest install: `line` (`{seq, text}`), then `finished` (`{seq, status, exit_code, message, tool_path}`); `id: <install id>-<seq>`, `Last-Event-ID` resumes |
| `POST /api/engines/{id}/login` | Open the vendor's sign-in in a terminal window with the located tool: `{engine, opened, command, terminal, instructions}`. 400 `login_not_supported`, 409 `engine_not_installed`. The UI then polls `GET /api/engines/{id}/health`. Strict `Origin` |
| `GET /api/engines/ollama/models/recommended` · `POST /api/engines/ollama/models/pull` · `GET` · `DELETE` · `GET .../pull/events` | The suggested first model `{name, size, description, installed}`; download a model (`{"name"}`, 202 with `{id, name, status, message, started_at, finished_at}`, 409 `pull_running`; strict `Origin`); the latest download (404 `pull_not_found`); cancel (409 `pull_not_running`); **SSE** `progress` (`{seq, status, digest, total, completed}`, at most two a second per status) then `finished` (`{seq, status, message}`) |
| `GET /api/engines/{id}/credential` · `PUT/DELETE /api/engines/{id}/key` | The `anthropic-api` key in the OS keychain (E12, ADR 0010): status `{source: environment\|keychain\|sdk\|none, stored, last4, keychain_available, backend}`; save (`{"key": ...}`, 204; 409 `keychain_unavailable` with a hint; 422 without echoing the key; 503 `keychain_error`); remove (204, idempotent). Other engines: 404 `credential_not_supported` |
| `GET/PUT /api/settings` | App settings (E12): the editable ones (`default_engine`, `default_model`, `default_target_language`, `default_preset`, `max_upload_mb`, `log_level`, `pipeline_defaults`, and `engines` = `{<engine id>: {cli_path}}` for the CLI engines, E15-1: merged by engine id, an absolute path, `null` to look for the tool again) plus read-only `data_dir`, `host`, `port` with their `source` (`flag`, `env`, `file`, `default`), `overridden` and `restart_required`. PUT merges (omitted keys kept, `null` resets, unknown keys dropped), validates (`pipeline_defaults` against the pipeline schema, without languages or engine), refuses anything credential-like (422) and writes `settings.yaml` atomically; the changes apply at once |
| `GET /api/presets` · `GET /api/schema/pipeline` | Pipeline presets; JSON schema of `pipeline.yaml` |
| `GET /api/projects` · `POST /api/projects` (multipart upload) | List (with progress, `cover_url`, `cover`: `custom`\|`found`, `chapters`) and import (`file`, `target_language` (default: `default_target_language`), optional `preset` (default: `default_preset`), `source_language`, `title`) |
| `GET /api/projects/{slug}` · `DELETE /api/projects/{slug}` | Details (incl. progress counts, the latest job, `tokens`/`tokens_done` for the book and each document), delete (409 while a job runs) |
| `GET /api/projects/{slug}/source` | Original file (for the foliate-js preview) |
| `GET /api/projects/{slug}/documents` | Chapters with per-chapter progress |
| `GET /api/projects/{slug}/documents/{idx}/blocks` | Blocks with spans, translation state, QA findings (with `data` and `dismissed`) and the latest review revision (`status`, `check` (a check or `any`; dismissed findings do not count unless `include_dismissed`), `revised`, `offset`, `limit` ≤ 500) |
| `GET/PUT /api/projects/{slug}/pipeline` | Read and update `pipeline.yaml` (validated; 422 with field paths) |
| `GET/PUT /api/projects/{slug}/glossary` | Read and update the glossary (validated) |
| `POST /api/projects/{slug}/jobs` · `GET /api/projects/{slug}/jobs` | Start a job (optional `scope`: document indexes), list jobs |
| `GET /api/projects/{slug}/jobs/{id}` | One job |
| `POST /api/projects/{slug}/jobs/{id}/pause` · `/resume` · `/cancel` | Job control |
| `GET /api/projects/{slug}/jobs/{id}/events` | **SSE** event stream |
| `GET/PATCH /api/projects/{slug}/blocks/{block_id}` | One block; manual edit (status → `edited`; placeholders validated) |
| `POST /api/projects/{slug}/blocks/{block_id}/retranslate` | Re-run one block now (`force` to overwrite an edit; `note` ≤ 2000 characters for the engine, never stored; `model` for this run only) |
| `PUT/DELETE /api/projects/{slug}/blocks/{block_id}/dismissals/{check}` | Dismiss a finding / undo it (E12); both return the block. 404 `finding_not_found` when the block has no such finding |
| `POST /api/projects/{slug}/analyze` | Run the analyze stage now; returns the added entries and the style notes (409 while a job runs; 502 `analysis_failed`) |
| `POST /api/projects/{slug}/qa` · `GET /api/projects/{slug}/findings` | Run the QA checks now; list findings (`document`, `check`, `severity`, `offset`, `limit`, `include_dismissed`) with counts; dismissed findings are left out of both unless `include_dismissed` |
| `POST /api/projects/{slug}/exports` · `GET /api/projects/{slug}/exports` · `GET /api/projects/{slug}/exports/{name}` | Build an export (the report adds `pages`, `cover`, `warnings` for EPUB); list them; preview it (`?download=1` for an attachment) |
| `PUT /api/projects/{slug}/cover` · `GET` · `DELETE` | The cover of EPUB exports (E11): upload (JPEG, PNG, WebP, GIF; ≤ 20 MB; stored normalized; 413/415), forget it. `GET` serves the chosen cover, else the book's own (E12), with an `ETag` (the image hash, also the `?v=` of `cover_url`), `Cache-Control: no-cache` and 304 on `If-None-Match`; 404 `cover_not_found` without one. |

Job ids are numbered per project (each project has its own database), so job routes are nested under the project.

**Errors** use `{"error": {"code", "message"}}`, plus `fields` (validation: `path`, `message`, `type`), `problems` (placeholders), `hint` (engine setup) or `resume_after` when relevant. Mapping: not found → 404 (`project_not_found`, `document_not_found`, `block_not_found`, `job_not_found`, `engine_not_found`, `cover_not_found`, `finding_not_found`, `credential_not_supported`); `invalid_slug`, `invalid_config`, `export_error` → 400; `forbidden_origin` → 403; `login_not_supported` → 400; `install_not_found`, `pull_not_found` → 404; `job_running`, `job_not_running`, `job_not_paused`, `project_locked`, `block_edited`, `invalid_transition`, `keychain_unavailable`, `install_running`, `install_not_running`, `plan_changed`, `engine_not_installed`, `pull_running`, `pull_not_running` → 409; `too_large` → 413; `unsupported_media_type`, `missing_extra` (PDF without the `pdf` extra) → 415; `validation_error`, `invalid_placeholders`, `invalid_book`, `unknown_preset` → 422; `rate_limited` → 429 with `Retry-After`; `translation_failed`, `analysis_failed` → 502; `auth_required`, `keychain_error` → 503 with the hint; `timeout` → 504; anything else → 500 `internal_error` (details only in the server log).

**SSE** (`text/event-stream`): the first message is a `snapshot` (job row, progress counts, whether it runs; `retry: 3000`). Then job events (§4) with `event: <type>` and `id: <run>-<seq>`, where `<run>` changes with every server start. `Last-Event-ID` (header, or the `last_event_id` query parameter) replays missed events from an in-memory ring buffer (2048 events); when the gap is not covered the snapshot alone brings the client up to date. A `: heartbeat` comment follows 15 s of silence. The stream ends after `job.completed`, `job.failed` or `job.cancelled` (at once for a job already in such a state), and when the server shuts down; a paused job's stream stays open.

**Local security** (`server/security.py`):
- The server binds to `127.0.0.1` by default (`settings.host`/`port`; port `0` picks a free one). Another address needs `--host` plus `--i-understand-remote-access`, and logs a warning.
- Requests whose `Host` is not `127.0.0.1`, `localhost` or `[::1]` with the server's actual port get 400 `invalid_host` (DNS-rebinding defence). A non-loopback bind address is accepted too; a wildcard bind accepts any host.
- `POST`/`PUT`/`PATCH`/`DELETE` whose `Origin` (or, without one, `Referer`) is not the request's own origin get 403 `forbidden_origin`. Requests with neither header (curl, scripts) pass. There is no CORS.
- **Stricter routes** (ADR 0012 decision 2): the routes that run an installer, open a terminal or start a model download (`POST`/`DELETE .../install`, `POST .../login`, `POST`/`DELETE .../models/pull`) depend on `security.require_app_origin`: they need an `Origin` equal to the app's own origin, so a request without one gets 403 `forbidden_origin` too. An install also needs a JSON body with the current plan's `recipe_id` (409 `plan_changed`). Their reads (plans, status, event streams) follow the usual rules, since browsers send no `Origin` with a same-origin `EventSource`.
- **Fake mode** (`--engine-override fake`, `server/fake_setup.py`): the plan of `claude-subscription`, `codex-cli`, `gemini-cli` and `ollama` is a harmless recipe (`fake.<engine>`: the server's own Python prints a few lines), their health is simulated (`not_installed`; after the fake install `auth_required`, or `error` without a model for Ollama; after the fake sign-in or model download `ok`), the sign-in opens nothing (`terminal: "fake"`) and a model download is simulated. None of it exists without the override.
- Request bodies are limited to `max_upload_mb` (`settings.yaml`, default 200) plus 1 MiB of form overhead, by `Content-Length` and while streaming (413). Uploads also need a known extension and matching magic bytes (415); archive paths are sanitized against zip-slip.
- Every response carries `Content-Security-Policy` (`default-src 'self'`, `object-src 'none'`, `frame-ancestors 'self'`; inline scripts of the built `index.html` allowed by SHA-256 hash; `blob:` allowed for styles, images, fonts, media, frames and workers because foliate-js turns a book's resources into `blob:` URLs, never for scripts, so scripts inside a book do not run; a Playwright fixture fails on any CSP violation), `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy: same-origin` and `Cross-Origin-Resource-Policy: same-origin`.
- API keys are never returned: engine routes expose metadata, health and the credential status (source and the key's last four characters). The key routes sit behind the same protections; a 422 never echoes the submitted value (the app's validation handler leaves `input` out). Subscription and CLI engines keep their vendor's sign-in (ADR 0002).
- **No telemetry:** `create_app` switches FastAPI's native OpenTelemetry support off (`tracing`, `metrics`, `logs`, `auto_configure`), so no spans are created and `FASTAPI_OTEL_AUTO_CONFIGURE` cannot add an exporter. (With it on, FastAPI 0.165 failed every request once `opentelemetry-api` 1.46 was installed; the E10 clean-venv smoke test caught it.)

**`obt serve`** `[--host] [--port] [--no-browser] [--engine-override fake] [--auto-resume] [--i-understand-remote-access]` starts uvicorn on a pre-bound socket, prints the URL and opens the browser at the actual port. It uses one `JobManager` + `EventBus` per process and shuts the manager down on exit (an interrupted job is recovered on next access). `--engine-override fake` (tests, demos) runs every job on the fake engine, configured by the JSON file named in `OBT_FAKE_ENGINE_SCRIPT`; job rows still name the project's configured engine.

## 8. Web UI

A React 19 + TypeScript single-page app built with Vite, Tailwind v4 and shadcn/ui ([ADR 0009](adr/0009-frontend-react-shadcn.md)), then served by FastAPI. It has a desktop-like shell: a sidebar, a toolbar per screen, a command palette (⌘/Ctrl+K), one settings window (⌘/Ctrl+,) and toasts. Its screens:

| Screen | Content |
|---|---|
| **Library** (`/`) | Book covers (the book's own cover, `cover_url`, or one generated from the title) or a list; languages, format, chapters, progress and status on each; search, filter (all, in progress, translated, not started) and sort; a context menu to open, export or delete (with confirmation). Drop a file anywhere, or "Add book", to open the import sheet: target and source language, preset (Quick or Careful), upload progress, the server's message on failure (e.g. a PDF without the `pdf` extra). |
| **Translate** (`/books/:slug`) | Engine and model select grouped by engine (engines a health check found not set up are disabled, with their hint), effort; start, pause, resume, stop. Overall and per-chapter progress from the job's events; time left and expected finish; speed, tokens and cost; quality stages as they run and the findings summary; an activity feed; failed paragraphs grouped with Retry; rate-limit banner with countdown and auto-resume, and the sign-in banner. **Book settings** (a sheet): languages, preset, chunk size, context, style prompt, output formats, parallel requests, quality toggles and the review's scope, "Run analysis now", style notes, bilingual headings, `output.ereader`, and the glossary editor (entries from the analysis marked; CSV import and export). |
| **Review** (`/books/:slug/review`) | The original and the translation side by side, chapter by chapter, with a chapter rail (scroll spy, issues per chapter); filters (all, needs attention, corrected, edited, failed) and search; keyboard moves (J/K, N, Enter, ⌥R, /). The chip editor with save and undo; retranslate with a note and another model; findings in plain words with "Mark as fine" (and undo); "Show changes" (word diff) for the review's corrections; "Run checks". |
| **Preview** (`/books/:slug/preview`) | [foliate-js](https://github.com/johnfactotum/foliate-js) reader. The original, the latest export (or `?export=<file name>`), or both side by side paragraph by paragraph; one page or two pages as an open book; "Page X of Y" from the page list, chapter, percent read, time left in the chapter, a progress bar with chapter marks, contents, text settings. |
| **Export** (`/books/:slug/export`) | The formats the source allows; the device (any reading app, Kindle or Kobo), which fills `output.ereader`, with the page-number options; the cover (choose, drop or remove, with a preview); staged progress, then the report (pages, cover, warnings); earlier exports with download and "Open in reader". |
| **Settings** (window) | *Appearance* (theme, accent colour, interface size, reduce motion); *Engines* (one card per engine: status checked on demand, how to set it up, its models, "Use for new books", and the Anthropic API key field); *Translation*, *Quality checks* and *E-readers* (what new books get: `default_target_language`, `default_preset`, `default_engine`/`default_model` and `pipeline_defaults`); *Advanced* (data folder, address and port read-only with their source; log level and upload limit); *About*. |

The sidebar lists the library, the open book's screens (Review with a badge: failed paragraphs plus paragraphs with open findings) and the books in progress, and its footer shows the default engine with its last health check (or the fake-engine override and the version).

**Implementation notes** (`web/`):
- **Layout:** `src/app/` holds the shell (sidebar, command palette, router, keyboard shortcuts, `lazyPage`); `src/features/<screen>/` one folder per screen (library, book, translate, review, preview, export, settings), with the calls only that screen makes (`reviewApi.ts`, `settingsApi.ts`); `src/components/` shared components, with the shadcn/ui primitives in `src/components/ui/`; `src/lib/` framework-free logic with its tests; `src/stores/` the zustand stores shared across screens. Routes: `/` (Library), `/books/:slug` (Translate), `/books/:slug/review`, `/preview` and `/export`; the server falls back to `index.html` for them. `BookRoute` loads the project once and hands it to the book screens through `useBook()` (with `reload()`).
- **Stores:** `appearance` (persisted) and `reader` (text settings, persisted) live in the browser; `ui` (which windows are open), `server` (`/api/health`), `library` (the book list, the open book's details and running jobs' live counts), `appSettings` (`/api/settings`, presets, the pipeline schema) and `engines` (the engine list, each engine's models and its last health check) are fetched. One `engines` store serves the Translate screen, the book settings sheet, Review's retranslate popover, the settings window and the sidebar: the list and the models are fetched once; health is checked only when asked ("Check now", "Test connection", or the engine select opening, which reuses a result for a minute), never under `--engine-override fake`, because the subscription and Gemini checks send a request with the user's plan. No store holds a credential.
- **Build:** `pnpm -C web build` writes `src/openbooktranslation/server/static`; hashed assets go to `_app/immutable/`, which the server caches as immutable. Fonts stay separate `woff2` files (no inlining). In dev, Vite proxies `/api` to `OBT_API` (default `http://127.0.0.1:8765`).
- **Code splitting:** the Library and the shell are in the main bundle (about 717 kB, 232 kB gzipped); Translate, Review, Preview and Export are lazy routes (`lazyPage` in `src/app/lazyPage.tsx`: `React.lazy` with a spinner where the screen goes), and the settings window's panels load with its first opening (`SettingsPanel.tsx`). The chunks load as modules from `'self'`, so the CSP needs nothing more.
- **CSP:** `index.html` has one inline script, which applies the saved appearance (`localStorage["obt.appearance"]`) before the first paint, so there is no flash of the wrong theme. The server allows it by its SHA-256 hash, computed from the built file; `src/lib/indexHtml.test.ts` keeps it the only inline script.
- **Appearance:** theme (Graphite, Paper or follow the system), accent colour, interface size and reduce motion live in the persisted `appearance` store and are applied as the `dark` class and `data-accent` / `data-scale` attributes on `<html>`. Transitions (motion) are off with "Reduce motion" or the system's `prefers-reduced-motion`.
- **API types** are generated from the OpenAPI export: `pnpm -C web gen:api` writes `src/lib/api/schema.d.ts` with `openapi-typescript` (a Vitest test fails while it is stale). `src/lib/api/client.ts` wraps `openapi-fetch`: `api.<name>(…)` for the routes the UI uses, or `call(() => client.GET(…))` for any other. Failures become an `ApiError` (`code`, `message`, `fields`, `problems`, `hint`, `resumeAfter`) and show a toast with the server's message unless the call passes `{ toast: false }`. Uploads (`src/lib/api/upload.ts`) use `XMLHttpRequest` for progress.
- **Job events:** `JobStream` (`src/lib/jobStream.ts`, used through the `useJobStream` hook) owns its `EventSource`: on an error it closes it and reconnects after a delay with `?last_event_id=<last id>`, and it stops after a terminal event or a terminal snapshot. Pause and cancel answer with the job *before* the change, so `stream.control('pause', …)` keeps the action pending until `job.paused` / `job.cancelled` arrives.
- **Translate screen:** a run over the whole book shows the stream's counts as they arrive, and hands them to the `library` store, so the sidebar's "In progress" entry moves with the screen; the project is fetched again after events (at once for lifecycle events, at most every 800 ms for progress) for the chapters, tokens, usage and findings. The time left (`src/lib/eta.ts`) is fed by `chunk.completed` events and the project's `tokens`/`tokens_done`; speed is paragraphs a minute over the same window. Engine, model and effort are saved to `pipeline.yaml` at once and locked while a job runs.
- **Auto-resume after a rate limit** is a per-book toggle kept in the browser (`localStorage`); it resumes when the countdown to `resume_after` ends while the Translate screen is open. `obt serve --auto-resume` remains the server-side option.
- **Chip editor** (`src/lib/chipEditor.ts`): a `contenteditable` box where each placeholder is a non-editable chip (`data-kind`, `data-n`; the label is the tag, or the raw text of an opaque span). The text is serialized from the chips' data attributes, so a chip can only be removed whole (Backspace/Delete remove the adjacent chip). Cut, copy and paste carry placeholders (custom MIME type plus plain text); typed or pasted brackets become literal (escaped) text. Dragging a chip moves it; a move that breaks nesting is undone. Missing placeholders are offered as chips to click back in. The text is validated with a TypeScript port of the placeholder rules before saving; the server's 422 `problems` are shown too.
- **Review** loads each chapter's blocks in pages of 200 when the chapter comes near the view (`IntersectionObserver`, plus a *Show more* button for the keyboard); rows use `content-visibility: auto`, and a chapter not loaded yet keeps room for its paragraphs so the scroll bar and the rail work at once. Filters ask the server (`status`, `check=any`, `revised=true`; dismissed findings left out); search runs over the loaded blocks and loads the rest. Undo sends `PATCH` with the earlier text. Retranslating a block that was edited by hand asks first and then sends `force`. "Mark as fine" uses the dismissal routes (E12-6).
- **Preview** is a lazy route, so foliate-js loads only with it. It imports only foliate-js's paginator, EPUB parser (with its CFI module), zip reader and `progress.js`, not `<foliate-view>` (`view.js`), which would pull in the PDF.js, MOBI, FB2 and comic-book readers: `BookReader` (`src/lib/foliate.ts`) computes the fraction, locations, time left, current chapter and page-list page from the paginator's `relocate` event, as `view.js` does. The original comes from `/api/projects/{slug}/source`, the translation from the newest export it can show or `?export=<file name>`; text and Markdown files are shown as plain text. Side by side is built from `GET .../documents/{idx}/blocks`, a chapter at a time as it comes near the view. Changing the layout keeps the place (`ReaderPlace` in `src/lib/readerLocation.ts`: the chapter file and how far into it). The book's frames get the theme's colours and `color-scheme`, and the typefaces by absolute URL; text settings are kept in `localStorage["obt.reader"]`.
- **Export:** the device fills the book's `output.ereader` (`PUT .../pipeline`, only when it changed) just before `POST .../exports`; Kindle and Kobo produce the same EPUB, so which one was picked is remembered in `localStorage` only for the labels. Progress is staged on the client (the API has one blocking request).
- **Settings window:** panels save on change (switches, selects) or on Enter/blur (numbers). `PUT /api/settings` replaces `pipeline_defaults` as a whole, so a panel sends the current object with one key changed (`src/lib/pipelineDefaults.ts`), checked first against the bounds in `GET /api/schema/pipeline`; a 422 shows each field's message on its row. The values shown are the ones new books get: `pipeline_defaults`, else the default preset's, else the schema default. The import sheet starts from `default_target_language` (else the last one used, else the browser's) and `default_preset`.
- **API key field** (Engines → Anthropic API, [ADR 0010](adr/0010-api-key-in-os-keychain.md)): masked, with show and paste; "Save to keychain", "Test connection" and "Remove"; it shows the source in use and the last four characters, and explains the alternatives when there is no keychain. The key lives only in the field's state and is cleared the moment "Save to keychain" is pressed, whatever the outcome; it is never kept in a store or in `localStorage`.
- **Fonts** (Inter for the interface, Literata for book text) are bundled from `@fontsource-variable` packages; nothing is fetched from a CDN.

## 9. Cross-cutting concerns

- **Logging:**
  - one line per record (time, level, logger, message), to stderr and to a rotating `<data_dir>/logs/obt.log` (5 MB × 3)
  - prompts and responses are logged only at DEBUG, truncated
- **Configuration precedence:** CLI flags > `OBT_*` environment variables (`OBT_DATA_DIR`, `OBT_LOG_LEVEL`, `OBT_HOST`, `OBT_PORT`) > project `pipeline.yaml` > app `settings.yaml` > built-in defaults. `settings.yaml` is validated strictly: unknown keys and invalid values are errors.
- **App settings** (`settings.py`, editable with `PUT /api/settings` since E12): `default_engine` (a registered engine), `default_model`, `default_target_language`, `default_preset`, `max_upload_mb` (default 200), `log_level`, and `pipeline_defaults` (a partial pipeline config, validated against the pipeline schema; languages, `version`, `engine.id` and `engine.model` are refused there). New projects (`obt translate`, `POST /api/projects`) start from the preset, then `pipeline_defaults`, then `default_engine`/`default_model`; existing projects keep their `pipeline.yaml`. A flag or an `OBT_*` variable still wins over the file (`overridden`). `max_upload_mb` and `log_level` apply at once. The writer refuses credential-like keys or values (`key`, `token`, `secret`, `password`, `api_key`, `sk-...`): API keys live in the OS keychain only.
- **Server address:** `host` defaults to `127.0.0.1`; `port` defaults to `0` (pick a free port).
- **Internationalization:** the UI is English first; i18n comes later.
- **Performance targets:**
  - import a 1 MB EPUB in under 5 s
  - the Review screen pages 500 blocks without jank
  - rebuild in under 10 s
