# OpenBookTranslation

> Local-first, open-source pipelines for translating whole books with the LLM subscriptions you already pay for.

OpenBookTranslation runs on your own machine. You pick a book, preview it, tune a translation pipeline in a web interface, and get back a translated (or bilingual) EPUB, or a PDF. It keeps the original layout, styles, images and footnotes. The LLM work goes through engines you already have access to. The first one is **your own Claude subscription**, through the official Claude Agent SDK. An Anthropic API key works too.

**Status:** pre-alpha. It works: EPUB, text, Markdown, Word and PDF books, the Claude subscription, API key, Codex CLI, Gemini CLI and Ollama engines, quality stages, resumable jobs and the web interface. More is planned; see [the epics](docs/epics/README.md).

---

## Features

### MVP
- **EPUB in, EPUB out.** The original XHTML is rewritten in place, so CSS, fonts, images and links survive. TXT and Markdown are also supported.
- **Word and PDF.** DOCX books are translated in place (you get a DOCX back, or an EPUB). PDFs are converted to EPUB when you import them, by a built-in reader (chapters from the bookmarks or the headings, figures kept as pictures). For scanned PDFs (OCR) and complex layouts, the optional extra adds [docling](https://github.com/docling-project/docling): `uv tool install 'openbooktranslation[pdf]'`.
- **Configurable pipelines** with presets (`fast`, `quality`), editable in the UI or as YAML.
- **Quality stages:** a glossary and style analysis before translating, QA checks and an optional LLM review pass after, and a bilingual EPUB output.
- **PDF export** for every book, made with [Typst](https://typst.app/) inside the app: cover, title page, table of contents, page sizes from A5 to Letter.
- **Translated titles.** The engine suggests the book's title and authors in your language (editable). They go inside the EPUB, Word and PDF files and name them: `Três Fábulas de Esopo - Esopo.epub`.
- **Engines:**
  - your Claude subscription, through the Claude Agent SDK and your logged-in `claude` CLI
  - Anthropic API key
  - your ChatGPT plan, through OpenAI's official Codex CLI (`codex exec`)
  - Gemini, through Google's official Gemini CLI (a paid Gemini API key or a Code Assist Standard/Enterprise license)
  - local models through Ollama
  - a fake engine for development and tests
- **Resumable jobs.** Every segment is tracked in SQLite. When you hit a usage limit, the job pauses; resume it later without losing work.
- **Web UI on localhost:**
  - a library of covers; drop a book anywhere to add it
  - live progress with the time left, the engine and model, and the book's settings (languages, glossary, style prompt, quality stages)
  - side-by-side review and editor, with the quality findings ("mark as fine") and the review's corrections
  - a reader: one page, two pages, or the original next to the translation
  - export for any reading app, Kindle or Kobo, or as a PDF, with your own cover
  - one settings window: themes, engines (and the Anthropic API key, kept in your OS keychain), defaults for new books
  - the interface in English, Portuguese or Spanish

### Later
- More interface languages

---

## How it works

```
 Browser (localhost)                       Your machine
┌─────────────────────────────┐   ┌─────────────────────────────────────────────┐
│ Library · Translate         │   │ FastAPI ──► Job runner ──► Pipeline stages  │
│ Review · Preview · Export   │◄─►│                            │                │
└─────────────────────────────┘   │                            ▼                │
                                  │                         Engine adapter      │
                                  │   ┌───────────────┬────────┴──────────┐     │
                                  │   ▼               ▼                   ▼     │
                                  │ claude CLI     Anthropic API     codex CLI, │
                                  │ (your login)   (your key)        gemini CLI,│
                                  │                                  gemini,    │
                                  │ Project folder + SQLite          ollama     │
                                  └─────────────────────────────────────────────┘
```

Pipeline: **ingest → normalize → (analyze) → chunk → translate → (review) → rebuild**. Details are in [docs/architecture.md](docs/architecture.md).

**Stack:** Python 3.12+ with FastAPI, SQLite and lxml on the server; a React + TypeScript single-page app (Vite, Tailwind CSS, shadcn/ui) built into the package, so running it needs no Node.js; [foliate-js](https://github.com/johnfactotum/foliate-js) for the reader.

| Translate | Review |
|---|---|
| ![The Translate screen: progress, time left, chapters and the quality stages](docs/images/translate.png) | ![The Review screen: the original and the translation side by side, with findings](docs/images/review.png) |
| **Preview** | **Library** |
| ![The reader: the original and the translation side by side](docs/images/preview-side-by-side.png) | ![The library of covers](docs/images/library.png) |

---

## Using your Claude subscription

OpenBookTranslation **never asks for, reads, stores or forwards your Claude credentials.**

1. Install Claude Code (the official `claude` CLI) and sign in **yourself** by running `claude` and then `/login`.
2. In OpenBookTranslation, choose the **Claude (subscription)** engine. The app calls the official Claude Agent SDK, which runs your unmodified `claude` binary under your own account.
3. Usage counts against your plan's limits. A full book is a large job: expect it to span several usage windows on smaller plans. Jobs pause and resume for exactly this reason.

Anthropic's terms allow an end user to sign in to the unmodified Claude Code binary with their own subscription. They do not allow third-party apps to offer claude.ai login or to handle subscription tokens. OpenBookTranslation is built to stay on the right side of that line. These terms have changed before; see [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance). That is why the **Anthropic API key** engine is a first-class alternative.

OpenBookTranslation is an independent project. It is not affiliated with or endorsed by Anthropic. It is "Powered by Claude" when you use a Claude engine.

---

## Quick start

Paste one line into a terminal. On **Linux and macOS**:

```bash
curl -LsSf https://github.com/AlvaroVeloso070/openbooktranslation/releases/latest/download/install.sh | sh
```

On **Windows** (PowerShell):

```powershell
powershell -ExecutionPolicy Bypass -c "irm https://github.com/AlvaroVeloso070/openbooktranslation/releases/latest/download/install.ps1 | iex"
```

The installer brings [uv](https://docs.astral.sh/uv/) (which installs Python for you; no Node.js needed), installs the app with `uv tool install`, adds **OpenBookTranslation** to your app menu and desktop, and opens it in your browser. Run it again to upgrade; `obt uninstall` removes it and keeps your books.

Prefer the terminal? With [uv](https://docs.astral.sh/uv/getting-started/installation/) installed you can run it without installing:

```bash
uvx openbooktranslation serve      # opens http://127.0.0.1:<port> in your browser
# or, headless:
uvx openbooktranslation translate my-book.epub --to pt-BR --engine claude-subscription
# try the interface without any account (the fake engine):
uvx openbooktranslation serve --engine-override fake
```

`uvx openbooktranslation doctor` checks your setup. The [user guide](docs/user-guide.md) covers choosing an engine, the whole translation flow, troubleshooting and where your data lives.

Development setup: see [CONTRIBUTING.md](CONTRIBUTING.md).

---

## Documentation

| Document | What it covers |
|---|---|
| [docs/user-guide.md](docs/user-guide.md) | Installing, choosing an engine, translating a book, troubleshooting, backups |
| [CHANGELOG.md](CHANGELOG.md) | What changed in each release |
| [docs/case-study.md](docs/case-study.md) | Why Python, which libraries, and how the subscription engine is allowed to work |
| [docs/architecture.md](docs/architecture.md) | Components, domain model, pipeline, engines, storage, API, UI |
| [docs/testing.md](docs/testing.md) | Test strategy and the mandatory test policy |
| [docs/adr/](docs/adr/) | Architecture decision records |
| [docs/epics/README.md](docs/epics/README.md) | Implementation plan split into epics |
| [CLAUDE.md](CLAUDE.md) | Instructions for AI coding sessions working on this repo |

## Please translate responsibly

Translate books you have the right to translate: public-domain works, your own texts, or books for personal use where your local law allows it. Do not use this tool to distribute copyrighted translations. DRM-protected files are not supported.

## License

[Apache License 2.0](LICENSE).
