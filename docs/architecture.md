# Architecture

This document is the technical reference for OpenBookTranslation. The epics in [epics/](epics/README.md) implement it. If an implementation has to diverge, update this document (and add an ADR if the change is significant).

## 1. Overview

```
┌──────────────────────── Browser (127.0.0.1) ────────────────────────┐
│ SvelteKit static SPA                                                │
│ Library │ Configure │ Run (SSE) │ Review (side-by-side) │ Preview  │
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
  cli.py                  # typer app: version, doctor, translate, projects, serve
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
      ncx.py              # toc.ncx labels (EPUB 2)
    text.py               # TXT / Markdown reader & writer
    pdf.py                # (E08, optional extra) docling-based reader
    docx.py               # (E08)
  placeholders.py         # encode / decode / validate inline placeholders
  storage/
    paths.py              # data dir, project folder layout
    db.py                 # SQLite connection, migrations (PRAGMA user_version)
    migrations/           # 0001_init.sql, ...
    repository.py         # typed queries: blocks, translations, jobs, usage
    project.py            # create/import/open/delete projects
  engines/
    base.py               # Engine protocol, request/result models
    errors.py             # RateLimited, AuthRequired, EngineUnavailable, InvalidOutput, EngineError
    registry.py           # engine id → factory, capability metadata
    fake.py               # FakeEngine (identity / scripted / failing)
    claude_subscription.py# claude-agent-sdk based
    anthropic_api.py      # anthropic SDK based
  pipeline/
    config.py             # PipelineConfig (pydantic) + YAML load/save
    presets/              # fast.yaml, quality.yaml
    chunker.py            # token-budget chunking with context
    prompts/              # jinja2 templates: translate.j2, analyze.j2, review.j2
    stages/               # ingest, analyze, translate, review, rebuild
    runner.py             # PipelineRunner: orchestrates stages, emits events
    events.py             # event models + in-process EventBus
    jobs.py               # JobManager: start/pause/resume/cancel, concurrency
  qa/                     # (E07) deterministic checks
  server/
    app.py                # FastAPI factory, security middleware, static mount
    routers/              # projects.py, pipeline.py, jobs.py, blocks.py, exports.py, engines.py
    static/               # built frontend (generated; git-ignored)
web/                      # SvelteKit source
tests/                    # mirrors src/ ; fixtures/ ; contract/ ; e2e lives in web/
```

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
    document_href: str                # path inside the EPUB (or "main" for TXT/MD)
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
- **Skipped:** `script, style, pre, code, math, svg`, any element with `translate="no"`, and `epub:type="pagebreak"`. The skip list is configurable (`skip_tags`, plus CSS `skip_selectors`, where a bare type selector matches any namespace). A skipped element *inside* a block becomes an opaque `⟦n/⟧` placeholder.
- **Navigation:** `nav.xhtml` (EPUB 3) is segmented like any document, except that inside a `nav` the `a`/`span` label of each `li` is its own `toc_label` block (EPUB allows nothing else in a navigation `li`, so text cannot drift outside the link). `toc.ncx` `navLabel/text` entries (EPUB 2) become `toc_label` blocks; `pageList` labels are not translated.
- **Locators** are element paths of local names, e.g. `/html[1]/body[1]/section[1]/p[3]`; a text run of a mixed-content element gets a `#k` suffix (the run after its k-th block-level child).
- **Documents** of an EPUB: the XHTML spine items in reading order, then the nav document if it is not in the spine, then `toc.ncx`.
- Whitespace (XML whitespace only; NBSP is kept) is normalized for the LLM. The writer restores leading and trailing whitespace from the original.
- The writer re-segments each document it rewrites (with the same options) and only touches blocks whose translation differs from the source; documents without such blocks are copied byte for byte. It also updates `xml:lang`/`lang` on the root of rewritten documents.
- When strict XML parsing fails (HTML doctype, tag soup), the reader falls back to `lxml.html` and logs a warning; such documents are written back with the HTML serializer.

### Translation state

