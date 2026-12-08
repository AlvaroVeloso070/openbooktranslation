# OpenBookTranslation

> Read any book in your own language. Translate whole books on your own computer, with an AI you already use or a free model that runs offline.

**Website:** [openbooktranslation.app](https://openbooktranslation.app) (in English, Portuguese and Spanish)

OpenBookTranslation is a free, open-source app for people who want to **read** a book that was never translated into their language, or whose translation they cannot find. You add an EPUB, Word, PDF, text or Markdown book; it translates the whole book, keeps its layout (chapters, styles, images, footnotes, table of contents), and gives you back a file ready for your e-reader: an EPUB for Kindle, Kobo or any reading app, a PDF, or a bilingual edition with the original next to the translation.

The translation is done by an AI you choose:

- a plan you **already pay for**: your Claude subscription, your ChatGPT plan (through OpenAI's Codex CLI), or Gemini;
- an **Anthropic API key**, paid per use;
- or a **free model running on your own computer** with [Ollama](https://ollama.com): nothing leaves your machine, nothing to pay, no account.

Everything else stays on your computer: there is no account to create, no server of ours, no telemetry, and the app never sees your AI credentials.

**What it is for:** personal reading, study and your own texts. The result is a machine translation, a good first draft you can review and correct in the app, not a replacement for a professional translator.

---

## Status

**Alpha, version 0.3.0.** It is used to translate real books from start to end, on Linux, macOS and Windows, but it is young: expect rough edges, and file formats and settings may still change before 1.0. See [CHANGELOG.md](CHANGELOG.md) for what each release brought.

**Works well today**

- EPUB, Word (DOCX), plain text and Markdown books, in and out
- the Claude subscription, Anthropic API key and Codex (ChatGPT) engines
- long jobs that pause on a usage limit and resume later without losing work
- review and editing side by side, quality checks, a glossary and style notes
- EPUB export for Kindle and Kobo, PDF export, bilingual EPUB
- a one-line installer with a desktop icon, and the interface in English, Portuguese (Brazil) and Spanish

**Still rough**

- **PDF import.** Simple books (a single column of text) convert well. Columns, complex tables, many footnotes or scanned pages may not: check the chapters before translating. The optional [docling](https://github.com/docling-project/docling) extra adds OCR for scanned PDFs and better tables.
- **Small local models.** Ollama works end to end, but a model small enough for an ordinary laptop is slower and less accurate than the large cloud models (see [below](#free-and-offline-local-models-with-ollama)).
- **Gemini.** Google's Gemini CLI no longer accepts Google AI Pro/Ultra or free personal sign-ins; it needs a paid Gemini API key or a Gemini Code Assist license.

Where it is going next is tracked in [the epics](docs/epics/README.md). Ideas and bug reports are welcome as [GitHub issues](https://github.com/AlvaroVeloso070/openbooktranslation/issues).

---

## Features

- **The book stays a book.** EPUB XHTML is rewritten in place, so CSS, fonts, images, links, footnotes and the table of contents survive. Word books are translated in place too (export to DOCX or EPUB). TXT and Markdown are supported.
- **PDF import in every install.** A built-in reader turns a PDF into an EPUB: chapters from the bookmarks or the headings, paragraphs joined across columns and pages, running headers and page numbers removed, footnotes moved to the end of their chapter, figures kept, and the first page as the cover. Install `openbooktranslation[pdf]` for OCR and better tables with docling.
- **Quality stages:** an analysis before translating proposes a glossary and style notes; free checks after each run flag broken formatting, untranslated text, odd lengths and unused glossary terms; an optional LLM review corrects what was flagged, and marks the false alarms as fine, with its reason.
- **Configurable pipelines** with presets (`fast`, `quality`), editable in the interface or as YAML: languages, model, effort, chunk size, context, style instructions and glossary.
- **Translated titles.** When you add a book, the engine suggests its title and authors in your language (editable). The library shows them, and they go inside the exported files and name them: `Três Fábulas de Esopo - Esopo.epub`.
- **Export for any reader:** EPUB ready for Kindle and Kobo (cover, page numbers, complete table of contents), a PDF made with [Typst](https://typst.app/) (cover, title page, contents, A5 to Letter), or a bilingual EPUB. Use your own cover if you like.
- **Resumable jobs.** Every paragraph is tracked in SQLite. When you hit a usage limit the job pauses and tells you when it can continue; crashes and restarts are recovered.
- **Web interface on localhost:**
  - a library of covers; drop a book anywhere to add it
  - live progress with the speed and time left, the engine and model, and the book's settings
  - side-by-side review and editor, with the quality findings and the review's corrections as a diff
  - a reader: one page, two pages, or the original next to the translation
  - one settings window: themes, engines (each installed and signed in from there), defaults for new books
  - the interface in English, Portuguese (Brazil) or Spanish
- **A command line** for everything: `obt translate`, `obt export`, `obt analyze`, `obt qa`, `obt doctor`, …

| Translate | Review |
|---|---|
| ![The Translate screen: progress, time left, chapters and the quality stages](docs/images/translate.png) | ![The Review screen: the original and the translation side by side, with findings](docs/images/review.png) |
| **Preview** | **Library** |
| ![The reader: the original and the translation side by side](docs/images/preview-side-by-side.png) | ![The library of covers](docs/images/library.png) |

---

## Choose your AI

The engines are interchangeable: each book has its own, and you can switch at any time (a paused book resumes with the new one). On the first start, a setup assistant asks which AI you already use, installs its official tool and opens the vendor's own sign-in; **Settings → Engines** (or `obt engines install` and `obt engines login`) does the same later.

| Engine | For whom | What you need | Where your text goes |
|---|---|---|---|
| **Claude subscription** | Claude Pro or Max subscribers | the official `claude` CLI, signed in by you | Anthropic, under your plan |
| **Anthropic API key** | pay per use | a key from the [Claude Console](https://platform.claude.com/), kept in your OS keychain | Anthropic, billed to your key |
| **Codex CLI** | ChatGPT subscribers | OpenAI's official `codex` CLI, signed in by you | OpenAI, under your plan |
| **Gemini CLI** | Gemini API or Code Assist users | Google's official `gemini` CLI, with a paid Gemini API key or a Code Assist Standard/Enterprise license | Google |
| **Ollama** | anyone, free and offline | [Ollama](https://ollama.com) and a model (the app installs both) | nowhere: it stays on your computer |

OpenBookTranslation **never asks for, reads, stores or forwards your credentials.** The subscription engines only run the vendor's own unmodified tool, which signs in by itself. The one exception is an Anthropic API key you choose to save in the app: it goes to your system's keychain, never to the app's files ([ADR 0010](docs/adr/0010-api-key-in-os-keychain.md)). The [user guide](docs/user-guide.md#4-choose-an-engine) covers each engine step by step.

### Free and offline: local models with Ollama

With [Ollama](https://ollama.com), the translation runs on your own computer: the book never leaves it, there is nothing to pay, no account and no usage limit. It is also the way to translate without an internet connection.

The app takes care of the setup:

- **Installs Ollama** with its official installer (**Install…** in Settings → Engines, or `obt engines install ollama`), and **starts it** when a translation needs it.
- **Downloads models** with progress and a cancel button: `gemma4:e4b` (about 6.6 GB) is suggested and was checked on a whole book; any model from the [Ollama library](https://ollama.com/library) can be downloaded by name (for example `qwen3:8b`).
- **Adapts to small models:** the context window grows with each request up to the model's limit; the book analysis is split into shorter requests, so a small model finds many more glossary terms; a paragraph whose formatting the model broke is retried alone while the rest is kept.
- **Frees the memory** when you quit: the models it used are unloaded from Ollama.

What to expect: the speed depends on your hardware (a GPU helps a lot), a larger model translates better but needs more memory, and a model that fits an ordinary laptop is below the large cloud models. The quality checks and the review screen help you find and fix what it got wrong. Set `OLLAMA_HOST` to use an Ollama running on another machine. Details are in the [user guide](docs/user-guide.md#ollama-local-models).

### Using your Claude subscription

1. Install Claude Code (the official `claude` CLI) and sign in **yourself** by running `claude` and then `/login` (or use **Install…** and **Open sign-in window** in the app).
2. In OpenBookTranslation, choose the **Claude (subscription)** engine. The app calls the official Claude Agent SDK, which runs your unmodified `claude` binary under your own account.
3. Usage counts against your plan's limits. A full book is a large job: expect it to span several usage windows on smaller plans. Jobs pause and resume for exactly this reason.

Anthropic's terms allow an end user to sign in to the unmodified Claude Code binary with their own subscription. They do not allow third-party apps to offer claude.ai login or to handle subscription tokens. OpenBookTranslation is built to stay on the right side of that line. These terms have changed before; see [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance). That is why the **Anthropic API key** engine, and the other engines, are first-class alternatives.

OpenBookTranslation is an independent project. It is not affiliated with or endorsed by Anthropic, OpenAI, Google or Ollama. It is "Powered by Claude" when you use a Claude engine.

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
# or free and offline, with a local model (Ollama installed and the model downloaded):
uvx openbooktranslation translate my-book.epub --to pt-BR --engine ollama --model gemma4:e4b
# try the interface without any account (the fake engine):
uvx openbooktranslation serve --engine-override fake
```

`uvx openbooktranslation doctor` checks your setup. The [user guide](docs/user-guide.md) covers choosing an engine, the whole translation flow, troubleshooting and where your data lives.

Development setup: see [CONTRIBUTING.md](CONTRIBUTING.md).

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
                                  │                                  Ollama     │
                                  │ Project folder + SQLite          (local)    │
                                  └─────────────────────────────────────────────┘
```

Pipeline: **ingest → normalize → (analyze) → chunk → translate → (review) → rebuild**. Details are in [docs/architecture.md](docs/architecture.md).

**Stack:** Python 3.12+ with FastAPI, SQLite and lxml on the server; a React + TypeScript single-page app (Vite, Tailwind CSS, shadcn/ui) built into the package, so running it needs no Node.js; [foliate-js](https://github.com/johnfactotum/foliate-js) for the reader.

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

## Support the project

OpenBookTranslation is free, and always will be. It is built in the open; if it brought you a book you could not read before, a coffee helps keep it going.

[![Buy me a coffee](https://img.buymeacoffee.com/button-api/?text=Buy%20me%20a%20coffee&emoji=&slug=veloso.dev&button_colour=FFDD00&font_colour=000000&font_family=Cookie&outline_colour=000000&coffee_colour=ffffff)](https://buymeacoffee.com/veloso.dev)

Other ways to help: star the project, [report a problem](https://github.com/AlvaroVeloso070/openbooktranslation/issues), or translate a public-domain classic and share how it went.

## License

[Apache License 2.0](LICENSE).
