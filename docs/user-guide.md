# User guide

OpenBookTranslation translates whole books on your own computer, with an LLM you already have access to. This guide takes you from installing it to exporting your first translated book.

**Contents**

1. [What you need](#1-what-you-need)
2. [Install uv](#2-install-uv)
3. [Run the app](#3-run-the-app)
4. [Choose an engine](#4-choose-an-engine)
5. [Translate a book](#5-translate-a-book)
6. [The command line](#6-the-command-line)
7. [Troubleshooting](#7-troubleshooting)
8. [Where your data lives, and backups](#8-where-your-data-lives-and-backups)
9. [Privacy](#9-privacy)
10. [Please translate responsibly](#10-please-translate-responsibly)
11. [What comes next](#11-what-comes-next)

## 1. What you need

- A computer running Linux or macOS. Windows should work but is not tested yet.
- [uv](https://docs.astral.sh/uv/), which installs Python and the app for you. You do not need to install Python or Node.js yourself.
- One translation engine:
  - your **Claude subscription** (Pro or Max), through the official `claude` command-line tool, or
  - an **Anthropic API key**, or
  - nothing at all, if you only want to try the interface with the built-in **fake** engine.
- A book: EPUB (without DRM), Word (`.docx`), PDF (with the optional [PDF support](#pdf-books)), plain text (`.txt`) or Markdown (`.md`).

## 2. Install uv

On Linux and macOS:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

On Windows (PowerShell):

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Other ways to install it (Homebrew, WinGet, pipx) are listed in the [uv documentation](https://docs.astral.sh/uv/getting-started/installation/). Open a new terminal afterwards, so that `uv` and `uvx` are on your `PATH`.

## 3. Run the app

```bash
uvx openbooktranslation serve
```

The first run downloads the app and its dependencies, which takes a minute. Then it prints the address it listens on and opens it in your browser:

```
OpenBookTranslation is running at http://127.0.0.1:53817/ (press Ctrl-C to stop)
```

Press **Ctrl-C** in the terminal to stop it. A translation that was running is recovered the next time you open the book; nothing that was already translated is lost.

Useful options:

| Option | What it does |
|---|---|
| `--port 8765` | Use a fixed port, so the address stays the same between runs (default: any free port) |
| `--no-browser` | Do not open the browser |
| `--auto-resume` | Resume paused translations by themselves when a usage limit resets (see [Usage limits](#usage-limits-and-rate-limits)) |
| `--engine-override fake` | Demo mode: every translation runs on the fake engine, whatever the book is configured with |

**Install it as a command** (optional). If you use it often, install it once; this puts `obt` on your `PATH`:

```bash
uv tool install openbooktranslation
obt serve
```

**Update.** `uvx openbooktranslation@latest serve` runs the newest release. With `uv tool install`, run `uv tool upgrade openbooktranslation`.

**Check your setup** at any time with `obt doctor` (or `uvx openbooktranslation doctor`). It prints the version, your data folder, whether the `claude` CLI was found, and the health of every engine with a hint when something is missing. The Claude subscription and Gemini CLI checks send one tiny request; `obt doctor --engine anthropic-api` (or any other engine id: `codex-cli`, `gemini-cli`, `ollama`, `fake`) checks a single engine.

## 4. Choose an engine

An *engine* is what does the translating. You pick it per book, in the **Configure** screen. OpenBookTranslation **never asks for, reads, stores or forwards your credentials**: each engine signs in through its vendor's own official tool. You never paste a password or a token into this app.

### Claude subscription

Uses the Claude plan you already pay for, through the official Claude Agent SDK and your own `claude` CLI.

1. Install Claude Code (the official `claude` CLI); see [the Claude Code setup guide](https://code.claude.com/docs/en/setup).
2. In a terminal, run `claude`, then type `/login` and sign in with your Claude account **yourself**. Then leave Claude Code (`/exit`).
3. In OpenBookTranslation, open a book's **Configure** screen and choose **Claude (your subscription)**. The **Check** button confirms that it works; it sends one tiny request with your plan.

Things to know:

- **Usage limits.** Translation counts against your plan's usage limits, like any other use of Claude. A whole book is a large job: on smaller plans, expect it to span several usage windows. When the limit is reached, the translation **pauses** and tells you when it can continue; see [Usage limits](#usage-limits-and-rate-limits).
- **Parallel requests.** Keep *Parallel requests* at 1 or 2 with a subscription. More requests at once only reach the limit sooner.
- **Terms.** Anthropic's terms allow you to sign in to the unmodified Claude Code binary with your own subscription. OpenBookTranslation only runs that binary, under your account; it never offers its own Claude login or handles your tokens. These terms have changed before; see [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance). If they change again, the API key engine below is the alternative.

### Anthropic API key

Uses the Anthropic API, billed per use to your [Claude Console](https://platform.claude.com/) account.

Give the official Anthropic SDK your credentials in one of the ways it supports, **before** you start `obt serve`:

- sign in with the `ant` CLI: `ant auth login`, or
- set the `ANTHROPIC_API_KEY` environment variable in the terminal you start the app from.

The SDK finds the credentials by itself; OpenBookTranslation stores nothing. Then choose **Anthropic API** in **Configure**. Its **Check** button verifies the credentials and the model without spending tokens.

### OpenAI Codex CLI (your ChatGPT plan)

Uses your ChatGPT plan (or an OpenAI API key you gave the Codex CLI) through OpenAI's official Codex CLI.

1. Install the Codex CLI (`npm install -g @openai/codex`; see [the Codex docs](https://developers.openai.com/codex/cli)) and make sure `codex` is on your `PATH`.
2. In a terminal, run `codex login` and sign in **yourself**.
3. In **Configure**, choose **OpenAI Codex CLI**. Set the model to `default` to use the model Codex picks, or to a model your sign-in can use. The **Check** button runs `codex login status`; it spends nothing.

Each chunk is one non-interactive `codex exec` run in an empty temporary folder, with a read-only sandbox, no web search and none of your Codex settings, rules or `AGENTS.md` files. Usage counts against your plan's Codex limits; when they are reached, the translation pauses like with Claude.

### Gemini CLI

Uses Google's Gemini models through Google's official Gemini CLI.

Since 18 June 2026 the Gemini CLI **no longer works with Google AI Pro/Ultra or free personal Google sign-ins** (Google moved those users to its Antigravity CLI, which OpenBookTranslation does not support yet). It still works with:

- a **paid Gemini API key**: set `GEMINI_API_KEY` in the terminal you start `obt serve` from, or
- a **Gemini Code Assist Standard or Enterprise** license: sign in once by running `gemini` yourself.

Install it with `npm install -g @google/gemini-cli` (see [geminicli.com](https://geminicli.com)). In **Configure**, choose **Gemini CLI**; set the model to `auto` (the default), `pro`, `flash` or a full model name. The **Check** button sends one tiny request.

Each chunk is one headless `gemini` run in an empty temporary folder, with no tools, extensions, MCP servers or `GEMINI.md` memory, and OpenBookTranslation's own instructions as the system prompt.

### Ollama (local models)

Translates with a model running on your own computer, through [Ollama](https://ollama.com). Nothing leaves your machine, and there is nothing to pay; the quality depends on the model you pick and the speed on your hardware.

1. Install Ollama and start it (the app, or `ollama serve`).
2. Download a model, for example `ollama pull gemma3`. Larger models translate better but need more memory.
3. In **Configure**, choose **Ollama (local models)** and set the model to the model's name (`gemma3`, `qwen3:14b`, …). The **Check** button lists the models you have installed.

OpenBookTranslation talks to `http://127.0.0.1:11434`; set `OLLAMA_HOST` (as for the `ollama` command) if your Ollama listens elsewhere. It asks for a 16k-token context window so that a chunk and its answer fit. Keep *Parallel requests* at 1 unless your Ollama is set up to serve several requests at once.

### Fake (for trying the interface)

The **Fake (testing)** engine needs no account. It "translates" by putting the target language in front of the original text (`[pt-BR] Once upon a time…`), so you can try the whole flow (import, run, review, export) for free.

To try everything without changing a book's engine, start the app in demo mode: `uvx openbooktranslation serve --engine-override fake`.

## 5. Translate a book

The app has a **Library**, and five screens per book: **Configure → Run → Review → Preview → Export**.

### Import

![The Library screen](images/library.png)

1. In the **Library**, choose the language to translate into (a language tag such as `pt-BR`, `es`, `de` or `ja`; the field shows its name).
2. Choose a preset: `fast` (quicker, cheaper) or `quality` (higher effort, plus the [quality stages](#quality-stages): an analysis before translating and a review after). You can change every setting later.
3. Drop the book on the page, or click **Choose a file**.

The file is copied into a new project; the original on your disk is never changed. Each book appears in the library with its progress.

#### PDF books

A PDF has no chapters or paragraphs to translate in place, so the app converts it to an EPUB when you import it, with [docling](https://github.com/docling-project/docling) (MIT). It finds the chapters from the headings, drops the running headers and page numbers, moves footnotes to the end of their chapter, and keeps the pictures with their captions. From then on the book is an EPUB: you preview, translate and export it like any EPUB.

PDF support is an optional extra, because docling and the PyTorch library it runs on take about 1 GB:

```bash
uvx --from 'openbooktranslation[pdf]' obt serve         # run it once with PDF support
uv tool install 'openbooktranslation[pdf]'              # or install it with PDF support
```

Without it, importing a PDF says `install openbooktranslation[pdf]`. On Linux, PyTorch from PyPI comes with NVIDIA's GPU libraries (several GB more); uv's [PyTorch guide](https://docs.astral.sh/uv/guides/integration/pytorch/) shows how to install the CPU-only build instead, which is all the app needs.

The first conversion downloads docling's layout models from Hugging Face (a few hundred MB, once). A conversion takes a few seconds per page on an ordinary computer, so a long book can take several minutes. The command line shows the pages as they are converted. Scanned pages are read with OCR (RapidOCR), with docling's default settings. Check the converted book in **Preview** before you translate: tables, formulas and complex layouts may need fixes, which you can make in the original PDF or by editing the EPUB.

#### Word books

A Word book (`.docx`) is translated in place: you get a `.docx` back, with the same styles, fonts, lists, tables, images and links. Each top-level heading (or the document title) starts a new part in Review. You can also export it as an EPUB. Headers, footers, footnotes, comments and text boxes are not translated yet. The original Word file cannot be shown in **Preview**: download it, or build an EPUB export to read the translation in the browser.

### Configure

![The Configure screen](images/configure.png)

- **Languages:** the original language (`auto` reads it from the book) and the language to translate into.
- **Engine:** see [Choose an engine](#4-choose-an-engine). **Model** and **Effort** apply to the chosen engine.
- **Translation:** apply a preset, the chunk size (how much text goes into one request), how many previous paragraphs are sent along for context, the output format, and free-form **style instructions** (for example "keep the archaic tone; translate idioms naturally").
- **Quality:** see [Quality stages](#quality-stages) below. The **Bilingual EPUB headings** setting (EPUB books) chooses "Original / Translation" or the translation only for headings and the table of contents.
- **Glossary:** terms and how to translate them (names, places, invented words). Entries are sent only with the parts of the book where the term occurs. Entries proposed by the analysis are marked **From the analysis**.

Click **Save settings**. Settings you change later apply to the next run, or when you resume a paused one.

### Quality stages

The `quality` preset turns these on; each one is a switch in the **Quality** section of Configure.

- **Analyze the book first.** Before the first run, one request reads the headings and the opening of every chapter and proposes glossary entries (names, places, key terms) and **style notes** (tone, register, how characters address each other). New entries are added to the glossary, marked **From the analysis**; your own entries are never changed. The style notes are sent with every translation request; edit them as you like. **Run analysis now** runs it at once (save your changes first), so you can review the glossary before translating.
- **Check the translation.** After each run, free checks (no engine requests) flag parts that need a look: broken formatting markers, a translation much shorter or longer than the original, text left untranslated, glossary terms not used, and stray JSON or markup. They show in Review. Detecting untranslated text by language needs the optional `qa` extra (see below); without it, only text identical to the original is flagged.
- **Let the engine correct its translation.** Then the engine gets the flagged parts (or every part, with **Blocks to send: Every block**) with what the checks found, and may return corrections. A correction is kept only when its formatting is intact, and your own edits are never touched. This costs extra requests.

To detect untranslated text by language, install the app with the `qa` extra (about 300 MB, for the language models): `uvx --from 'openbooktranslation[qa]' openbooktranslation serve`, or `uv tool install 'openbooktranslation[qa]'`.

### Run

![The Run screen](images/run.png)

Click **Start translating**. The screen shows live progress for the book and for each chapter, the tokens used, and any parts that failed. With the quality stages on, a **Quality** panel shows the analysis and the review as they run, and how many findings the checks left.

- **Pause** lets the requests in flight finish, then stops. **Resume** continues where it stopped.
- **Cancel** stops the run the same way. Everything already translated is kept; **Start a new run** continues with what is left.
- Finished parts are never sent again: closing the browser, stopping the app or a crash loses nothing.
- If a part of the book cannot be translated (the engine refused it, or kept returning broken formatting), it is listed under **Failed chunks**, with a **Retry** button. The rest of the book goes on.

### Review

![The Review screen](images/review.png)

Read the translation next to the original, chapter by chapter. Filter by status (failed, edited, pending).

- **Edit** a translation in place. Formatting such as italics, links and footnote markers appears as small chips (`em`, `/em`); keep them around the right words. The editor checks them before saving.
- **Retranslate** sends one paragraph to the engine again.
- Your edits are marked **Edited** and are never overwritten by a run.
- The **Quality** filter shows the paragraphs the checks flagged (all of them, or one kind of finding) or the ones the engine corrected. Findings appear under the translation; **Corrected by the review** opens what changed (removed words struck through, added words underlined). Editing or retranslating a paragraph clears its findings, and checks it again when **Check the translation** is on.

### Preview

![The Preview screen](images/preview.png)

Read the book as a reader will see it: the original, or your latest export.

### Export

![The Export screen](images/export.png)

Choose a format and click **Build export**, then **Download**. EPUB books (and PDFs, which become EPUBs at import) export to EPUB, with the original layout, styles, images, links and footnotes, or to a **Bilingual EPUB**: each paragraph of the original followed by its translation (in a slightly different style), for language learners. Word books export to Word or EPUB. Text and Markdown books export to their own format. Parts that are not translated yet keep the original text, and the export tells you how many there are.

Exports are also saved in the book's project folder (`output/`), see [Where your data lives](#8-where-your-data-lives-and-backups).

#### Reading on Kindle and Kobo

Every EPUB export (also the bilingual one, and EPUBs made from Word books) is prepared for e-readers:

- **Cover.** The book's cover is found and fixed so that it shows in the device library and fills the screen. Click **Choose cover** on the Export screen (or use `obt export --cover my-cover.jpg`) to use your own image, for example for a Word or PDF book that has no cover. It is kept with the book and used by every later export; **Remove cover** goes back to the book's own. JPEG, PNG, WebP or GIF, up to 20 MB. Big or unusual images are converted for you.
- **Pages instead of locations.** The export lists page numbers, about 1850 characters per page (the size Kindle uses), and every chapter starts a new page. On a Kindle, tap the bottom-left corner of the reading screen until it shows **Page x of y** ("Page in book"). If you sent the book before, send the new export again. You can check the result before sending it by opening the EPUB in Amazon's free Kindle Previewer app. Kobo shows its own page count.
- **Older EPUB 2 books** are turned into EPUB 3, which Kindle needs for the page list. The table of contents for older readers is kept.

Send the `.epub` file to your Kindle with [Send to Kindle](https://www.amazon.com/sendtokindle) (by e-mail, the app or the website), or copy it to your Kobo over USB. To change the page size or turn any of this off, edit `output.ereader` in the book's `pipeline.yaml` (`chars_per_page`, `page_numbers: off`, `enabled: false`), or use the Configure screen.

## 6. The command line

Everything can also run without the browser. Use `obt` (after `uv tool install openbooktranslation`) or `uvx openbooktranslation`:

```bash
# Translate a book: imports it (or reuses the project of the same book and language), runs, exports
obt translate my-book.epub --to pt-BR --engine claude-subscription

# Continue a paused or interrupted translation
obt translate --resume my-book

# Projects
obt projects list
obt projects show my-book
obt projects delete my-book

# Export again (after editing in the browser, for example)
obt export my-book --out ~/Books/my-book.pt-BR.epub
obt export my-book --format bilingual-epub
obt export my-book --cover ~/Pictures/cover.jpg   # use your own cover from now on (--no-cover to stop)

# Quality stages: analyze before translating, list what the checks flag
obt analyze my-book
obt qa my-book

# Check the setup
obt doctor
```

`obt translate` options: `--engine` (`claude-subscription`, `anthropic-api`, `codex-cli`, `gemini-cli`, `ollama` or `fake`), `--model`, `--preset fast|quality` (new projects only), `--format` (`bilingual-epub` for EPUB and PDF books, `epub` for Word books), `--out`. With the analysis and the checks on in `pipeline.yaml` (the `quality` preset), `obt translate` runs them too. `obt analyze` exits like `obt translate` on a usage limit (`75`) or a sign-in problem (`77`). `obt --help` and `obt <command> --help` list everything.

Exit codes of `obt translate`, for scripts:

| Code | Meaning |
|---|---|
| `0` | Done (any failed parts are listed, with how to retry them) |
| `75` | Paused by a usage or rate limit; the time it resets is printed. Run `obt translate --resume <project>` later |
| `77` | The engine needs you to sign in (see below) |
| `1` | The translation failed |
| `2` | Wrong usage (an unknown option, a bad language tag, …) |
| `130` | Interrupted with Ctrl-C; continue with `--resume` |

## 7. Troubleshooting

### Engine health

Run `obt doctor`, or click **Check** in **Configure**. Each engine reports `ok`, or what is wrong and a hint:

| Problem | What to do |
|---|---|
| `claude CLI: not found on PATH` | Install Claude Code, then open a new terminal so `claude` is on your `PATH`, and restart `obt serve` |
| Claude subscription: `auth_required` | Run `claude`, then `/login`, and sign in yourself. Then resume |
| Anthropic API: `auth_required` | Run `ant auth login`, or set `ANTHROPIC_API_KEY`, in the terminal you start `obt serve` from; then restart it |
| Codex CLI: `not_installed` / `auth_required` | Install the Codex CLI so `codex` is on your `PATH`; run `codex login` and sign in yourself |
| Gemini CLI: `auth_required` | Set `GEMINI_API_KEY` (a paid key) before starting `obt serve`, or sign in with a Code Assist Standard/Enterprise license by running `gemini`. Google AI Pro/Ultra sign-ins no longer work with the Gemini CLI |
| Ollama: `not_installed` | Start Ollama (the app, or `ollama serve`); set `OLLAMA_HOST` if it listens somewhere else |
| Ollama: no model installed, or a model is missing | `ollama pull <model>`, then set that name as the engine's model |
| `error` with a message | Usually a network problem or a vendor outage. Try again later |

### Usage limits and rate limits

When your plan's usage limit (or an API rate limit) is reached, the translation **pauses** instead of failing. The Run screen shows a banner with the time the engine expects the limit to reset, and a countdown.

- Click **Resume now** after that time; or turn on **Resume automatically** in the banner (it works while the Run screen stays open in your browser); or start the app with `obt serve --auto-resume`, which resumes by itself.
- With the command line, `obt translate` exits with code `75` and prints the time; run `obt translate --resume <project>` then.
- Nothing is lost while paused, and you can change settings (another engine, another model) before you resume.

If the engine says you are signed out, the run pauses with **"the engine needs you to sign in"**. Sign in again yourself (`claude`, then `/login`; `codex login`; or a new `GEMINI_API_KEY`), then click **Resume**.

### Import errors

| Message | Meaning |
|---|---|
| `encrypted: … DRM-protected books are not supported` | The EPUB is protected by DRM. OpenBookTranslation does not remove DRM; use a DRM-free copy |
| An unsupported file type | Only `.epub`, `.docx`, `.pdf`, `.txt` and `.md` files are supported |
| `install openbooktranslation[pdf]` | PDF support is not installed; see [PDF books](#pdf-books) |
| `docling could not convert …` | docling failed on this PDF. Check the log (`logs/obt.log`); a PDF re-saved by another program (or printed to PDF) often converts |
| `encrypted: … password-protected` | The PDF needs a password. Remove the password with the program that made it, then import it again |
| The book is too large | The default upload limit is 200 MB; raise `max_upload_mb` in `settings.yaml` (see below) |
| Other `invalid_book` errors | The file is damaged or not a valid EPUB. Opening and re-saving it with an EPUB editor (such as Calibre or Sigil) often helps |

### Other problems

- **"Address already in use"** with `--port`: another program uses that port. Pick another one, or leave `--port` out.
- **Failed parts:** retry them from the Run screen (**Retry**) or start a new run; only the failed and remaining parts are sent. In Review, filter by *Failed* to see them.
- **Logs:** the app writes a log to `logs/obt.log` in the data folder. Start it with `OBT_LOG_LEVEL=DEBUG` for more detail when you report a problem. Logs never contain credentials.

## 8. Where your data lives, and backups

Everything stays in one data folder on your computer. `obt doctor` prints where it is. By default:

| System | Data folder |
|---|---|
| Linux | `~/.local/share/openbooktranslation` |
| macOS | `~/Library/Application Support/openbooktranslation` |
| Windows | `%LOCALAPPDATA%\openbooktranslation\openbooktranslation` |

Use another folder with `--data-dir <folder>` (before the command: `obt --data-dir ~/Books/obt serve`) or the `OBT_DATA_DIR` environment variable.

Inside it:

```
settings.yaml              optional app settings (see below)
logs/obt.log               the log
projects/<book>/           one folder per book
  source.epub              a copy of the original
  project.sqlite           every paragraph, its translation and the run history
  pipeline.yaml            the book's settings (what Configure edits)
  glossary.yaml            the glossary
  cover.jpg                the cover you chose for EPUB exports (if any)
  output/                  your exports
```

**Backups.** Stop the app (Ctrl-C) and copy the data folder, or just one project folder, anywhere. To restore, copy it back. A project folder is self-contained, so you can also move it to another computer.

**Settings.** `settings.yaml` in the data folder is optional. It accepts `log_level`, `host`, `port`, `default_engine` (the engine of new books in `obt translate`) and `max_upload_mb`:

```yaml
port: 8765
default_engine: anthropic-api
max_upload_mb: 400
```

## 9. Privacy

- The app runs only on your computer. Its server listens on `127.0.0.1`, so other devices on your network cannot reach it.
- There is no telemetry and no analytics. The interface loads nothing from the internet.
- The only data that leaves your computer is the text sent to the engine you choose, under that engine's own terms.
- Your credentials stay with the vendor's tools (`claude`, `ant`, `codex`, `gemini`, or variables such as `ANTHROPIC_API_KEY` and `GEMINI_API_KEY`); OpenBookTranslation never reads or stores them.
- With Ollama, the text stays on your computer (unless you point `OLLAMA_HOST` at another machine).

## 10. Please translate responsibly

Translate books you have the right to translate: public-domain works, your own texts, or books for personal use where your local law allows it. Do not use this tool to distribute copyrighted translations. DRM-protected files are not supported.

OpenBookTranslation is an independent project. It is not affiliated with or endorsed by Anthropic. It is "Powered by Claude" when you use a Claude engine.

## 11. What comes next

Planned for later releases (see [the epics](epics/README.md)):

- the interface in other languages

Found a problem or have an idea? Open an issue on [GitHub](https://github.com/AlvaroVeloso070/openbooktranslation/issues).
