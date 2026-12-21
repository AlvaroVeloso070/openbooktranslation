# User guide

OpenBookTranslation translates whole books on your own computer, with an LLM you already have access to. This guide takes you from installing it to exporting your first translated book.

**Contents**

1. [What you need](#1-what-you-need)
2. [Install](#2-install)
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

- A computer running Linux, macOS or Windows. The automated tests run on all three, but Windows support is new: please report anything that does not work there.
- Nothing else to install by hand: the installer brings [uv](https://docs.astral.sh/uv/), which installs Python and the app for you. You do not need Python or Node.js yourself.
- One translation engine:
  - your **Claude subscription** (Pro or Max), through the official `claude` command-line tool, or
  - an **Anthropic API key**, or
  - nothing at all, if you only want to try the interface with the built-in **fake** engine.
- A book: EPUB (without DRM), Word (`.docx`), PDF (with the optional [PDF support](#pdf-books)), plain text (`.txt`) or Markdown (`.md`).

## 2. Install

Paste one line into a terminal.

On **Linux and macOS**:

```bash
curl -LsSf https://github.com/AlvaroVeloso070/openbooktranslation/releases/latest/download/install.sh | sh
```

On **Windows** (PowerShell):

```powershell
powershell -ExecutionPolicy Bypass -c "irm https://github.com/AlvaroVeloso070/openbooktranslation/releases/latest/download/install.ps1 | iex"
```

The installer:

1. installs [uv](https://docs.astral.sh/uv/) with Astral's official installer, if you do not have it;
2. installs the app with `uv tool install` (uv downloads its own Python, so nothing else on your computer changes);
3. adds **OpenBookTranslation** to your app menu (Linux), `~/Applications` (macOS) or the Start menu (Windows), plus an icon on the desktop;
4. opens the app in your browser.

It takes a few minutes the first time (the app and its engines' libraries are about 500 MB). Run the same line again to upgrade; your books stay where they are.

Options, for `install.sh` after `sh -s --` (for example `curl -LsSf … | sh -s -- --with pdf`) and for a downloaded `install.ps1` as `-With`, `-NoLaunch`, `-NoDesktop`:

| Option | What it does |
|---|---|
| `--with pdf,qa` | Also install optional features: `pdf` ([PDF books](#pdf-books), about 1 GB more) and `qa` (language detection in the [quality checks](#quality-stages)) |
| `--no-launch` | Do not open the app at the end |
| `--no-desktop` | No icon on the desktop (the app menu entry is always added) |

With the Windows one-liner, set `$env:OBT_INSTALL_WITH = "pdf"` (or `OBT_NO_LAUNCH=1`, `OBT_NO_DESKTOP=1`) in the same PowerShell window first. Some company computers block `irm … | iex`: download [`install.ps1`](https://github.com/AlvaroVeloso070/openbooktranslation/releases/latest/download/install.ps1) and run it with `powershell -ExecutionPolicy Bypass -File install.ps1`.

**Uninstall.** `obt uninstall` removes the menu and desktop icons and the program, and keeps your books and translations in the [data folder](#8-where-your-data-lives-and-backups). `obt uninstall --purge` deletes the data folder too, after listing what it holds and asking you.

### Without the installer

If you prefer the terminal, install uv yourself (`curl -LsSf https://astral.sh/uv/install.sh | sh` on Linux and macOS, `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"` on Windows; other ways in the [uv documentation](https://docs.astral.sh/uv/getting-started/installation/)), open a new terminal, and run the app without installing it:

```bash
uvx openbooktranslation serve
```

## 3. Run the app

Click **OpenBookTranslation** in your app menu (or on the desktop). The app starts in the background and opens in your browser; clicking the icon again brings you back to the running app instead of starting a second one. To stop it, choose **Quit** in the sidebar's menu (the **⋯** button next to Settings) or in the command palette (⌘/Ctrl+K). A translation that was running is recovered the next time you open the book; nothing already translated is lost. On Windows, if a small console window opens with it, keep it open while you use the app.

### The first start

The first time the app opens, a short **setup assistant** gets one engine ready. Every step has **Skip this step**, and closing the window (or **Not now**) ends it; it does not open by itself again. Reopen it at any time with **Set up an engine…** in **Settings → Engines** or in the command palette (⌘/Ctrl+K).

1. **Welcome**: the language of the app (English, Português or Español; it starts in your browser's language and changes at once), what the app does, and that the translating is done by an AI service you already use.
2. **Which AI do you already use?** Pick a card: *Claude Pro or Max* (your Claude subscription), *ChatGPT* (the Codex CLI), *A Google account* (the Gemini CLI), *Free and offline* (Ollama) or *An Anthropic API key*. Each card shows whether that engine already works on this computer; one that is **Ready** is selected for you.
3. **Install** (only when its tool is missing): the exact command, who publishes it and the page that documents it. Nothing runs until you click **Install**; then you see the installer's output as it runs, with **Cancel install**. Installers that need your password open in a terminal window instead, where you answer them yourself.
4. **Sign in** (only when it is not ready yet): **Open sign-in window** opens the vendor's own sign-in in a terminal window (for Claude, type `/login` there). The assistant says "Waiting for you to sign in…" and checks every 5 seconds, for up to 10 minutes, until the engine is ready; **Check again** checks at once. For an API key, this step is the key field; for Ollama, it downloads a first model.
5. **Also check the meaning?** (only when you picked an engine): where the embedding model of the [meaning checks](#meaning-checks-with-embeddings-optional) runs. Choose *In the app* (recommended, about 130 MB, selected for you when its add-on is installed), *In Ollama*, or *Not now*. The model can be downloaded right there. Choosing one also turns on the free checks for new books. When *In the app* needs its add-on, **Install the embed add-on when I finish** (on by default) installs it as you finish the assistant: the app closes, installs it and opens again, once.
6. **Updates**: whether the app may check for new versions by itself (see [Updates](#updates)).
7. **Done**: the engine becomes the one new books use (unless you switch that off), and **Add a book** opens the file picker.

The app opens in a window of its own when Chrome, Chromium, Microsoft Edge or Brave is installed (Edge always is on Windows). Without one, it opens in a tab of your browser. Closing the window quits the app. While a book is being translated, the browser first asks whether to leave; if you leave, the translation stops and continues from where it stopped the next time you open the book. To always use a browser tab instead, choose **Settings → Advanced → Open the app in → A browser tab**. In a tab, closing it leaves the app running until **Quit**.

From a terminal, `obt launch` does the same as the icon (`--browser` opens a tab instead of the window, `--no-browser` opens neither). `obt shortcuts install` recreates the menu and desktop icons (`--no-desktop` skips the desktop one) and `obt shortcuts remove` deletes them.

### In a terminal

`obt serve` (or `uvx openbooktranslation serve` without installing) runs the app in the terminal instead. The first `uvx` run downloads the app and its dependencies, which takes a minute. Then it prints the address it listens on and opens it in your browser:

```
OpenBookTranslation is running at http://127.0.0.1:53817/ (press Ctrl-C to stop)
```

Press **Ctrl-C** in the terminal (or **Quit** in the app) to stop it. A translation that was running is recovered the next time you open the book; nothing that was already translated is lost.

Useful options:

| Option | What it does |
|---|---|
| `--port 8765` | Use a fixed port, so the address stays the same between runs (default: any free port) |
| `--no-browser` | Do not open the browser |
| `--auto-resume` | Resume paused translations by themselves when a usage limit resets (see [Usage limits](#usage-limits-and-rate-limits)) |
| `--engine-override fake` | Demo mode: every translation runs on the fake engine, whatever the book is configured with |

### Updates

**Settings → About** shows your version. The [setup assistant](#the-first-start) asks once whether the app may check for new releases by itself (About asks instead if the question was skipped, or if you used the app before the assistant existed); the answer is stored in `settings.yaml` (`updates.auto`) and the switch in About changes it. Until you say yes, the app never contacts anything to look for updates: **Check now** asks once, when you click it.

With automatic checks on, the app asks PyPI for the newest version at most once a day: when you open the app and when you open the About panel. The request carries no identifier, only a generic user agent; see [Privacy](#9-privacy).

When a newer release exists:

- **Installed with the installer**: **Update and restart** in Settings → About installs it with `uv tool upgrade` and reopens the app, which then shows "Updated to …". It is disabled while a translation is running. With automatic checks on, opening the app from its icon also updates it before it starts. If anything fails, the old version keeps running and the reason is in `logs/update.log` in the data folder.
- **Run with uvx**: `uvx openbooktranslation@latest serve` runs the newest release.
- **Other installs** (pip, a source checkout): the About panel shows the command to run.

You can also run the installer line again, or `uv tool upgrade openbooktranslation`, at any time.

**Check your setup** at any time with `obt doctor` (or `uvx openbooktranslation doctor`). It prints the version, your data folder, where the `claude`, `codex` and `gemini` commands were found (and whether that was your setting, your `PATH` or a standard install folder), and the health of every engine with a hint when something is missing. The Claude subscription and Gemini CLI checks send one tiny request; `obt doctor --engine anthropic-api` (or any other engine id: `codex-cli`, `gemini-cli`, `ollama`, `fake`) checks a single engine.

## 4. Choose an engine

An *engine* is what does the translating. The [setup assistant](#the-first-start) sets one up on the first start; afterwards, **Settings → Engines** (the gear at the bottom of the sidebar, or ⌘/Ctrl+,) has a card for each: open it, check it with **Check now**, then click **Use for new books**. A book can use another one: pick it in the engine and model select of its **Translate** screen.

Subscriptions and command-line tools sign in through their vendor's own official tool: OpenBookTranslation **never asks for, reads, stores or forwards those credentials**, and you never paste a password or a sign-in token into this app. The one exception is an [Anthropic API key](#anthropic-api-key), which you may save in your system's keychain.

**Installing and signing in from the app.** Each card in Settings → Engines offers what its engine needs:

- **Install…** (when its tool is *Not installed*): shows the exact command, who publishes it and the page that documents it, and runs it only when you click **Install**, with the installer's output and **Cancel install**. Installers that need your password (`sudo`) or answers, such as Ollama's on Linux and macOS, open in a terminal window where you answer them yourself; the app never runs anything as administrator. When a prerequisite is missing (Node.js for the Gemini CLI), it is installed first, then the tool itself is offered.
- **Open sign-in window** (when it *Needs sign-in*): opens the vendor's own sign-in in a terminal window, then waits ("Waiting for you to sign in…") and checks the engine every 5 seconds for up to 10 minutes. The app never reads that window or types into it; it only learns the result from the engine's health check. With no terminal it can open, it shows the command to run yourself.
- **Download** (Ollama without a model): downloads the suggested model, with its progress.
- **Check again**; **Show command**, which shows the vendor's documented command and the manual steps as text; and **Use a different location…**, for a tool installed where the app does not look.

The same from a terminal:

```bash
obt engines install claude-subscription   # shows the exact command and its source, asks, then runs it
obt engines login claude-subscription --open   # opens a terminal running `claude`; type /login there
```

Nothing runs without your "y" (or `--yes`); `obt doctor` shows the suggested install command for each engine that is not installed. The manual steps below always work too.

### Claude subscription

Uses the Claude plan you already pay for, through the official Claude Agent SDK and your own `claude` CLI.

1. Install Claude Code (the official `claude` CLI): **Install…** on the card (or `obt engines install claude-subscription`). By hand: `curl -fsSL https://claude.ai/install.sh | bash` on macOS and Linux, `irm https://claude.ai/install.ps1 | iex` in PowerShell on Windows (also `brew install --cask claude-code` or `winget install Anthropic.ClaudeCode`); see [the Claude Code setup guide](https://code.claude.com/docs/en/setup).
2. Sign in with your Claude account **yourself**: **Open sign-in window** on the card (or `obt engines login claude-subscription --open`) opens a terminal running `claude`, or run `claude` in any terminal; type `/login` and follow the browser prompts. Then leave Claude Code (`/exit`). The card turns **Ready** by itself.
3. **Check now** (or **Check again**) on **Settings → Engines → Claude (your subscription)** confirms that it works; it sends one tiny request with your plan.

Things to know:

- **Usage limits.** Translation counts against your plan's usage limits, like any other use of Claude. A whole book is a large job: on smaller plans, expect it to span several usage windows. When the limit is reached, the translation **pauses** and tells you when it can continue; see [Usage limits](#usage-limits-and-rate-limits).
- **Parallel requests.** Keep *Parallel requests* at 1 or 2 with a subscription. More requests at once only reach the limit sooner. Parallel requests work on different chapters at once, and each chapter is still translated in order, so every passage gets the text just before it as context. Only when fewer chapters are left than requests is a long chapter split in two, and only the passage where the second half starts goes without that context.
- **Terms.** Anthropic's terms allow you to sign in to the unmodified Claude Code binary with your own subscription. OpenBookTranslation only runs that binary, under your account; it never offers its own Claude login or handles your tokens. These terms have changed before; see [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance). If they change again, the API key engine below is the alternative.

### Anthropic API key

Uses the Anthropic API, billed per use to your [Claude Console](https://platform.claude.com/) account.

The simplest way: open **Settings → Engines → Anthropic API**, paste your key and click **Save to keychain**.

- The key is kept in your system's keychain (the macOS Keychain, the Windows Credential Manager, or GNOME Keyring or KWallet on Linux), never in the app's files, and it is cleared from the page as soon as you save it. The field then shows only where the key comes from and its last four characters.
- **Test connection** checks the key and the model without spending tokens. **Remove** deletes it from the keychain.
- With no secure keychain (a Linux server without GNOME Keyring or KWallet, for example), the field says so and the key cannot be saved: use one of the ways below.
- From a terminal: `obt engines key set` asks for the key at a hidden prompt (`obt engines key status` and `obt engines key remove` too).

Or give the official Anthropic SDK your credentials in one of the ways it supports, **before** you start `obt serve`:

- sign in with the `ant` CLI: `ant auth login`, or
- set the `ANTHROPIC_API_KEY` environment variable in the terminal you start the app from. It wins over a saved key.

Then click **Use for new books** on the card, or pick **Anthropic API** in a book's engine select.

### OpenAI Codex CLI (your ChatGPT plan)

Uses your ChatGPT plan (or an OpenAI API key you gave the Codex CLI) through OpenAI's official Codex CLI.

1. Install the Codex CLI: **Install…** on the card (or `obt engines install codex-cli`). By hand: `curl -fsSL https://chatgpt.com/codex/install.sh | sh` on macOS and Linux, `powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 | iex"` on Windows, or `npm install -g @openai/codex` / `brew install --cask codex`; see [the Codex README](https://github.com/openai/codex).
2. Sign in **yourself**: **Open sign-in window** on the card (or `obt engines login codex-cli --open`) opens a terminal running `codex login`; or run it in any terminal.
3. In **Settings → Engines**, open **OpenAI Codex CLI**. Set the model to `default` to use the model Codex picks, or to a model your sign-in can use. **Check now** runs `codex login status`; it spends nothing.

Each chunk is one non-interactive `codex exec` run in an empty temporary folder, with a read-only sandbox, no web search and none of your Codex settings, rules or `AGENTS.md` files. Usage counts against your plan's Codex limits; when they are reached, the translation pauses like with Claude.

### Gemini CLI

Uses Google's Gemini models through Google's official Gemini CLI.

Since 18 June 2026 the Gemini CLI **no longer works with Google AI Pro/Ultra or free personal Google sign-ins** (Google moved those users to its Antigravity CLI, which OpenBookTranslation does not support yet). It still works with:

- a **paid Gemini API key**: set `GEMINI_API_KEY` in the terminal you start `obt serve` from, or
- a **Gemini Code Assist Standard or Enterprise** license: sign in once by running `gemini` yourself.

Install it with **Install…** on its card (or `obt engines install gemini-cli`), or by hand with `npm install -g @google/gemini-cli` (it needs Node.js 20 or later: `brew install node` on macOS, `winget install OpenJS.NodeJS.LTS` on Windows, [nodejs.org](https://nodejs.org/en/download) on Linux; see [geminicli.com](https://geminicli.com/docs/get-started/installation/)). Google's Homebrew `gemini-cli` formula is being removed, so the app uses npm. **Open sign-in window** (or `obt engines login gemini-cli --open`) opens a terminal running `gemini` to sign in. In **Settings → Engines**, open **Gemini CLI**; set the model to `auto` (the default), `pro`, `flash` or a full model name. **Check now** sends one tiny request.

Each chunk is one headless `gemini` run in an empty temporary folder, with no tools, extensions, MCP servers or `GEMINI.md` memory, and OpenBookTranslation's own instructions as the system prompt.

### Ollama (local models)

Translates with a model running on your own computer, through [Ollama](https://ollama.com). Nothing leaves your machine, and there is nothing to pay; the quality depends on the model you pick and the speed on your hardware.

1. Install Ollama and start it (the app, or `ollama serve`; when it is installed but not running, **Start Ollama** on its card opens it, and a translation with Ollama starts it by itself): **Install…** on its card (or `obt engines install ollama`), or by hand `curl -fsSL https://ollama.com/install.sh | sh` on macOS and Linux (it asks for your password) and `irm https://ollama.com/install.ps1 | iex` in PowerShell on Windows; see [ollama.com/download](https://ollama.com/download).
2. Download a model: **Download gemma4:e4b** on the card (about 6.6 GB; the suggested first model), or any other model by typing its name (for example `qwen3:8b`) under **Download a model** and clicking **Download** (the card links to the [Ollama library](https://ollama.com/library), where the available models are listed); the card shows the progress and can cancel it. `ollama pull <model>` by hand works too. Larger models translate better but need more memory.
3. In **Settings → Engines**, open **Ollama (local models)** and choose one of the models you have installed (or type its name, `gemma3`, `qwen3:14b`…, when Ollama is not running). **Check now** checks that Ollama answers.

OpenBookTranslation talks to `http://127.0.0.1:11434`; set `OLLAMA_HOST` (as for the `ollama` command) if your Ollama listens elsewhere. It asks for a 16k-token context window so that a chunk and its answer fit. Keep *Parallel requests* at 1 unless your Ollama is set up to serve several requests at once. When you quit OpenBookTranslation, it asks Ollama to unload the models it used, so they stop taking memory; Ollama itself keeps running (quit it from its icon in the system tray or menu bar if you want).

### Fake (for trying the interface)

The **Fake (testing)** engine needs no account. It "translates" by putting the target language in front of the original text (`[pt-BR] Once upon a time…`), so you can try the whole flow (import, run, review, export) for free.

To try everything without changing a book's engine, start the app in demo mode: `uvx openbooktranslation serve --engine-override fake`.

## 5. Translate a book

The app has a **Library**, and four screens per book: **Translate → Review → Preview → Export**. The sidebar lists them for the open book, with the books being translated below. **Settings** (the gear at the bottom of the sidebar, or ⌘/Ctrl+,) holds everything that is not about one book, and ⌘/Ctrl+K opens a search for books and actions.

### Import

![The Library screen](images/library.png)

1. Drop the book anywhere on the window, or click **Add book** in the Library.
2. In the sheet that opens, choose the language to translate into (search by name or tag: `pt-BR`, `es`, `de`, `ja`…) and, if you like, the language it is written in (**Detect automatically** reads it from the book).
3. Choose how to translate: **Quick** (the `fast` preset: quicker, cheaper) or **Careful** (the `quality` preset: higher effort, plus the [quality stages](#quality-stages): an analysis before translating and a review after). You can change every setting later.
4. Click **Add to library**.

![The import sheet](images/import.png)

The sheet starts from the defaults in **Settings → Translation** (the language and the approach new books get), else the last language you chose. The file is copied into a new project; the original on your disk is never changed. Each book appears in the library as a cover (the book's own, or one made from its title) with its languages and progress; search, filter and sort it, or switch to the list view. Right-click a book to open, export or delete it.

#### PDF books

A PDF has no chapters or paragraphs to translate in place, so the app converts it to an EPUB when you import it. It finds the chapters, drops the running headers and page numbers, moves footnotes to the end of their chapter, and keeps the pictures with their captions. The first page becomes the book's cover, in the library and in your exports. From then on the book is an EPUB: you preview, translate and export it like any EPUB.

Out of the box, a built-in reader does the conversion, in seconds even for a long book. It works on PDFs made from a text document (by InDesign, LaTeX, Word and the like):

- chapters and sections come from the PDF's bookmarks when it has them, otherwise from the size of the headings;
- paragraphs are joined across lines, columns and pages, and words split by a hyphen at the end of a line are joined again;
- lists, code, italics, bold, superscripts and subscripts are kept;
- figures (pictures and drawings next to a "Figure N" caption) become pictures. The words inside a figure are part of the picture, so they are not translated.

It has limits: it cannot read scanned pages (it says the PDF has no text layer), tables come out as plain paragraphs, and unusual layouts may come out in the wrong order.

For those, install the optional `pdf` extra, which adds [docling](https://github.com/docling-project/docling) (MIT): layout models and OCR. It is not in the default install because docling and the PyTorch library it runs on take about 1 GB. With `OBT_PDF_READER=docling` set, a PDF import without it offers **Install add-on**, which closes the app, installs it and opens the app again. From a terminal:

```bash
uvx --from 'openbooktranslation[pdf]' obt serve         # run it once with PDF support
uv tool install 'openbooktranslation[pdf]'              # or install it with PDF support
```

When docling is installed, it converts every PDF. To choose a reader yourself, set `OBT_PDF_READER=basic` (the built-in reader) or `OBT_PDF_READER=docling` before you start the app. On Linux, PyTorch from PyPI comes with NVIDIA's GPU libraries (several GB more); uv's [PyTorch guide](https://docs.astral.sh/uv/guides/integration/pytorch/) shows how to install the CPU-only build instead, which is all the app needs.

With docling, the first conversion downloads its layout models from Hugging Face (a few hundred MB, once). A conversion takes a few seconds per page on an ordinary computer, so a long book can take several minutes. The command line shows the pages as they are converted. Scanned pages are read with OCR (RapidOCR), with docling's default settings. Check the converted book in **Preview** before you translate: tables, formulas and complex layouts may need fixes, which you can make in the original PDF or by editing the EPUB.

#### Word books

A Word book (`.docx`) is translated in place: you get a `.docx` back, with the same styles, fonts, lists, tables, images and links. Each top-level heading (or the document title) starts a new part in Review. You can also export it as an EPUB. Headers, footers, footnotes, comments and text boxes are not translated yet. The original Word file cannot be shown in **Preview**: download it, or build an EPUB export to read the translation in the browser.

### Translate

![The Translate screen](images/translate.png)

The book's first screen. At the top, the **engine and model** select (grouped by engine; see [Choose an engine](#4-choose-an-engine)) and the **effort**; changes are saved at once and apply to the next run, or when you resume a paused one. Opening the select checks which engines are ready and lists only those that are set up (the book's own engine stays listed, with what is wrong); **Set up another engine…** at the bottom opens Settings → Engines. The fake engine (for tests and demos) appears only in demo mode. An Ollama that is installed but not running is listed with **Start Ollama**, which opens it and then lists its models.

Click **Start translation**. The screen shows live progress for the book and for each chapter, the time left and when it should be done, the speed, the tokens sent and received, and the cost (or "Included in your plan" for a subscription). When the translation is done and the review runs, a second bar follows it: the checks first, then the paragraphs the engine has reviewed and corrected, with their own time left and speed. Under the bars, **Time spent** says how long the translation and the review took and the total (the analysis included); pauses, such as waiting for a usage limit, are not counted. Books translated before this version show no times. With the quality stages on, a **Quality** panel shows the analysis and the review as they run, and how many findings the checks left, with a link to Review. The **Activity** list shows each finished part.

- **Pause** lets the requests in flight finish, then stops. **Resume** continues where it stopped.
- **Stop** stops the run the same way. Everything already translated is kept; **Continue translation** goes on with what is left.
- Finished parts are never sent again: closing the browser, stopping the app or a crash loses nothing.
- If a part of the book cannot be translated (the engine refused it, or kept returning broken formatting), it is listed under the failed paragraphs, grouped by chapter and error, with a **Retry** button. The rest of the book goes on.

#### Glossary and style

The **Glossary and style** card under the book's title sums up how many glossary terms the book has (and how many came from the [analysis](#quality-stages)), whether it has style notes, and when it was analyzed. Before the first analysis it says what the analysis does, and whether it will run by itself before the first translation.

- **Run analysis** (or **Analyze again**) runs the analysis at once, so you can look at the glossary and the style notes before translating. It waits while a translation runs. Your own glossary entries are kept; new terms are added.
- **Edit glossary** (or **Glossary and style** in the toolbar) opens a panel with:
  - the **style notes** the analysis wrote (you can edit them; they are sent with every request);
  - the **glossary**: terms and how to translate them (names, places, invented words). Entries are sent only with the parts of the book where the term occurs. Entries proposed by the analysis are marked **From the analysis**. **Filter terms** finds an entry in a long glossary; **Import CSV** and **Export CSV** move it in and out of a spreadsheet.

Click **Save** to keep your changes. With unsaved changes, the panel's analysis button reads **Save and analyze**: it saves them first.

#### Book settings

Click **Book settings** in the toolbar for everything else about this book:

- **Languages:** the original language (`auto` reads it from the book) and the language to translate into.
- **Translation:** apply a preset, the chunk size (how much text goes into one request), how many previous paragraphs are sent along for context, parallel requests, and free-form **style instructions** (for example "keep the archaic tone; translate idioms naturally"). A new book starts with the style instructions from **Settings → Translation**; when the book's differ from them, **Use the default** copies them in.
- **Quality:** see [Quality stages](#quality-stages) below. The **Bilingual EPUB headings** setting (EPUB books) chooses "Original / Translation" or the translation only for headings and the table of contents.

The preset shown is the one the book was added with (**Quick** or **Careful**, with your defaults from Settings) as long as its settings still match it. Applying a preset keeps the book's languages, engine and model, style instructions, style notes and glossary.

The output format, the PDF page size and the e-reader options (Kindle, Kobo, page numbers) are chosen on the **Export** screen.

Click **Save**; **Discard** drops unsaved changes.
### Quality stages

The `quality` preset (**Careful**) turns these on; each one is a switch in the **Quality** section of the book settings (and, for new books, in **Settings → Quality checks**).

- **Analyze the book first.** Before the first run, one request reads the headings and the opening of every chapter and proposes glossary entries (names, places, key terms) and **style notes** (tone, register, how characters address each other). New entries are added to the glossary, marked **From the analysis**; your own entries are never changed. The style notes are sent with every translation request; edit them as you like. The [Glossary and style](#glossary-and-style) card on the Translate screen runs it at once, so you can review the glossary before translating.
- **Check the translation.** After each run, free checks (no engine requests) flag parts that need a look: broken formatting markers, a translation much shorter or longer than the original, text left untranslated, glossary terms not used, and stray JSON or markup. They show in Review. Detecting untranslated text by language needs the optional `qa` extra (see below); without it, only text identical to the original is flagged.
- **Let the engine correct its translation.** Then the engine reads the flagged parts (or every part, with **Paragraphs to send: All of them**, which the Careful preset uses) next to the original, with what the checks found as hints, and points out real errors only: a wrong meaning, something left out or added, words left in the original language, a grammar or spelling mistake, a name that breaks the glossary. It does not rewrite a paragraph: each correction replaces a few words it quotes from the translation, with the kind of error, how serious it is and why. A correction is kept only when those words are found exactly once, the formatting stays intact, it does not bring back a word of the original, and the checks find nothing new in the result; your own edits are never touched. A paragraph the engine reports with a passage left out or left untranslated is translated again on its own, with the engine's note, and the new translation is kept only if the checks find nothing new in it; otherwise the paragraph stays as it was. When the engine judges a finding wrong (say, a glossary term that means something else in that passage), it marks it as fine and says why. The default, **Automatic**, sends every part with a local model (Ollama), where requests cost nothing and the checks miss most of a small model's mistakes, and only the flagged parts with the other engines. This costs extra requests.

To detect untranslated text by language, install the app with the `qa` extra (about 300 MB, for the language models): `uvx --from 'openbooktranslation[qa]' openbooktranslation serve`, or `uv tool install 'openbooktranslation[qa]'`.

#### Meaning checks with embeddings (optional)

An embedding model compares the meaning of the original and the translation across languages, without engine requests. With it, the checks also flag **sentences left out of the translation, or added to it** (shown as **Meaning** in Review), so that the correction pass looks at exactly those parts. It can also send the engine the most similar passages already translated elsewhere in the book (consistent recurring phrases and voices), and let the analysis read varied passages instead of only chapter openings. None of this needs PyTorch. For every new book, turn it on in **Settings → Quality → Meaning checks**: choose **In the app** or **In Ollama**, and download the model from there, with progress. *In the app* needs the `embed` add-on (about 155 MB): when it is missing, **Install add-on** closes the app, installs it and opens the app again (only for an app installed with the installer; otherwise add the `embed` extra the way you installed the app). Or set it in a book's `pipeline.yaml` (or, for every new book, in `pipeline_defaults` in `settings.yaml`):

```yaml
embeddings:
  provider: ollama        # your Ollama: run `ollama pull bge-m3` once (about 1.2 GB)
  # provider: onnx        # in the app: the embed add-on (Install in Settings → Quality),
  #                       # then `obt embeddings pull` (about 130 MB, downloaded once)
stages:
  translate:
    context:
      similar_blocks: 2   # similar passages sent with each request (0: off)
  analyze:
    sampling: diverse     # the analysis reads varied passages too
```

The meaning check runs whenever a provider is set and the checks are on; `stages.review.meaning.min_similarity` makes it stricter or looser (each model has its own default). If the model is missing or Ollama is not running, these features are skipped and the translation goes on as usual.

### Another model for the analysis and the review

You can translate with one engine and have another read the book first or check the result. In `pipeline.yaml` (or in the app settings under `pipeline_defaults`), give a stage its own engine; `model` and `effort` are optional (without them: that engine's own model, and the translation's effort), and `null` (the default) means the translation engine:

```yaml
stages:
  analyze:
    engine: { id: claude-subscription, model: claude-haiku-4-5 }   # the analysis and the title suggestion
  review:
    engine: { id: ollama, model: gemma4:e4b, effort: null }        # the LLM review; fixes that need a new translation still use the translation engine
```

On the command line: `obt translate book.epub --to pt-BR --analyze-engine ollama --analyze-model gemma4:e4b --review-model claude-haiku-4-5`. A usage limit or sign-in problem of any of these engines pauses the book like the translation engine's does.

### Review

![The Review screen](images/review.png)

Read the translation next to the original, chapter by chapter. The rail on the left lists the chapters with how many paragraphs need a look; click one to go to it (a chapter dimmed there has nothing in the current filter or search). The sidebar's **Review** count is the same for the whole book. Filter by **Needs attention** (findings and failed paragraphs), **Corrected** (by the engine's review), **Edited** (by you) or **Failed**, or search the text. Click a paragraph, or move with **J**/**K** (**N** jumps to the next one that needs attention).

- **Edit** a translation in place (**Enter**). Formatting such as italics, links and footnote markers appears as small chips; keep them around the right words. A chip that went missing is offered to click back in, and the editor checks them before saving. **Undo** in the toast puts the earlier text back.
- **Retranslate** (**Alt+R**) sends one paragraph to the engine again. Its menu takes a note for the engine ("keep the pun", "this is a name") and, for this time only, another model. A paragraph you edited asks before it is replaced.
- Your edits are marked **Edited** and are never overwritten by a run.
- **Findings** appear under the translation in plain words ("The translation still reads as English, the original language"). When a finding is wrong, click **Mark as fine**: it no longer counts for that translation (**Undo** brings it back). Findings the engine's review judged wrong show as **marked as fine by the review**, with its reason and the model that decided; **Undo** brings them back too, and the paragraph is tagged **Confirmed by the review**. **Corrected by the review** has **Show changes**: removed words struck through, added words underlined.
- **Run checks** runs the free checks again over the whole book. Editing or retranslating a paragraph clears its findings, and checks it again when **Check the translation** is on.

### Preview

![The Preview screen](images/preview.png)

Read the book as a reader will see it: the original, your latest export, or **Side by side**, each paragraph of the original next to its translation.

![The original and the translation side by side](images/preview-side-by-side.png)

- **One page** or **two pages** as an open book (the buttons at the top right). Changing the layout keeps your place.
- Turn pages with the arrow keys or the edges of the page; drag the bar at the bottom (with a mark for each chapter) to jump. The footer shows the chapter, "Page X of Y" (from the export's page numbers when it has them), how much is read and the time left in the chapter.
- **T** opens the contents, **F** hides the toolbar; the text settings (size, typeface, line spacing, margins) are remembered.
- From the Export screen, **Open in reader** opens a given export. Text and Markdown exports are shown as plain text; Word exports cannot be shown.

### Export

![The Export screen](images/export.png)

1. Check the **title and author** at the top (see [Title and file names](#title-and-file-names) below).
2. Choose a **format**. EPUB books (and PDFs, which become EPUBs at import) export to EPUB, with the original layout, styles, images, links and footnotes, or to a **Bilingual EPUB**: each paragraph of the original followed by its translation (in a slightly different style), for language learners. Word books export to Word or EPUB. Text and Markdown books export to their own format. Every book can also be exported as a **PDF**, to print it or to read it on any screen (see [PDF](#pdf) below).
3. For an EPUB, choose where you will read it: **Any reading app** (the book is left as it is), **Kindle** or **Kobo** (see below), with page numbers and the characters per page. For a PDF, choose the page size.
4. Optionally choose a **cover** (see below), then click the export button (it names the format or the device: **Export for Kindle**).

The result shows the pages, the cover used and any warnings, with **Download** and **Open in reader** (a PDF opens in a new browser tab). Parts that are not translated yet keep the original text, and the export tells you how many there are. Earlier exports are listed below, and are also saved in the book's project folder (`output/`), see [Where your data lives](#8-where-your-data-lives-and-backups).

#### Title and file names

When you add a book, the engine suggests its title and authors in the language you translate into: the title the book is already published under in that language, when there is one, and the authors' names as they are written there (kept, or written in the language's alphabet, never translated). It is one short request, so adding a book takes a few seconds longer, and adding the book still works if the request fails. In that case the next translation run asks again, and the **Activity** list shows it.

The library, the sidebar and the book's screens then show the book under that title. On the book's **Translate** screen, the original title, and the original authors when they are written differently (for example, Russian names in Cyrillic), appear in parentheses under it. Searching the library finds a book by either title.

The card at the top of the Export screen shows the title and the authors, where they come from (the original, suggested by the engine, or edited by you) and the name your files will get: **Files are named “Três Fábulas de Esopo - Esopo.epub”**.

- **Edit** changes the title and the authors (one field per author, **Add author** for more; no author is fine too). The engine never replaces your edit.
- **Suggest with engine** asks again. Over your own edit, it asks you first.
- **Use the original** goes back to the original title and authors (the next translation run suggests a title again).

The title and authors go inside EPUB, Word and PDF exports, so an e-reader's library shows the translated title. Text and Markdown exports only get the new file name. Each language you translate into has its own title.

Files are named **"Title - Author.epub"** (`.bilingual.epub` for the bilingual EPUB, `.pdf`, `.docx`…). Up to three authors are listed (more become "First Author et al."). Characters that some systems do not allow in file names are replaced (`Title: Subtitle` becomes `Title - Subtitle`), and very long titles are shortened. A book translated into two languages under the same title gets the same file name, so the second export replaces the first in `output/`; download the first one before, or use `obt export --out`.

#### PDF

A PDF export is made from the translated book with [Typst](https://typst.app/), inside the app (nothing to install):

- a cover page (your chosen cover, else the book's own), a title page with the title and authors, a table of contents, then the book, with justified text, hyphenation in the book's language and page numbers;
- page size **A5** (the default, a book-like size), **A4**, **Letter** or **6×9 in** (a common paperback size), and the table of contents on or off: `output.pdf` in the book's `pipeline.yaml` (`page_size: a5 | a4 | us-letter | 6x9in`, `toc: true | false`);
- images, lists, tables, quotes and notes are kept. The book's own styles (CSS) are not: the PDF has its own book layout. Links inside the book and footnote references are plain text for now.

The fonts built into the app cover Latin, Greek, Cyrillic, Armenian and Georgian. For Arabic, Hebrew, the Indian scripts, Chinese, Japanese, Korean and Thai, the PDF uses the fonts installed on your computer; without one, those characters show as empty boxes. A long book can take a while: the export button waits until the PDF is ready.

#### Reading on Kindle and Kobo

Choosing Kindle or Kobo prepares the EPUB for e-readers (also the bilingual one, and EPUBs made from Word books):

- **Cover.** The book's cover is found and fixed so that it shows in the device library and fills the screen. **Choose image…** (or drop an image on the cover, or use `obt export --cover my-cover.jpg`) uses your own image, for example for a Word book, which has no cover, or a PDF whose first page is not a good cover. It is kept with the book and used by every later export, PDF exports included; **Remove your image** goes back to the book's own. JPEG, PNG, WebP or GIF, up to 20 MB. Big or unusual images are converted for you.
- **Pages instead of locations.** The export lists page numbers, about 1850 characters per page (the size Kindle uses), and every chapter starts a new page. On a Kindle, tap the bottom-left corner of the reading screen until it shows **Page x of y** ("Page in book"). If you sent the book before, send the new export again. You can check the result before sending it by opening the EPUB in Amazon's free Kindle Previewer app. Kobo shows its own page count.
- **Older EPUB 2 books** are turned into EPUB 3, which Kindle needs for the page list. The table of contents for older readers is kept.

Send the `.epub` file to your Kindle with [Send to Kindle](https://www.amazon.com/sendtokindle) (by e-mail, the app or the website), or copy it to your Kobo over USB. What the device choice sets is the book's `output.ereader` in its `pipeline.yaml` (`chars_per_page`, `page_numbers: off`, `enabled: false`); the defaults for new books are in **Settings → E-readers**.

### Settings

![The settings window](images/settings.png)

The gear at the bottom of the sidebar (or ⌘/Ctrl+,) opens one window for everything that is not about a single book. Changes are saved as you make them.

- **Appearance:** the **Interface language** (English, Português or Español: the language of the app, not of your books), the theme (Graphite, dark; Paper, light; or follow the system), the accent colour, the interface size and **Reduce motion**. Kept in this browser.
- **Engines:** one card per engine, with how to set it up and its models. **Check now** checks it (a check may send one tiny request with your plan, so nothing is checked by itself); **Use for new books** makes it the default. The Claude, Codex and Gemini cards have **Use a different location…** for a tool the app does not find by itself (see [Engine health](#engine-health)). The **Anthropic API** card holds the [API key](#anthropic-api-key) field. The sidebar's footer shows the default engine and its last check.
- **Translation**, **Quality checks** and **E-readers:** what new books get: the language to translate into, the approach (Quick or Careful), engine, model, effort, parallel requests, style instructions, chunk size and context, the quality stages, the e-reader options. A book you already added keeps its own settings (change them in its **Book settings**).
- **Advanced:** the library folder, the address and the port (shown with where they come from; change them with the command-line options), how much detail the log has, and the largest book you can add.
- **About:** the version, whether the server runs in demo mode, and [updates](#updates): the automatic check switch, **Check now**, and **Update and restart** when a newer release can be installed for you.

## 6. The command line

Everything can also run without the browser. Use `obt` (after the installer or `uv tool install openbooktranslation`) or `uvx openbooktranslation`:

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
obt export my-book --format pdf                    # page size: output.pdf in pipeline.yaml
obt export my-book --cover ~/Pictures/cover.jpg   # use your own cover from now on (--no-cover to stop)

# The title and authors in the target language (they name the exports)
obt metadata my-book                                          # show them, and the file name
obt metadata my-book --title "Três Fábulas de Esopo" --author "Esopo"
obt metadata my-book --suggest                                # ask the engine (--replace-edit over your edit)
obt metadata my-book --reset                                  # back to the original

# Quality stages: analyze before translating, list what the checks flag
obt analyze my-book
obt qa my-book

# Check the setup; install an engine's tool and open its sign-in
obt doctor
obt engines install codex-cli
obt engines login codex-cli --open

# The app itself
obt launch                    # start it in the background (or reuse the running one) and open its window (--browser: a tab)
obt shortcuts install         # recreate the menu and desktop icons (--no-desktop: menu only)
obt shortcuts remove
obt uninstall                 # remove the icons and the program, keep your data (--purge: delete it too)
```

`obt translate` options: `--engine` (`claude-subscription`, `anthropic-api`, `codex-cli`, `gemini-cli`, `ollama` or `fake`), `--model`, `--analyze-engine`, `--analyze-model`, `--review-engine`, `--review-model` (translate with one model and analyze or review with another; a model without an engine means the same engine as before, another model; all are saved in `pipeline.yaml`), `--preset fast|quality` (new projects only), `--format` (`pdf` for every book, `bilingual-epub` for EPUB and PDF books, `epub` for Word books), `--out` (a file name of your own; by default the export goes to the project's `output/` as "Title - Author.epub"). With the analysis and the checks on in `pipeline.yaml` (the `quality` preset), `obt translate` runs them too. `obt analyze` exits like `obt translate` on a usage limit (`75`) or a sign-in problem (`77`). `obt --help` and `obt <command> --help` list everything.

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

Run `obt doctor`, or click **Check now** in **Settings → Engines** (the engine select on the Translate screen checks too when you open it). Each engine reports `ok`, or what is wrong and a hint:

| Problem | What to do |
|---|---|
| `claude CLI: not found on PATH or in the standard install folders` | Install Claude Code (`obt engines install claude-subscription`; `obt doctor` prints the command). If it is installed but still not found, tell the app where it is (see below) |
| Claude subscription: `auth_required` | Run `claude`, then `/login`, and sign in yourself. Then resume |
| Anthropic API: `auth_required` | Run `ant auth login`, or set `ANTHROPIC_API_KEY`, in the terminal you start `obt serve` from; then restart it |
| Codex CLI: `not_installed` / `auth_required` | `obt engines install codex-cli`; then `obt engines login codex-cli --open` (or `codex login`) and sign in yourself |
| Gemini CLI: `auth_required` | Set `GEMINI_API_KEY` (a paid key) before starting `obt serve`, or sign in with a Code Assist Standard/Enterprise license by running `gemini`. Google AI Pro/Ultra sign-ins no longer work with the Gemini CLI |
| Ollama: `not_installed` | Install Ollama (**Install…** on its card, or `obt engines install ollama`); set `OLLAMA_HOST` if it runs somewhere else |
| Ollama: installed but not running | **Start Ollama** on its card or in the book's engine select (a translation with Ollama also starts it), or start it yourself (the app, or `ollama serve`; `sudo systemctl start ollama` for the Linux service) |
| Ollama: no model installed, or a model is missing | `ollama pull <model>` (for example `gemma4:e4b`), or **Download a model** on its card in Settings → Engines, then set that name as the engine's model |
| `obt engines install` failed | Read its output; the vendor's own instructions (the `Source:` link) always work by hand. npm installs that fail with `EACCES` need a Node.js installed for your user (nvm, Homebrew) rather than the system's |
| `error` with a message | Usually a network problem or a vendor outage. Try again later |

**A tool that is installed but shows as *Not installed*.** The app looks for `claude`, `codex` and `gemini` on your `PATH` and then in the folders their installers normally use: `~/.local/bin`, npm's global folder (`~/.npm-global/bin`, `%APPDATA%\npm` on Windows), Homebrew (`/opt/homebrew/bin`, `/usr/local/bin`), nvm and Volta, `/snap/bin`, and on Windows `%USERPROFILE%\.local\bin` and the WinGet links folder. If yours is somewhere else:

1. Find it: in a terminal, `which claude` (macOS, Linux) or `where claude` (Windows), with `codex` or `gemini` as needed.
2. Open **Settings → Engines**, open the engine's card, click **Use a different location…**, paste the full path (the file itself or its folder) and click **Save**. The engine is checked again right away.

The path is saved as `engines.<engine id>.cli_path` in `settings.yaml` (for example `engines: {codex-cli: {cli_path: /opt/codex/bin/codex}}`), and `obt doctor` shows it as found in `settings`. **Find it automatically** removes it. A path that does not point at a program is ignored and the app looks for the tool as usual; `obt doctor` says so. The Gemini and Codex CLIs installed with npm also need `node`, which the app looks for in the same places.

### Usage limits and rate limits

When your plan's usage limit (or an API rate limit) is reached, the translation **pauses** instead of failing. The Translate screen shows a banner with the time the engine expects the limit to reset, and a countdown.

- Click **Resume now** after that time; or turn on **Resume automatically** in the banner (it works while the book's Translate screen stays open in your browser; it is remembered per book); or start the app with `obt serve --auto-resume`, which resumes by itself.
- With the command line, `obt translate` exits with code `75` and prints the time; run `obt translate --resume <project>` then.
- Nothing is lost while paused, and you can change settings (another engine, another model) before you resume.

If the engine says you are signed out, the run pauses with **"the engine needs you to sign in"**. Sign in again yourself (`claude`, then `/login`; `codex login`; or a new `GEMINI_API_KEY`), then click **Resume**.

### Import errors

| Message | Meaning |
|---|---|
| `encrypted: … DRM-protected books are not supported` | The EPUB is protected by DRM. OpenBookTranslation does not remove DRM; use a DRM-free copy |
| An unsupported file type | Only `.epub`, `.docx`, `.pdf`, `.txt` and `.md` files are supported |
| `… has no text layer (a scanned book?)` | The PDF is made of page images. Reading it needs OCR: install the `pdf` extra; see [PDF books](#pdf-books) |
| `install openbooktranslation[pdf]` | `OBT_PDF_READER=docling` is set but docling is not installed; install the extra or unset the variable (see [PDF books](#pdf-books)) |
| `docling could not convert …` | docling failed on this PDF. Check the log (`logs/obt.log`); a PDF re-saved by another program (or printed to PDF) often converts |
| `encrypted: … password-protected` | The PDF needs a password. Remove the password with the program that made it, then import it again |
| The book is too large | The default upload limit is 200 MB; raise `max_upload_mb` in `settings.yaml` (see below) |
| Other `invalid_book` errors | The file is damaged or not a valid EPUB. Opening and re-saving it with an EPUB editor (such as Calibre or Sigil) often helps |

### Other problems

- **"Address already in use"** with `--port`: another program uses that port. Pick another one, or leave `--port` out.
- **Failed parts:** retry them from the Translate screen (**Retry**) or start a new run; only the failed and remaining parts are sent. In Review, filter by *Failed* to see them.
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
install.json               written by the installer: how the app was installed (for updates)
logs/obt.log               the log
logs/update.log            what the last update or uninstall did
run/                       the running app's address (instance.json) and its lock
projects/<book>/           one folder per book
  source.epub              a copy of the original
  project.sqlite           every paragraph, its translation and the run history
  pipeline.yaml            the book's settings (what Book settings edits)
  glossary.yaml            the glossary
  cover.jpg                the cover you chose for EPUB and PDF exports (if any)
  output/                  your exports, named "Title - Author.epub" (and .pdf, .docx…)
```

**Backups.** Stop the app (**Quit**, or Ctrl-C in a terminal) and copy the data folder, or just one project folder, anywhere. To restore, copy it back. A project folder is self-contained, so you can also move it to another computer.

**Settings.** `settings.yaml` in the data folder is optional; the [settings window](#settings) writes it for you. It accepts `log_level`, `host`, `port`, `default_engine` and `default_model` (the engine and model of new books), `default_target_language`, `default_preset`, `max_upload_mb`, `pipeline_defaults` (the book settings new books start from) and `updates` (`auto: true` or `false`, the [update check](#updates) answer; `last_check` is written by the app):

```yaml
port: 8765
default_engine: anthropic-api
max_upload_mb: 400
```

## 9. Privacy

- The app runs only on your computer. Its server listens on `127.0.0.1`, so other devices on your network cannot reach it.
- There is no telemetry and no analytics. The interface loads nothing from the internet.
- The update check is off until you turn it on in Settings → About ([ADR 0011](adr/0011-opt-in-update-check.md)). When it is on, the app fetches `https://pypi.org/pypi/openbooktranslation/json` at most once a day, with a generic user agent and no identifier. **Check now** makes the same single request when you click it.
- The only data that leaves your computer is the text sent to the engine you choose, under that engine's own terms.
- Your credentials stay with the vendor's tools (`claude`, `ant`, `codex`, `gemini`, or variables such as `ANTHROPIC_API_KEY` and `GEMINI_API_KEY`); OpenBookTranslation never reads or stores them. The one exception is an Anthropic API key you choose to save: it goes to your system's keychain, never to the app's files or the browser ([ADR 0010](adr/0010-api-key-in-os-keychain.md)).
- With Ollama, the text stays on your computer (unless you point `OLLAMA_HOST` at another machine).

## 10. Please translate responsibly

Translate books you have the right to translate: public-domain works, your own texts, or books for personal use where your local law allows it. Do not use this tool to distribute copyrighted translations. DRM-protected files are not supported.

OpenBookTranslation is an independent project. It is not affiliated with or endorsed by Anthropic. It is "Powered by Claude" when you use a Claude engine.

## 11. What comes next

Planned for later releases (see [the epics](epics/README.md)):

- the interface in other languages

Found a problem or have an idea? Open an issue on [GitHub](https://github.com/AlvaroVeloso070/openbooktranslation/issues).