```
pending ──► in_progress ──► done
   ▲             │             │
   │             ▼             ▼ (user edit)
   └──────── failed          edited   (never overwritten by the pipeline)
```

## 4. Pipeline

| Stage | Optional | Input → Output | Notes |
|---|---|---|---|
| **ingest** | no | file → `Book` | Format detected by extension and magic. DRM-protected EPUBs are rejected with a clear error. |
| **normalize** | no | `Book` → blocks in SQLite | Runs once, at project import. Idempotent. |
| **analyze** | yes (E07) | sample of blocks → `glossary.yaml`, style notes | The user can edit the result before translating. |
| **chunk** | no | pending blocks → `Chunk[]` | Deterministic. Packs blocks up to `chunk_tokens` without splitting a block (a single oversized block is its own chunk) and never crosses a document boundary. |
| **translate** | no | `Chunk` → translations | Uses the engine. Validates JSON and placeholders, retries up to `max_retries`, then marks blocks `failed`. |
| **review** | yes (E07) | translations → QA findings, optional LLM revision | Deterministic checks first (placeholders, length ratio, untranslated text). |
| **rebuild** | no | blocks + translations → output file | `epub`, `bilingual-epub` (E07), `md`, `txt`. Untranslated blocks keep the source text and are reported. |

### Chunk context

Each translate request carries:
- the system prompt: role, source and target language, style prompt, glossary entries relevant to the chunk
- the previous `context.previous_blocks` source/translation pairs, for continuity
- optionally a chapter summary (E07)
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
  analyze:  { enabled: false }
  translate:
    chunk_tokens: 2000
    max_retries: 2
    context: { previous_blocks: 3 }
    style_prompt: ""           # free text, e.g. "keep archaic tone; translate idioms naturally"
  review:   { enabled: false, llm_pass: false }
output:
  format: epub                 # epub | bilingual-epub | md | txt
segmentation:
  skip_selectors: []           # extra CSS selectors to skip
```

**Presets:**
- `fast`: effort `low`; analyze and review off.
- `quality`: effort `high`; analyze on, review on with the LLM pass.

Presets are copied into the project's `pipeline.yaml` and edited there.

### Jobs, events and resilience
- A **job** runs the pipeline over every block that is `pending` or `failed`. Blocks that are `done` or `edited` are never resent.
- Re-running after a crash is safe. Blocks left `in_progress` by a dead process are reset to `pending` at startup.
- **On `RateLimited(retry_after)`:**
  1. the job goes to `paused` with `reason="rate_limited"` and `resume_after`
  2. the UI shows a banner
  3. auto-resume is optional
- **On `AuthRequired`:** the job pauses and the UI tells the user to run `claude` and `/login`. We never automate login.
- **Cancel:** finish the in-flight request, then stop. Completed work is kept.
- **Events** go on an in-process `EventBus`, and SSE streams them to the UI:
  - `job.started`, `job.progress {done, total}`, `chunk.completed {block_ids, usage}`, `chunk.failed {block_ids, error}`
  - `job.paused {reason, resume_after}`, `job.resumed`, `job.completed`, `job.failed`, `job.cancelled`

## 5. Engines

```python
class TranslationRequest(BaseModel):
    system: str                      # rendered system prompt
    context: list[tuple[str, str]]   # previous (source, translation) pairs
    blocks: list[BlockIn]            # id + text
    model: str
    effort: Literal["low", "medium", "high"] | None

class TranslationResult(BaseModel):
    translations: dict[str, str]     # block id → text (already validated)
    usage: Usage                     # input/output/cache tokens when the engine reports them

class Engine(Protocol):
    id: ClassVar[str]
    capabilities: ClassVar[EngineCapabilities]   # structured_output, reports_usage, supports_effort, subscription_based
    async def health(self) -> EngineHealth: ...  # ok | not_installed | auth_required | error(+message)
    async def translate(self, req: TranslationRequest) -> TranslationResult: ...
    async def complete_json(self, system: str, user: str, schema: type[BaseModel]) -> BaseModel: ...  # analyze/review stages
