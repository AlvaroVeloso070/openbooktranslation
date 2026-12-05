# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). Versions come from git tags (`v0.1.0` → `0.1.0`); see [CONTRIBUTING.md](CONTRIBUTING.md#releasing).

## [Unreleased]

The first release (MVP). Rename this section to `## [0.1.0] - YYYY-MM-DD` before tagging `v0.1.0` (or `v0.1.0rc1` for a release candidate).

### Added

- **Books:** EPUB 2 and 3 (the XHTML is rewritten in place, so styles, fonts, images, links, footnotes and the table of contents survive), plain text and Markdown. DRM-protected EPUBs are rejected with a clear error.
- **Word books (DOCX):** translated in place, keeping run formatting, links, lists, tables and images. Export to DOCX or to EPUB.
- **PDF books** (optional `pdf` extra: `openbooktranslation[pdf]`): converted to EPUB at import with docling. Chapters come from the headings, running headers and page numbers are removed, footnotes go to the end of their chapter, and images are kept. Without the extra, a PDF is refused with `install openbooktranslation[pdf]`.
- **Engines:**
  - `claude-subscription`: your own Claude plan, through the official Claude Agent SDK and your logged-in `claude` CLI. OpenBookTranslation never reads or stores credentials.
  - `anthropic-api`: an Anthropic API key, found by the official SDK (`ANTHROPIC_API_KEY` or `ant auth login`).
  - `codex-cli`: your ChatGPT plan, through OpenAI's official Codex CLI (`codex exec`, read-only sandbox, no web search, none of your Codex settings). Sign in with `codex login`.
  - `gemini-cli`: Gemini through Google's official Gemini CLI, headless and tool-less (a paid Gemini API key or a Code Assist Standard/Enterprise license; Google AI Pro/Ultra sign-ins no longer work with the Gemini CLI).
  - `ollama`: local models served by Ollama (`OLLAMA_HOST`), with structured JSON output.
  - `fake`: for trying the interface and for tests.
  - The `claude`, `codex` and `gemini` commands are found outside `PATH` too, in the folders their installers normally use (so an app started from a menu or icon finds them), or where you point **Settings → Engines → Use a different location…** (`engines.<id>.cli_path` in `settings.yaml`). `obt doctor` shows where each was found.
  - **Guided engine setup** ([ADR 0012](docs/adr/0012-guided-engine-setup.md)): `obt engines install <engine>` installs the `claude`, `codex`, `gemini` or `ollama` tool with the vendor's official installer (it shows the exact command and the page that documents it, and asks first; Node.js first for the Gemini CLI); `obt engines login <engine> --open` opens the vendor's own sign-in in a terminal window; `obt doctor` suggests the install command of each missing tool. The same is available to the interface through new API routes, which only accept requests from the app itself: install plans and installs with a live log, the sign-in window, and Ollama model downloads with progress (`gemma3:4b` suggested first).
- **Pipeline:** `fast` and `quality` presets, editable as `pipeline.yaml` or in the interface; languages, model, effort, chunk size, context, style prompt and a glossary. Translations are checked for placeholders (inline formatting) and retried or split when the engine returns invalid output.
- **Quality stages** (on in the `quality` preset): an analysis before translating proposes glossary entries and style notes (`obt analyze`, or **Run analysis now**); free checks after each run flag broken formatting, odd lengths, untranslated text, unused glossary terms and stray markup (`obt qa`; language detection with the optional `qa` extra); an optional review pass lets the engine correct flagged parts, never your edits. Review filters by finding and shows the corrections as a diff.
- **Bilingual EPUB** export (EPUB and PDF books): each paragraph of the original followed by its translation (`--format bilingual-epub`).
- **EPUB exports ready for Kindle and Kobo:** the cover shows in the device library and fills the screen; page numbers (about 1850 characters per page) make Kindle show "Page x of y" instead of locations; EPUB 2 books become EPUB 3; complete table of contents, landmarks and metadata, and an identifier of their own. Choose your own cover with **Choose cover** on the Export screen or `obt export --cover`. Settings under `output.ereader` in `pipeline.yaml`.
- **Resumable jobs:** every block is tracked in a per-project SQLite database. A usage or rate limit pauses the job (with the reset time when the engine reports it); resume it later without resending finished work. Crashes and restarts are recovered.
- **Web interface** (`obt serve`, on `127.0.0.1` only): Library, Configure (with an engine health check), Run (live progress, pause, resume, cancel), Review (side-by-side editor with placeholder chips, retranslate a block), Preview (in-browser reader) and Export. Fonts and scripts are bundled; nothing is fetched from the internet.
- **Command line:** `obt translate`, `obt projects list|show|delete`, `obt export`, `obt analyze`, `obt qa`, `obt doctor`, `obt serve`, `obt version`.
- **Packaging:** one command runs everything: `uvx openbooktranslation serve`. The wheel ships the built interface, so Node.js is not needed.
- **Windows:** the tests and the wheel's install-and-serve check run on Windows in CI (and the tests on macOS). On Windows, a Codex or Gemini run that times out or is cancelled is stopped with its whole process tree, Ctrl-Break stops `obt serve` cleanly, and a busy port is never shared with another server.
- **Documentation:** a [user guide](docs/user-guide.md).

### Security

- The server binds to `127.0.0.1`, checks `Host` and `Origin`, limits upload sizes and sends a strict Content Security Policy. FastAPI's built-in OpenTelemetry support is switched off: there is no telemetry.

[Unreleased]: https://github.com/AlvaroVeloso070/openbooktranslation/commits/main
