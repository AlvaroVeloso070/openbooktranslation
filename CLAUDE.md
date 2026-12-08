# CLAUDE.md: working on OpenBookTranslation

This file is the entry point for AI coding sessions (and a quick brief for humans).

## Project in one paragraph

OpenBookTranslation is a local-first, open-source tool that translates whole books with LLMs the user already subscribes to.

- **Stack:**
  - Python 3.12+ with `uv`
  - FastAPI backend serving a static React + shadcn/ui frontend (Vite) on `127.0.0.1` ([ADR 0009](docs/adr/0009-frontend-react-shadcn.md))
  - SQLite per project
  - EPUB handled with `zipfile` + `lxml`
- **Engines** are pluggable adapters. The MVP engines are the user's Claude subscription (through `claude-agent-sdk`) and an Anthropic API key; E09 added the Codex CLI, the Gemini CLI (both driven through `engines/subprocess_cli.py`) and Ollama.
- **Before writing code, read:**
  - [docs/architecture.md](docs/architecture.md)
  - [docs/testing.md](docs/testing.md)
  - the epic you are implementing in [docs/epics/](docs/epics/README.md)

## Language

Everything in this repository is written in **English**: code, identifiers, comments, docs, commit messages.

The web UI speaks English, Portuguese (Brazil) and Spanish ([ADR 0015](docs/adr/0015-web-ui-translations.md)). Its text lives in typed catalogs in `web/src/i18n/messages/`: write the English and add the Portuguese and Spanish in the same change (a missing key is a type error). Never hard-code UI text in components; read it with `useT()` (or `getT()` outside React).

## Non-negotiable rules

1. **Tests are mandatory.**
   - Write tests with or before the code. A story or epic is not done without its tests; see the *Required tests* section of each epic.
   - Never delete or weaken a test to make it pass. Fix the code, or explain why the test was wrong.
   - The default test run makes **no network calls and no real LLM calls**. Use `FakeEngine` and mocked SDK clients. Real-engine tests carry `@pytest.mark.live` and are opt-in.
   - Keep the coverage gate (≥ 85% branch coverage on `src/`) green.
2. **Never touch LLM credentials.**
   - Do not read, parse, copy, store, log or forward Claude, OpenAI or Google credential files or OAuth tokens (e.g. `~/.claude/`, `~/.codex/auth.json`).
   - The subscription engine only invokes the official SDK or CLI, which authenticates on its own.
   - API keys come from the environment, the official SDK's own credential resolution, or the OS keychain where the user saved the Anthropic API key through our UI or CLI (`keyring`, [ADR 0010](docs/adr/0010-api-key-in-os-keychain.md)). Never from our files, never logged, never returned by the API.
   - Tests never touch the real keychain (an in-memory backend is installed for the whole run).
   - See [ADR 0002](docs/adr/0002-llm-engines-via-user-owned-cli-no-credentials.md).
3. **Local only.** The server binds to `127.0.0.1` by default. No telemetry.
4. **Branding.** Do not name or brand anything "Claude Code". "Powered by Claude" is fine.
5. **Licensing.** The project is Apache-2.0. Do not add AGPL or GPL dependencies (e.g. `ebooklib`, `PyMuPDF`) without a new ADR.

## Commands

These work since epic E00. `obt serve` and the Playwright specs become functional with E05/E06.

```bash
uv sync                              # install deps (incl. dev group)
uv run pytest                        # unit + integration tests, coverage gate
uv run pytest -m live                # opt-in real-engine smoke tests (needs OBT_LIVE_TESTS=1)
uv run pytest -m epubcheck           # opt-in EPUB validation (needs Java + epubcheck)
uv sync --extra pdf                  # optional PDF support (docling, CPU PyTorch; ~1 GB)
OBT_PDF_TESTS=1 uv run pytest -m pdf # opt-in real docling conversions (needs the pdf extra)
OBT_EMBED_TESTS=1 uv run pytest -m embed  # opt-in real embedding models (E17; embed extra is in the dev group)
uv run python scripts/embedding_spike.py --ollama bge-m3 --onnx paraphrase-multilingual-minilm-l12-v2  # E17-0 model spike
uv run ruff check . && uv run ruff format --check .
uv run pyright
uv run pre-commit install            # once per clone: ruff + hygiene hooks on commit
uv run obt --help                    # CLI
uv run obt serve                     # web UI (after E05/E06)

pnpm -C web install
pnpm -C web lint                     # prettier + oxlint
pnpm -C web check                    # tsc (types)
pnpm -C web test                     # Vitest
pnpm -C web test:e2e                 # Playwright (starts `obt serve` with the fake engine)
pnpm -C web gen:api                  # regenerate API types from web/src/lib/api/openapi.json
pnpm -C web build                    # builds into src/openbooktranslation/server/static
uv build                             # sdist + wheel with the built UI (see CONTRIBUTING.md#building-the-package)
uv run python scripts/check_dist.py dist/ && uv run python scripts/wheel_smoke.py dist/
```

Running a subset of tests by path (e.g. `uv run pytest tests/unit/test_cli.py`) trips the coverage gate; add `--no-cov` for quick loops. Marker-selected runs (`-m ...`) drop the gate automatically.

## Code conventions

- **Layout:** `src/` layout with package `openbooktranslation`. Tests live in `tests/`, mirroring the package structure.
- **Types:**
  - type hints everywhere; pyright in `strict` mode for `src/`
  - pydantic v2 models for data crossing boundaries (config, API, engine requests and results)
- **Async:** async I/O for engines, pipeline and server. Pure functions for parsing and segmenting.
- **Errors:** typed exceptions; no bare `except`. Engines raise the errors defined in `engines/errors.py`.
- **Logging:** `logging` with module loggers. Never log prompts that contain whole chapters at INFO level, and never log anything that looks like a credential.
- **Dependencies:** add them with `uv add`. Keep the core lightweight; heavy optional deps (e.g. `docling`) go in extras.

## Working on an epic

1. Read `docs/epics/README.md` to check dependencies and status, then read the epic file.
2. Implement the stories in order. Each story's acceptance criteria and the epic's **Required tests** define done.
3. Meet the global **Definition of Done** in `docs/epics/README.md`.
4. Update docs and ADRs if behaviour or decisions changed. Tick the epic's checklist and update its status in the index table.
5. Do not start work belonging to a later epic. Note follow-ups in the epic file instead.