```

- Errors: `RateLimited(retry_after: float | None)`, `AuthRequired`, `EngineUnavailable`, `InvalidOutput`, `EngineError`.
- Every engine must pass the shared **contract test suite** (`tests/contract/`).

### `claude-subscription` (MVP)
- Uses the official **`claude-agent-sdk`** for Python. The SDK runs the user's installed `claude` binary under the user's own login.
- **Configured as a pure text-completion call:**
  - no tools allowed and a single turn
  - our own system prompt
  - an isolated working directory, and no loading of user or project settings, memory, skills or plugins, so the user's personal Claude configuration doesn't leak into translations

  Check the exact option names against the SDK docs when implementing.
- `health()` checks that `claude` is on `PATH` and that a minimal request succeeds (or uses an official status command if one exists). It **must not read credential files**.
- Maps SDK errors and result messages to our error types; usage-limit messages become `RateLimited`.
- Legal constraints: [ADR 0002](adr/0002-llm-engines-via-user-owned-cli-no-credentials.md).

### `anthropic-api` (MVP)
- Uses the official `anthropic` SDK with the standard credential resolution (`ANTHROPIC_API_KEY` or an `ant auth login` profile); we store nothing.
- Streams responses and uses prompt caching on the system prompt and glossary. Structured output comes from JSON-schema output config. Model default: `claude-opus-5-5`.

### `fake`
- **Modes:**
  - `identity`: returns the source unchanged
  - `prefix`: returns `"[xx] " + source`
  - `scripted`: returns a queue of responses or errors
  - `fail`: always fails with a given error
- Used by tests, the e2e suite and UI development.

### Later (E09)
- `codex-cli` (`codex exec --json`)
- `gemini-cli` (`gemini -p --output-format stream-json`)
- `ollama` (local HTTP)

All follow the same rules: they invoke the vendor's own tool and never touch credentials.

## 6. Storage

```
<data_dir>/                                  # --data-dir > $OBT_DATA_DIR > platformdirs.user_data_dir("openbooktranslation")
  settings.yaml                              # optional app-level defaults (E00: log_level, host, port; later: default engine, target language)
  logs/obt.log                               # rotating log file
  projects/<slug>/
    source.epub                              # original, never modified
    project.sqlite
    pipeline.yaml
    glossary.yaml                            # [{term, translation, note}]
    output/<slug>.<target>.<format>          # exports
```

**SQLite schema** (`migrations/0001_init.sql`, versioned with `PRAGMA user_version`):

```sql
CREATE TABLE project   (id INTEGER PRIMARY KEY CHECK (id = 1), slug TEXT, title TEXT, authors TEXT,
                        source_format TEXT, source_language TEXT, target_language TEXT,
                        created_at TEXT, updated_at TEXT);
CREATE TABLE documents (idx INTEGER PRIMARY KEY, href TEXT UNIQUE, title TEXT);
CREATE TABLE blocks    (id TEXT PRIMARY KEY, document_idx INTEGER REFERENCES documents(idx),
                        seq INTEGER, locator TEXT, kind TEXT, source TEXT, spans TEXT /* JSON */,
                        tokens INTEGER);
CREATE TABLE translations (block_id TEXT PRIMARY KEY REFERENCES blocks(id),
                        status TEXT CHECK (status IN ('pending','in_progress','done','failed','edited')),
                        text TEXT, engine TEXT, model TEXT, job_id INTEGER, attempts INTEGER DEFAULT 0,
                        error TEXT, updated_at TEXT);
CREATE TABLE jobs      (id INTEGER PRIMARY KEY, status TEXT, config TEXT /* JSON snapshot */,
                        reason TEXT, resume_after TEXT, started_at TEXT, finished_at TEXT);
CREATE TABLE usage     (id INTEGER PRIMARY KEY, job_id INTEGER, engine TEXT, model TEXT,
                        input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER,
                        created_at TEXT);
