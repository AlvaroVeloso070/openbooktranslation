# Testing strategy

**Tests are mandatory.** Every story ships with tests, and no epic is done without the tests listed in its *Required tests* section. This document defines how we test, so every session does it the same way.

## Principles

1. **Offline by default.** `uv run pytest` and `pnpm -C web test` never touch the network or a real LLM. A network guard fixture (`pytest-socket` or equivalent) fails any test that tries. On Windows, `socket.socketpair()` is let through (`tests/helpers/socketpair.py`): Python emulates it there with two loopback TCP sockets, and asyncio's event loops need it.
2. **Fakes over mocks** where we own the interface: use `FakeEngine` for pipeline and server tests. Mock only third-party boundaries, such as the `claude-agent-sdk` query function and the `anthropic` client.
3. **Behaviour, not implementation.** Assert on outputs, files, database state and events, not on private calls.
4. **Bug fixes start with a failing test.**
5. **Deterministic.** No sleeps; use fake clocks for retry and pause timing. Seed Hypothesis in CI for reproducibility (`derandomize` profile).

## Tooling

| Layer | Tool |
|---|---|
| Python unit and integration | `pytest`, `pytest-asyncio` (auto mode), `pytest-cov` (branch), `hypothesis`, `pytest-socket` |
| PDF exports | `pypdf` reads the PDFs back (metadata, outline, text, images) |
| HTTP API | `httpx.AsyncClient` with ASGI transport against the FastAPI app factory |
| Frontend unit | Vitest + `@testing-library/react` and `user-event`, in `jsdom` (no browser download needed) |
| End-to-end | Playwright, against `obt serve --engine-override fake --data-dir <tmp>` |
| EPUB validity | [epubcheck](https://github.com/w3c/epubcheck) (opt-in marker; runs in CI where Java is available) |
| Static checks | `ruff` (lint and format), `pyright` (strict on `src/`); for `web/`, `tsc -b` (`pnpm -C web check`) and Prettier + oxlint (`pnpm -C web lint`) |
| Accessibility | `@axe-core/playwright` in the e2e suite |

## Test layout

```
tests/
  conftest.py                 # tmp data dir, network guard, factories
  helpers/                    # books.py (build_epub, fables_with_cover), engines.py (HookEngine,
                              # JsonEngine), docx.py, pdf.py, fake_docling.py, epubcheck.py,
                              # stub_cli.py, cli_events.py, ollama_mock.py, keychain.py (MemoryKeyring)
  fixtures/
    books/
      minimal-epub3/          # unpacked sources; zipped by a fixture at test time
      minimal-epub2-ncx/
      inline-heavy/           # nested em/strong/a/sup, footnotes, br, img
      public-domain-short/    # small public-domain book shaped like a Gutenberg EPUB (nav + NCX)
    text/                     # .txt and .md samples
    pdf/sample.docling.json   # docling's export of the generated sample PDF (for the fake docling)
  unit/                       # mirrors src/openbooktranslation/...
  integration/                # storage + pipeline + formats together
  contract/                   # engine contract suite, parametrized over engines
  api/                        # FastAPI routers
web/src/**/*.test.{ts,tsx}    # Vitest
web/e2e/*.spec.ts             # Playwright
```

- Build EPUB fixtures **programmatically** from small unpacked trees, so the inputs are readable and easy to change. `tests/helpers/books.py` (`build_epub`) zips a tree and can replace, add or remove entries to derive quirky variants (encrypted, zip-slip, HTML doctype, missing nav).
- **Pipeline tests** (`tests/integration/pipeline/`) drive the real `JobManager`, repository and formats with fake engines. `tests/helpers/engines.py` (`HookEngine`) is a `FakeEngine` in `prefix` mode that logs every request (including those that raised) and runs an async hook before answering: the hook raises `RateLimited`/`AuthRequired`/other errors on a given call, holds a call in flight on an `asyncio.Event` (crash and concurrency tests) or acts on the manager (pause, cancel). Assertions about "never resent" use that call log. `FakeEngine("scripted")` covers retry sequences. Timing goes through the manager's injectable `clock` and `sleep` (auto-resume is tested with a sleep that records the delay and returns at once).
- **Quality stages** (E07): each QA check has its own module in `tests/unit/qa/` (positive and negative cases; the length bounds per language pair; detection skipped on short text). `test_untranslated_check.py` uses the real lingua detector for a few sentences and a stub detector for the rules around it (clear the `_detector` cache when patching). The analyze stage and the LLM review run with `FakeEngine("scripted")` (a `scripted(*items)` helper in `tests/integration/pipeline/test_quality_stages.py` casts dict payloads) or `JsonEngine` (`tests/helpers/engines.py`: a `HookEngine` whose `complete_json` answers through a `respond(system, user, schema)` callable and logs every call). Migration `0003` is tested on a database built at schema v1 (`tests/unit/storage/test_db.py`). The review's span edits (E18-3) have pure tests (`tests/unit/pipeline/test_edits.py`: `apply_edits`, each guard; `test_review_result.py`: the lenient answer and its JSON schema); in the integration tests, review answers are built with `answer(reviewed(id, edit(quote, fix, ...), alarms=[...]))`, and a repair is a stub `repair(block, note)` callable (`StubRepair`) or, in a job, an engine whose translations of a block sent with a reviewer note differ (`RetranslatingEngine`). The bilingual writer has structure tests and `epubcheck` tests over every fixture tree and both heading modes.
- **E-reader pass** (E11): `tests/unit/formats/epub/test_cover.py` builds images with Pillow (CMYK, progressive, EXIF orientation, alpha, oversized, WebP, GIF) and checks when covers are re-encoded. `tests/integration/formats/test_epub_ereader.py` derives variants from the fixture trees with `build_epub(..., overrides)` (raster covers, cover pages, long chapters, EPUB 2 quirks) and checks page breaks, the page list and NCX `pageList`, cover detection, navigation, metadata, idempotency (optimize twice, same bytes) and that optimized books read back with the same blocks; its `epubcheck` cases allow only `PKG-010` (the space in a `minimal-epub3` file name) through `assert_valid_epub(path, allowed=...)`.
- **API v2 (E12):** the book's own cover is cached per project (`tests/unit/storage/test_bookinfo.py` counts `inspect_epub` calls through a monkeypatch, damages the cache in each possible way and changes the source's mtime with `os.utime`); `fables_with_cover()` gives `public-domain-short` a raster cover (its own cover is SVG, which is never shown). Dismissals are tested in the repository (`test_dismissals.py`, including a translation changed behind the repository's back) and through the API; migration `0004` on a database built at schema v3 with an old finding. Settings tests write `settings.yaml` in the tmp data dir and never touch the user's.
- **Crash recovery** is simulated by cancelling the job task mid-call (nothing is cleaned up, as in a real crash) and starting a fresh `JobManager` on the same project.
- **Prompt snapshots** live in `tests/unit/pipeline/snapshots/` (the title prompt's, `metadata.txt`, is checked by `test_metadata.py`). After an intentional template change, regenerate them with `OBT_UPDATE_SNAPSHOTS=1 uv run pytest tests/unit/pipeline/test_prompts.py tests/unit/pipeline/test_metadata.py --no-cov` and review the diff.
- **Title and file names** (E16): `tests/unit/storage/test_filenames.py` has a table of naming rules and a Hypothesis property (any title and authors give a safe, NFC, bounded and idempotent name). The suggestion runs with `JsonEngine` in the job tests (at import and at the start of a job) and with the fake engine script's `book_metadata` in the API and e2e tests (the e2e server answers it at import, so every added book shows "Três Fábulas de Esopo"); migration `0005` is tested on a database built at schema v4. The download route's name checks are tested with names written straight into `output/` (a right-to-left override, a leading space, 300 bytes).
- **PDF export** (E16) runs in the default suite: Typst is a core dependency and compiles offline. PDFs are read back with `pypdf` (a dev dependency): `%PDF-` header, `/Title` and `/Author`, the outline, the text of given pages, images on the cover page. Tests render with `PdfOptions(system_fonts=False)`, so the result does not depend on the fonts installed on the machine (exports in the app use them). The converter is tested mapping by mapping (`tests/unit/formats/pdf_export/test_typst_markup.py`, with a Hypothesis property that `typst_string` evaluates back to its input), and one generated `.typ` is a snapshot (`tests/unit/formats/pdf_export/snapshots/inline-heavy.typ`): after an intentional change, regenerate it with `OBT_UPDATE_SNAPSHOTS=1 uv run pytest tests/unit/formats/pdf_export/test_document.py --no-cov` and review the diff (a Typst upgrade is checked the same way). Typst failures are simulated by replacing `typst.Compiler`; reading outside the compilation root and SVG links to other files are tested against the real compiler.
- **CLI tests** use Typer's `CliRunner` with `--data-dir <tmp>`. `translate` runs the real fake engine (`--engine fake`), or a `HookEngine` by monkeypatching `cli.JobManager`. `doctor` tests replace `cli.create_engine`, so no real engine is ever probed.
- **API tests** (`tests/api/`) call the real app from `create_app()` in-process through `httpx.AsyncClient` with `ASGITransport` and base URL `http://127.0.0.1:8000` (so the Host and Origin checks see a loopback origin). The engine registry and the `JobManager` are injected with fake or `HookEngine` engines. `ASGITransport` buffers whole responses, so SSE tests read the stream in a task while the test drives the job (e.g. a `HookEngine` hook held on an `asyncio.Event`). Heartbeats use the app's injectable `sleep` (`FakeSleep` in `tests/api/conftest.py`), never real time.
- **`obt serve`** is tested in-process with a fake runner (bind checks, URL, browser, shutdown), plus one `slow` subprocess test on an ephemeral loopback port (`enable_socket` + `allow_hosts(["127.0.0.1"])`) that imports a book, keeps an SSE stream open and stops the server with SIGINT. `--engine-override fake` reads `OBT_FAKE_ENGINE_SCRIPT`, a JSON file: `{"mode": "prefix", "prefix": "...", "latency": 0.5, "failures": [{"call": 3, "error": "rate_limited", "retry_after": 60}], "analysis": {"terms": [...], "style_notes": "..."}, "review_suffix": " (revisto)"}` (`mode`: `prefix` or `identity`; `error`: `rate_limited`, `auth_required`, `unavailable`, `refused`, `invalid_output`; `analysis` answers the analyze stage, `review_suffix` makes the LLM review append it to every block it is sent, as one span edit that quotes the shortest end of the translation found only once in it; calls are counted over translations and JSON requests); the Playwright suite uses it.
- **OpenAPI:** after changing a route or schema, run `uv run python -m openbooktranslation.server.openapi` to refresh `web/src/lib/api/openapi.json`; a test fails while the file is stale.
- **Web unit tests** (`web/src/**/*.test.{ts,tsx}`, next to the code they test) run in jsdom. `vitest-setup.ts` adds jest-dom matchers, polyfills what Radix needs (`matchMedia`, `ResizeObserver`, pointer capture, `scrollIntoView`) and clears `localStorage` and mocks after each test; `expect.requireAssertions` is on.
  - **Screens** are tested through the whole app: `renderApp(path)` (`src/lib/testing/app.tsx`) renders the shell and routes on a memory router and returns `{ user, router }`; `mockApi({ 'GET /api/projects': [...], 'POST /api/...': (request) => Response })` stubs `fetch` by method and path (`.calls(key)` lists the requests; an unknown route answers 404). Call `resetStores()` in `beforeEach`: it puts every store back to its first state (library, server, ui, appearance, app settings, engines, reader, review) and turns motion off, so a test needs no resets of its own. `src/lib/testing/fixtures.ts` builds API objects (`project()`, `summary()`, `job()`, `counts()`, `config()`); `src/lib/testing/settings.ts` the settings window's (`settingsOut()`, `ENGINES`, `models()`, `credential()`, and `settingsRoutes(state)`, the routes every panel reads, answered from a mutable `state`).
  - The book screens and the settings panels are lazy (their own chunks): after `renderApp`, wait for them with `findBy…` (or `waitFor`), not `getBy…`.
  - **Browser-only parts** are faked at their boundary: Review's paging with a fake `IntersectionObserver` (the test says which chapter comes into view); Preview mocks `@/lib/foliate` with a fake reader that records `goTo…` calls and reports places (foliate-js needs real frames and layout), and the Playwright specs cover the real reader.
  - **Uploads** use `MockXhr` (`src/lib/testing/mockXhr.ts`: `progress(loaded, total)`, `respond(status, body)`, `fail()`; `abort()` comes from the client side), stubbed as `XMLHttpRequest`.
  - **The job stream** uses `MockEventSource` (`src/lib/testing/mockEventSource.ts`: `open()`, `emit(type, data, id)`, `fail()`), passed to `JobStream` / `useJobStream` in the `EventSource` option (`reconnectDelay` sets the backoff). Reconnect delays and countdowns use Vitest fake timers (`setTimeout`, `setInterval`, `Date`).
  - **Toasts:** spy on `toast.error` from `sonner`.
  - The chip editor is tested on its DOM helpers (`chipEditor.test.ts`), with hand-made clipboard events (jsdom has no `DataTransfer`). `schema.test.ts` fails when `schema.d.ts` no longer matches `openapi.json`; `indexHtml.test.ts` keeps the appearance boot script the only inline script in `index.html` (the CSP allows it by hash).
- **E2E** (`web/e2e/`, `pnpm -C web test:e2e`, after `pnpm -C web build`): `playwright.config.ts` starts three `obt serve --engine-override fake --no-browser` servers on fixed loopback ports (41731 to 41733, or `OBT_E2E_PORT` and the next two) with temporary data dirs. The first two start with `onboarding_completed: true` in their `settings.yaml`, so the first-run assistant stays closed for the specs about other screens; the third starts like a new install and runs only `onboarding.spec.ts`. The first one gets an `OBT_FAKE_ENGINE_SCRIPT` that answers the quality stages (two glossary names and a review suffix; `quality.spec.ts` runs analyze → translate with the `quality` preset → findings and corrections in Review → bilingual export). The second one gets an `OBT_FAKE_ENGINE_SCRIPT` with scripted `rate_limited` failures and runs only `rate-limit.spec.ts`. `global-setup.ts` builds the fixture EPUB with `tests/helpers/books.py` and a cover image (`cover.png`, with `tests/helpers/docx.py`).
  - **Keychain:** the servers never touch the OS keychain. `playwright.config.ts` sets `PYTHON_KEYRING_BACKEND=tests.helpers.e2e_keyring.Keyring` (an in-memory backend, accepted as secure as "In-memory keychain (e2e)") with the repository root on `PYTHONPATH`, and removes `ANTHROPIC_API_KEY` from the servers' environment, so `settings.spec.ts` can save, see and remove a fake API key.
  - **Specs:** `translate` (import, book settings, run, export), `rate-limit` (pause, countdown, resume now or automatically), `review` (filters and search, the chip editor with save and undo, keyboard only, mark as fine, retranslate with a note and replacing an edit), `preview` (the reader: contents, keys, text size remembered, side by side, `?export=`), `export` (Kindle with a chosen cover, the report, earlier exports, opening one in the reader; bilingual without a cover), `quality` (analyze → translate with the Careful preset → findings and corrections in Review → bilingual export), `settings` (theme and accent persist across a reload; the API key flow), `a11y`, and `onboarding` (E15-6, on its own server: the assistant opens on the first start, the simulated install log streams, the sign-in wait turns *Ready*, the update answer and the default engine are saved, it does not open again; reopened from the command palette with a ready engine preselected and Ollama's model download, and from Settings → Engines; axe on every step, in Graphite and Paper). Under `--engine-override fake` the server simulates the engine setup (`server/fake_setup.py`: `fake.<engine>` recipes that only print lines, health from *Not installed* to *Needs sign-in* to *Ready*, a sign-in that opens nothing, a model download, and `anthropic-api`'s health from whether a key is set, without the API), so nothing is installed and no request leaves the machine.
  - **Helpers** (`e2e/helpers.ts`): `importBook(page, {target, preset})` goes through the library's import sheet and returns the slug; `translate`, `expectTranslated`, `paragraph(page, chapter, n)`, `toasts`, `openSection`, `useTheme`. Locators go by role and accessible name; test ids only where there is no role (the run status, the reader's page number, the cover label). The `problems` fixture fails a test on any CSP violation or uncaught page error, on every spec.
  - **Accessibility:** `a11y.spec.ts` runs axe (WCAG 2 A/AA) in both themes (Graphite and Paper) on every screen and state that matters: the import sheet, Translate before and after a run, book settings, the library (covers and list), the command palette, Review (selected with changes, the retranslate popover, the editor with missing formatting, a finding marked as fine, an empty filter), Export with a report, the reader (contents, text and layout, side by side, original) and every panel of the settings window. It fails on any serious or critical violation and lists them all.
- **Screenshots:** `OBT_E2E_SCREENSHOTS=<dir> pnpm -C web exec playwright test --project=main screenshots` saves every screen in Graphite and Paper at 1280×800 as `<screen>-graphite.png` and `<screen>-paper.png` (skipped otherwise).
- **Packaging** (`tests/packaging/`): the build and release helpers in `scripts/` (importable in tests through `pythonpath = ["scripts"]`) are tested offline. `check_dist.py` runs on small hand-made wheels and sdists (leaked files, missing UI, wrong version); `wheel_smoke.py` runs against a fake `obt` script that serves on loopback (broken UI, wrong version, early exit, ignoring Ctrl-C); `hatch_build.py` with a fake `pnpm`; `release_notes.py` on a sample changelog; `test_workflows.py` pins the release workflow's shape (tag trigger, CI first, trusted publishing). The real artifacts are checked in CI (`package` job). `test_installer.py` (E14) pins the installer scripts' options, the release attaching them and the installer workflows, and runs `shellcheck` when it is installed.
- **Desktop, launcher and updates** (E14): shortcut files are built for every OS with the OS faked and written under a temporary `HOME`/`XDG_DATA_HOME` (never the real app menu); PowerShell is never run (a fake runner records the script). The launcher and `POST /api/system/quit` run a real uvicorn on loopback. The update check uses `httpx.MockTransport`; the **no-silent-network** tests run `obt launch` and the API with `updates.auto` unset or `false` behind the network guard and a transport that fails on any request. The update helper runs for real, detached, against fake `uv` and `obt` shell scripts (POSIX only). The app window (ADR 0018) is tested with fake browsers: the lookup gets faked `which` and file checks per system, the launcher a fake spawner and watcher, and one slow test runs a real launch whose "browser" is a shell script that exits, which must stop the real server. No real browser is started.
- **Docs links** (`tests/test_docs_links.py`): every relative link (and `#anchor`) in `README.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, `CLAUDE.md` and `docs/**` must resolve. External links are not fetched.
- **DOCX and PDF books** are generated in code: `tests/helpers/docx.py` (`build_sample_docx`, with python-docx: headings, formatted runs, a hyperlink, a bookmark, a PAGE field, lists, a table, an image and a caption) and `tests/helpers/pdf.py` (`build_sample_pdf`: a hand-written PDF 1.4 with two chapters over four pages, a running header, page numbers, a footnote and an image with its caption; no PDF library).
- **PDF without docling:** the default run never imports docling. `tests/helpers/fake_docling.py` patches `formats/pdf.py` (`install(monkeypatch)`) to "convert" any PDF into the recorded docling export of the sample PDF (`tests/fixtures/pdf/sample.docling.json`, two batches of two pages), `remove(monkeypatch)` makes the `pdf` extra look uninstalled (so the built-in reader runs), and `force_docling_without_the_extra(monkeypatch)` sets `OBT_PDF_READER=docling` with docling missing. The mapping, the import, the API, the CLI and the end-to-end flow run on it. The `pdf` tests run the real docling and also check that the recorded export still matches what docling produces; after a docling upgrade that changes it, re-record the fixture from `build_sample_pdf` (one `export_to_dict()` per batch of two pages).
- **The built-in PDF reader** (`tests/unit/formats/test_pdf_basic.py`) runs the real pypdfium2 (a core dependency) on PDFs written in code: `build_pdf` takes pages of `Text` (bold, italic, Courier, raised or lowered), `Image`, raw path operators (`drawings`) and a `rotate`, plus an outline (`Bookmark`) and an author. One small page per heuristic: outline and font-size headings, paragraphs across indents, gaps, columns and pages, hyphenation, lists, code, inline spans, figures (vector, picture, stacked, captionless, a ruled table that is not one), running headers and unreadable PDFs. The import, API and CLI tests also convert the sample PDF with it, with no fakes.
- Keep binary fixtures to a minimum. A real Gutenberg EPUB (with its license notice kept) may be added later; for now `public-domain-short/` stands in for it.

## Markers

| Marker | Meaning | How to run |
|---|---|---|
| *(none)* | Default offline suite | `uv run pytest` |
| `live` | Calls a real engine (Claude subscription or API) | `OBT_LIVE_TESTS=1 uv run pytest -m live` |
| `epubcheck` | Validates produced EPUBs with epubcheck | `uv run pytest -m epubcheck` (needs `EPUBCHECK_JAR` or `epubcheck` on PATH) |
| `pdf` | Converts PDFs with the real docling (`pdf` extra) | `uv sync --extra pdf`, then `OBT_PDF_TESTS=1 uv run pytest -m pdf` (the first run downloads docling's models) |
| `embed` | Runs the real in-process embedding models (`embed` extra, E17) | `OBT_EMBED_TESTS=1 uv run pytest -m embed` (the first run downloads each model, about 130 MB, into the user's models folder) |
| `slow` | Takes longer than 2 s; still offline | included by default; `-m "not slow"` for quick loops |

Live tests are **smoke tests only**: one tiny chunk, asserting structure, not wording. They must not burn meaningful quota.

How the markers are enforced (`tests/conftest.py`):
- `live` tests are skipped unless `OBT_LIVE_TESTS=1`. When enabled, they are also allowed to open sockets.
- `epubcheck` tests are skipped unless `EPUBCHECK_JAR` is set or `epubcheck` is on PATH.
- `embed` tests are skipped unless `OBT_EMBED_TESTS=1` and ONNX Runtime is installed (it is in the dev group). When enabled, they may open sockets to download the models.
- `pdf` tests are skipped unless `OBT_PDF_TESTS=1` and docling is installed. When enabled, they may open sockets (the model download from Hugging Face) and ignore `DeprecationWarning`s, which docling raises from its own code.
- A marker-selected run (`-m ...`) drops the coverage gate, since it only exercises a slice of the code, and an opt-in marker suite with no tests yet exits 0.
- Every test starts with the `OBT_*` environment variables cleared, and logging handlers installed by `configure_logging` are removed afterwards.
- **No test reaches the real OS keychain** (E12, ADR 0010). A session-scoped autouse fixture installs an in-memory backend (`MemoryKeyring`, `tests/helpers/keychain.py`) with `keyring.set_keyring` and makes `keyring.core.init_backend` and `keyring.backend.get_all_keyring` raise, so loading a real backend fails the test; `PYTHON_KEYRING_BACKEND` is set to keyring's `null` backend for subprocesses (`obt serve`, packaging smoke tests). The `memory_keyring` autouse fixture gives every test a fresh, empty `MemoryKeyring`, accepted as a secure backend; set `fail_with` to simulate a locked keychain, `keyring.set_keyring(null.Keyring())` for "no keychain", and `backend_class("keyrings.alt.file")` or `FakeChainer([...])` for look-alike insecure backends and chainers. Tests that depend on where the key comes from delete `ANTHROPIC_API_KEY` themselves (live tests still see it). The "no leak" tests save a key through the API and the CLI, make failing requests that carry it, then search `caplog` records (DEBUG and up), every response body and every file of the data dir (`settings.yaml`, `project.sqlite`, `logs/obt.log`).
- Hypothesis profiles: `dev` (default) and `ci` (`derandomize=True`), selected with `HYPOTHESIS_PROFILE`. CI sets `HYPOTHESIS_PROFILE=ci`.

## The engine contract suite

`tests/contract/test_engine_contract.py` is parametrized over engine factories. Each factory provides:
- a successful engine
- an engine forced into rate-limit, auth-required, invalid-output and unavailable states

For `claude-subscription` and `anthropic-api`, these states come from a mocked SDK (`tests/engine_mocks.py`: a fake `claude_agent_sdk.query` and a fake `anthropic` client that use the SDKs' real message and exception types). For `fake`, they come from its modes. The factories live in `tests/contract/harnesses.py`.

For `codex-cli` and `gemini-cli`, they come from **stub executables**: `tests/fixtures/bin/fake_cli.py` (stdlib only) behind a generated wrapper named `codex` or `gemini` (`tests/helpers/stub_cli.py`). The stub prints scripted JSONL (event builders in `tests/helpers/cli_events.py`, recorded error runs in `tests/fixtures/engines/{codex,gemini}/*.jsonl`), writes the given stderr, exits with the given status or hangs, and records its argv, stdin, working directory, the files in it and a whitelist of environment variables, so tests check the lockdown flags and the isolated temp directory. The real `codex` or `gemini` is never run. For `ollama`, they come from an `httpx2.MockTransport` (`tests/helpers/ollama_mock.py`); no socket is opened. `run_cli` itself is tested against the same stub (`tests/unit/engines/test_subprocess_cli.py`): streaming, verbatim arguments, temp cwd, non-zero exit with stderr, and the process group (the stub plus a child it spawned) killed on timeout and on cancel. On Windows the wrapper is a `.cmd` batch file, like the shims npm installs, so the Windows CI job checks that the whole tree (`cmd.exe`, the stub and its child) is killed with `taskkill /T /F`; the Windows branch (`CREATE_NEW_PROCESS_GROUP`, the `taskkill` command) is also unit-tested on any OS by faking `sys.platform`.

Every engine must pass these checks:
- `translate` returns exactly the requested ids, and the texts pass placeholder validation
- usage is reported, or `None` if the engine lacks `reports_usage`
- vendor errors map to `RateLimited` (with `retry_after` when the vendor provides one), `AuthRequired`, `EngineUnavailable` and `InvalidOutput`
- malformed JSON, missing ids or broken placeholders raise `InvalidOutput`, never a partial result
- `health()` returns the right state for: not installed (skipped for `anthropic-api`, which has nothing to install separately), not logged in, ok
- no credential files are read; an autouse fixture (`tests/credential_guard.py`, also active in `tests/unit/engines/`) patches `open`, `io.open`, `os.open` and `Path.open` and fails before any path under `~/.claude`, `~/.codex` or `~/.gemini` is opened (the keychain itself is the in-memory one, see *Markers* above)
- cancellation (`asyncio.CancelledError`) propagates and leaves no orphan subprocess

New engines (E09) are only accepted once they pass this suite.

The opt-in smoke tests `test_live_claude_subscription_smoke` and `test_live_anthropic_api_smoke` live in `tests/contract/test_live_smoke.py` (`@pytest.mark.live`). The E09 engines' smoke tests (`test_live_codex_cli_smoke`, `test_live_gemini_cli_smoke`, `test_live_ollama_smoke`) also need a per-engine flag on top of `OBT_LIVE_TESTS=1`: `OBT_LIVE_CODEX=1`, `OBT_LIVE_GEMINI=1`, `OBT_LIVE_OLLAMA=1` (model: `OBT_LIVE_OLLAMA_MODEL`, default `gemma3`).

## The quality evaluation harness (E18-0)

`scripts/quality_eval.py` measures translation quality so that pipeline changes can be compared with less noise than a manual read. It is **opt-in and outside the test suite**: `run` and `judge` use real engines and cost tokens, so run them by hand. Its logic is in `src/openbooktranslation/evaluation/` (pure, typed, unit-tested in `tests/unit/evaluation/` with fake engines; the script's subcommands are tested there too, with a fake `obt` and a fake judge engine).

Samples: `scripts/quality_samples/manifest.yaml` lists six public-domain samples (`pinocchio_en`, `verwandlung_de`, `horla_fr`, `quijote_es`, `miserables_fr`, `ivan_ilich_ru`) with their target language; the EPUBs are not in the repository (pass their folder with `--samples`, files named `<sample>.epub`).

```bash
# 1. Translate every sample N times (an isolated --data-dir per run under OUT; logs and timings kept).
uv run python scripts/quality_eval.py run --samples DIR --out OUT \
    --engine anthropic-api --model claude-haiku-5-5 --preset quality --repeats 3 --label "e1f8dac haiku" \
    [--concurrency 2] [--only horla_fr,ivan_ilich_ru] [--extra-arg=--flag]

# 2. Deterministic probes (free, no noise): regexes per sample in scripts/quality_samples/probes/<sample>.yaml.
uv run python scripts/quality_eval.py probes --projects OUT

# 3. LLM judge (MQM): use a model stronger than the translator, and keep it fixed between comparisons.
uv run python scripts/quality_eval.py judge --projects OUT --engine anthropic-api --model claude-opus-5-5

# 4. Aggregate: OUT/report.md and OUT/report.json (mean and min-max over repeats, per book and total).
uv run python scripts/quality_eval.py report --out OUT
```

- `probes`, `judge` and `report` take any folder holding projects: the `--out` of `run`, or a folder of older projects (recognised by the `slug` in the manifest, as repeat 1). Add `--out OTHER` to keep their results away from the projects. Reading never writes to a project (nothing is migrated).
- A probe is `{id, block_id, must_match, must_not_match, note}`; `block_id` is a block id or `"*"` for every block. A new probe should come from an observed error, and be checked against runs that have it and runs that do not.
- The judge (`evaluation/judge.py`) sends chunks of source/translation pairs and gets MQM errors back (categories and weights: minor 1, major 5, critical 10). A chunk with an invalid answer is retried once, then reported as unjudged in the report. Errors and weighted points are given per 1000 source words.
- `run` skips runs that have a `runs/<run>.json` unless `--force`; `judge` skips judged runs unless `--force`.
- Compare two versions by running both with the same samples, repeats and judge. One repeat of one book is within the noise; use at least 3 repeats.

## Coverage

- Branch coverage on `src/openbooktranslation` must be **≥ 85%**. CI enforces it with `--cov-fail-under=85`.
- Coverage exclusions (`# pragma: no cover`) need a comment explaining why.
- Frontend: Vitest coverage is reported, without a hard gate in the MVP. Each screen gets at least one Playwright happy path.

## CI (GitHub Actions)

`ci.yml` runs on pull requests and on `main` after a merge, and can be started by hand (Actions → CI → Run workflow); a push to another branch runs nothing, so open a pull request (a draft is fine) to have a branch checked. Every job has a `timeout-minutes`. `main` is protected by a ruleset: changes go through a pull request whose checks pass, and it cannot be force-pushed or deleted.

| Job | Steps |
|---|---|
| `python` | `uv sync` → `ruff check` → `ruff format --check` → `pyright` → `pytest` (coverage gate) on Ubuntu with Python 3.12 and 3.13, and on Windows and macOS with Python 3.12 (pyright then checks each OS's `sys.platform` branches). Pull requests skip macOS (the most expensive minutes and the least reliable runners): it runs on `main`, by hand and in every release |
| `web` | `pnpm install` → `pnpm lint` (Prettier + oxlint) → `pnpm check` (`tsc -b`) → `vitest run` → `build` |
| `e2e` | needs `python` and `web`; builds the UI, installs Chromium, then runs `playwright test` against `obt serve --engine-override fake`; uploads `web/test-results/` when it fails |
| `epubcheck` | Java + epubcheck; `pytest -m epubcheck` |
| `pdf` | `uv sync --extra pdf` (CPU PyTorch); `OBT_PDF_TESTS=1 pytest -m pdf` (with epubcheck); the license test with the extra installed; caches the Hugging Face models |
| `package` | needs `python` and `web`; on Ubuntu and Windows: builds the UI, `uv build`, then `scripts/check_dist.py dist/` (the wheel has `server/static/index.html`, the scripts, styles and fonts it references, the console scripts; no `web/`, `node_modules`, tests or fixtures; the sdist has the `web/` sources and the built UI, and no local folders) and `scripts/wheel_smoke.py dist/` (clean venv: `obt --version`, `obt doctor --engine fake`, `obt translate book.md --engine fake --format pdf` writes a PDF, `obt serve --engine-override fake`, `GET /api/health` = 200 with the version, `GET /` = the UI's HTML, one of its scripts loads, Ctrl-C exits 0; on Windows, Ctrl-Break to the server's process group) |

`live` tests never run in CI.

The release workflow (`.github/workflows/release.yml`, on `v*` tags) calls this CI workflow first, then repeats the packaging checks with `--version <tag>` and runs the smoke test on Linux, macOS and Windows with Python 3.12 and 3.13, with `--expect-version <tag>`, before publishing. It also calls `installer-e2e.yml` (also started by hand): `installer-lint.yml` (shellcheck, PSScriptAnalyzer, a Windows PowerShell 5.1 parse), then on Ubuntu, macOS and Windows `scripts/installer_e2e.py` with two locally built wheels (`99.0.0` and `99.0.1`): install with the script, shortcuts present, `obt launch` + reuse + quit, run the script again, update to `99.0.1` through `POST /api/system/update/apply` (`UV_FIND_LINKS`), `obt uninstall --yes` keeps the data folder.

The e2e, epubcheck and pdf jobs run on Ubuntu only. Locally, `uv run pyright --pythonplatform Windows` (or `Darwin`) type-checks another OS's branches.

A `detect` job looks for `web/e2e/*.spec.ts` and for `mark.epubcheck` in `tests/`, and skips the `e2e` and `epubcheck` jobs when there is nothing to run (both run since E06 and E01).

A license test (`tests/test_licenses.py`) runs `pip-licenses` over the transitive runtime dependencies and fails on GPL/AGPL/LGPL, or on any license outside the ADR 0006 allowlist. pypdfium2's free-text license field is accepted as reviewed by hand in [ADR 0016](adr/0016-built-in-pdf-reader-pypdfium2.md). With the `pdf` extra installed, it also checks what the extra adds, against the licenses reviewed in [ADR 0007](adr/0007-pdf-import-via-docling-converted-to-epub.md).