CREATE INDEX idx_translations_status ON translations(status);
CREATE INDEX idx_blocks_doc ON blocks(document_idx, seq);
```

- WAL mode.
- Only `JobManager` writes during a job. Writes go through the repository layer, which runs blocking sqlite3 calls in a thread, or uses `aiosqlite`.

## 7. HTTP API

All routes live under `/api`. JSON in and out. Errors use `{"error": {"code", "message"}}`.

| Method & path | Purpose |
|---|---|
| `GET /api/health` | Liveness and app version |
| `GET /api/engines` · `GET /api/engines/{id}/health` | List engines and capabilities; health check |
| `GET /api/presets` | Available pipeline presets |
| `GET /api/projects` · `POST /api/projects` (multipart upload) | List and import |
| `GET /api/projects/{slug}` · `DELETE /api/projects/{slug}` | Details (incl. progress counts), delete |
| `GET /api/projects/{slug}/source` | Original file (for the foliate-js preview) |
| `GET /api/projects/{slug}/documents` | Chapters with per-chapter progress |
| `GET /api/projects/{slug}/documents/{idx}/blocks` | Blocks with translation state (paginated) |
| `GET/PUT /api/projects/{slug}/pipeline` | Read and update `pipeline.yaml` (validated) |
| `GET/PUT /api/projects/{slug}/glossary` | Read and update the glossary |
| `POST /api/projects/{slug}/jobs` · `GET /api/projects/{slug}/jobs` | Start a job (optional scope: document indexes), list jobs |
| `POST /api/jobs/{id}/pause` · `/resume` · `/cancel` | Job control |
| `GET /api/jobs/{id}/events` | **SSE** event stream |
| `PATCH /api/projects/{slug}/blocks/{block_id}` | Manual edit (status → `edited`; placeholders validated) |
| `POST /api/projects/{slug}/blocks/{block_id}/retranslate` | Re-run one block, or a small range |
| `POST /api/projects/{slug}/exports` · `GET /api/projects/{slug}/exports/{name}` | Build an export; download or preview it |

**Local security:**
- The server binds to `127.0.0.1` by default.
- Middleware rejects any `Host` header other than `127.0.0.1:<port>` or `localhost:<port>`. This defends against DNS rebinding.
- It also rejects state-changing requests whose `Origin` is not the app's own origin.
- Uploads are size-limited, and archive paths are sanitized against zip-slip.

## 8. Web UI

Built with SvelteKit and `adapter-static`, then served by FastAPI.

| Screen | Content |
|---|---|
| **Library** | Project cards (cover, title, languages, progress); import by drag-and-drop; delete |
| **Configure** | Languages; engine picker with live health (e.g. "claude CLI not logged in → run `claude` then `/login`"); model, effort, preset; chunk size; style prompt; glossary table editor; output format |
| **Run** | Start, pause, resume and cancel; overall and per-chapter progress bars (SSE); token usage; rate-limit and auth banners; log of failed chunks with a retry button |
| **Review** | Chapter list. Side-by-side table of source and translation per block, with status badges. Inline editing with placeholder chips: placeholders render as non-editable tokens and are validated before save. Retranslate a block. Filter by status. |
| **Preview** | [foliate-js](https://github.com/johnfactotum/foliate-js) reader. Toggle original or the latest export; bilingual export when available. |
| **Export** | Pick a format, build, download |

## 9. Cross-cutting concerns

- **Logging:**
  - one line per record (time, level, logger, message), to stderr and to a rotating `<data_dir>/logs/obt.log` (5 MB × 3)
  - prompts and responses are logged only at DEBUG, truncated
- **Configuration precedence:** CLI flags > `OBT_*` environment variables (`OBT_DATA_DIR`, `OBT_LOG_LEVEL`, `OBT_HOST`, `OBT_PORT`) > project `pipeline.yaml` > app `settings.yaml` > built-in defaults. `settings.yaml` is validated strictly: unknown keys and invalid values are errors.
- **Server address:** `host` defaults to `127.0.0.1`; `port` defaults to `0` (pick a free port).
- **Internationalization:** the UI is English first; i18n comes later.
- **Performance targets:**
  - import a 1 MB EPUB in under 5 s
  - the Review screen pages 500 blocks without jank
  - rebuild in under 10 s
