# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). Versions come from git tags (`v0.1.0` → `0.1.0`); see [CONTRIBUTING.md](CONTRIBUTING.md#releasing).

## [Unreleased]

### Added

- **Website:** OpenBookTranslation now has a website, [openbooktranslation.app](https://openbooktranslation.app), in English, Portuguese and Spanish. **Settings → About** links to it next to the source code, and it is the project's homepage on PyPI and GitHub.
- **Support the project:** **Settings → About** and the README have a **Buy me a coffee** button for anyone who wants to support the creator. It is a plain link; the app loads nothing from Buy Me a Coffee.
- **See every correction at once:** in Review, **Needs attention** and **Corrected** have a **Show changes** switch, on by default, that marks what the review pass changed in every corrected paragraph, without opening them one by one. A paragraph's own **Hide changes** still works.
- **Misaligned paragraphs:** when a model drifts while translating, each paragraph can end up with the translation of the next one, and nothing noticed it because every paragraph got an answer. With the meaning checks on, the checks now flag a run of paragraphs whose translations belong to their neighbours as **Misaligned**, an error that says to retranslate them.
- **One dialogue style for the whole book:** a translation could open some lines of dialogue with a dash and put others between quotation marks, even in the same chapter. The analysis now chooses the style published fiction in the target language uses (always quotation marks for English, German or Japanese, and dashes for Portuguese, Spanish or Russian, whatever a small model answers), and **Glossary and style** lets you change it (dashes, quotation marks or no rule). The translation and the review follow it, and the checks flag paragraphs of dialogue that do not (**Dialogue** in Review), so the review corrects them.

### Changed

- **With a local model, the review reads every paragraph:** the checks catch few of a small model's mistakes (about 2% of those found in a six-language evaluation with gemma4:e4b), so a review of only the flagged paragraphs saw almost nothing. **Paragraphs to send** has a new default, **Automatic**: every paragraph with Ollama, where requests cost nothing, and only the flagged ones with the other engines. The review is told that an unflagged paragraph is most likely right and only to fix real errors; it answers only for the paragraphs it changes, and sends up to `engine.concurrency` requests at a time. Books created before keep their setting. In that evaluation, about half of the changes fixed an error and fewer than one in ten made things worse.
- **Glossary names as books in the target language write them:** the analysis now asks for the established form of a famous character, person, place or work (Dom Quixote, Liev Tolstói), for names in another alphabet transliterated the way the target language does, and for titles and forms of address translated (Monsieur, Herr, Monseigneur), and its style notes now say how characters address each other and how the book writes dates and times. A small model still misses some (it kept "Seine" in Portuguese).
- **No more commands to type:** when the in-app meaning checks need the `embed` add-on, **Settings → Quality → Meaning checks** now has an **Install add-on** button. The app closes, installs it and opens again, and says whether it worked. The setup assistant installs it once you finish it, so the app restarts only once. A PDF import that needs the `pdf` add-on offers the same button. Both work for an app installed with the installer; any other install gets a sentence instead of a command. **Settings → Advanced** gets **Restart now** for a change that needs a restart, and the screen after **Quit** no longer suggests a terminal command ([ADR 0019](docs/adr/0019-no-shell-commands-in-the-ui.md)).

### Fixed

- **E-reader export of books with a contents page:** when the book's navigation document is also one of its pages, the generated page numbers were placed where it allows only a heading, a list and links, so the exported EPUB was invalid (epubcheck reported errors). They now go inside the heading and the links.
- **E-reader export of older EPUBs:** turning an EPUB 2 book into EPUB 3 left markup EPUB 3 rejects, so many real books exported with epubcheck errors they did not have before. The upgrade now also fixes it: the `meta` encoding declaration and `meta value=`, empty `<title>`s, links with a `type` that is not a media type, table summaries, more than one `dc:date` (the publication date is kept) and `xsi:type` attributes in the package, and the HTML 4 presentational attributes and elements Project Gutenberg books use (`align`, `valign`, `width`, `bgcolor`, `cellspacing`, `<center>`, `<font>`, `<big>`, ...), which become the CSS that keeps their look. Documents declared as `text/html` that are well-formed XHTML get the XHTML media type, which EPUB 3 needs.
- **The review answers every warning it is shown:** a small model often kept a paragraph as it was without saying whether the warning was wrong, or made a cosmetic change ("toward" → "to") that did not address it, so the paragraph showed **Corrected** with the same warning still there. The review now asks for each warning to be fixed or marked as a false alarm, and gives the paragraphs whose warnings are still unanswered a second look. In Review, a paragraph the review corrected but the checks still flag says **Corrected, still flagged**.
- **Glossary entries no longer add words to the text:** the analysis could propose "O Outro" for "Anderer" or "Padre Peiper" for "Peiper", and the translation then wrote "a O Outro" instead of "ao Outro", and "Padre" where the original has no title. New entries now keep the bare form ("Outro", "Peiper", with the proposal in the note; a title such as "The Death of Ivan Ilyich" keeps its article), every request says to add the articles and contractions each sentence needs, and the glossary check accepts "ao Outro" for "O Outro".
- **Passages the original keeps in another language stay in it:** the checks flagged a song the original leaves in German as untranslated, and the review then translated it, so the song appeared twice in Portuguese. The translation and the review now keep such passages (a song, a quotation, dialect) as they are, and the review marks that warning as a false alarm.
- **A book's notes no longer fail to translate with a local model:** a chapter of many short paragraphs, such as the notes at the end of a book, could make the answer longer than the model allows; it was split in two once, and a half still too long failed whole (119 paragraphs of *The Death of Ivan Ilyich* with gemma4:e4b). It is now split again until the parts fit.
- **Words left in the original are caught:** a few words left untranslated inside a long paragraph ("дуракъ кислый" in an English translation) went unnoticed, because the check judged the whole paragraph. When the original and the translation use different alphabets, the checks now flag such words, and the review translates them.
- **The analysis reads the book, not its table of contents:** it read the opening of each file, and most Project Gutenberg books keep every chapter in one file, so the analysis saw a few hundred words of the first chapter plus the table of contents, and missed the main names (*Les Misérables* got no prose at all). Tables of contents are now left out, a file is read chapter by chapter, and a book that fits the analysis budget (`stages.analyze.max_total_tokens`, about 100,000 characters) is read whole.
- **A page marker no longer leaves a paragraph untranslated:** a small model often dropped an invisible page marker (such as `<a id="Page_13"/>`), and after three tries the whole paragraph stayed in the original (311 words of *Die Verwandlung* with gemma4:e4b). Markers that show nothing are no longer sent to the engine and are put back into the translation at about the same place; the review puts them back in its corrections too.
- **No more `"}, {` at the end of a paragraph:** a local model sometimes left a piece of its JSON answer at the end of a translation, and it reached the book. It is now removed, and the checks flag it if any gets through.
- **The review no longer rewords paragraphs it calls right:** when the review judged every warning on a paragraph a false alarm, it still applied its new wording, which a small model makes worse about as often as better. That wording is now kept out unless it actually clears one of the warnings.
- **A long review request that hits the model's limit is no longer skipped:** the review split nothing, so a chapter with many warnings could hit the length limit of a local model and was left unreviewed, job after job. It is now split in halves until the parts get through.

## [0.3.0] - 2026-12-08

### Added

- **The app opens in a window of its own:** clicking the app's icon now opens it in a window without tabs or an address bar, like an installed app, when Chrome, Chromium, Microsoft Edge or Brave is installed (Edge always is on Windows). Closing the window quits the app. While a book is being translated, the browser first asks whether to leave; if you leave, the translation stops and continues from where it stopped the next time you open the book. **Quit** closes the window too. Without one of those browsers the app opens in a browser tab, as before. **Settings → Advanced → Open the app in** switches back to a tab, and `obt launch --browser` opens one once ([ADR 0018](docs/adr/0018-app-window-via-chromium-app-mode.md)).
- **Meaning checks with embeddings (optional):** an embedding model compares the meaning of the original and the translation across languages, without engine requests. The checks then also flag **sentences left out of the translation, or added to it** (shown as **Meaning** in Review), and the review pass corrects exactly those parts. With it, each request can also carry the most similar passages already translated elsewhere in the book (so recurring phrases and voices stay the same), and the analysis can read varied passages instead of only chapter openings. The model runs in your own Ollama (`bge-m3`) or inside the app (the `embed` add-on, about 155 MB, and a model of about 130 MB downloaded once); none of it needs PyTorch. Turn it on in **Settings → Quality → Meaning checks**, which also downloads the model with progress, or in the new **Also check the meaning?** step of the setup assistant. It is off by default, and when the model is missing or Ollama is not running the translation goes on without it. `obt embeddings list|pull` manage the in-app models ([ADR 0017](docs/adr/0017-optional-embeddings-without-pytorch.md)).
- **Review progress and time spent:** the Translate screen used to show 100% and "Finishing up" for as long as the review ran. The review now has a progress bar of its own, with its time left and speed, and the screen says how long the translation, the review and the whole book took (time paused waiting for a usage limit is not counted).
- **Default engine and model in Settings:** **Settings → Translation** now opens with **Default engine and model for new books**, the same select as a book's, instead of a hint that sent you to the Engines cards. Translation comes before Engines in the settings window, and the default engine's card shows its model.

### Changed

- **Parallel requests keep the context:** with *Parallel requests* above 1, the requests used to take neighbouring passages of the same chapter, so a passage could be sent before the one just before it was translated, and went without it as context (a dialogue across the cut, who is speaking, how characters address each other). Now each request works on a different chapter, in order, so every passage gets the text before it, as with one request at a time. When fewer chapters are left than requests, a long chapter is split in two, and only the passage where its second half starts misses that context.

### Fixed

- **Time left and speed with parallel requests:** with several requests at once, the answers arrive in bursts (requests that started together finish within seconds of each other), and the time left was measured from the time between answers: at the start of a run it could say "less than a minute" for a job of an hour, and it stayed too optimistic for a while. Each part done now reports how long its request took and how many requests are running, and the speed is measured from that.
- **The analysis keeps showing after you switch screens:** **Run analysis** used to stop saying the book was being analyzed once you went to Review, Preview or Export and came back, while the analysis was still running; clicking it again or **Start translation** then failed with a misleading "in use by another process". The analysis now runs in the background: the Translate screen shows it running whenever you come back, says once when it is done (or why it failed), and keeps the translation from starting until it ends. For the API, `POST /api/projects/{slug}/analyze` answers 202 at once; follow it with `GET /api/projects/{slug}/analysis` or the book's `analysis` field. Starting a translation or another analysis meanwhile is a 409 `job_running`.
- **Review rail:** clicking a chapter in the rail now lands on that chapter; on a long book the list used to scroll past it while the chapters in between loaded. Chapters with nothing in the current filter or search are dimmed in the rail instead of doing nothing when clicked.
- **Browsers no longer offer to translate the app:** the page mixes the interface language with book text in other languages, so Chrome kept offering to translate it.
- **Settings:** a value still being typed is saved when you close the settings window (with Escape or a click outside), and settings that were loading while you saved no longer bring back the old values.
- **Translate:** the paragraph count and status now line up with the big percentage, and a long status is cut short instead of wrapping.
- **Linux:** the app's icon no longer shows as a generic one in GNOME when another app left a stale icon cache; installing the shortcuts rebuilds it.
- **Engine select:** engines that are not set up no longer show in a book's engine select, with their models, for the few seconds until their check answers.

## [0.2.0] - 2026-12-07

### Added

- **PDF import without the extra:** PDFs now import in every install, with a built-in reader ([pypdfium2](https://github.com/pypdfium2-team/pypdfium2), a few MB). It takes the chapters from the PDF's bookmarks (or from the heading sizes), joins paragraphs across columns and pages and words split by a hyphen, keeps lists, code and inline styles, drops running headers and page numbers, moves footnotes to the end of their chapter, and turns figures (pictures and drawings with a "Figure N" caption) into pictures. A 400-page book converts in about 15 seconds. The `pdf` extra (docling) is now optional: when it is installed it is used instead, and it adds OCR for scanned PDFs and better tables. `OBT_PDF_READER=basic|docling` chooses the reader ([ADR 0016](docs/adr/0016-built-in-pdf-reader-pypdfium2.md)).
- **The review can mark false alarms as fine:** the quality checks are mechanical, and some of their findings are wrong (a glossary term can be right in one passage and wrong in the next: "the house" is a room here and the building there). The optional review pass now judges each finding it is sent: when it is a false alarm, the finding is marked as fine with the review's reason, instead of staying open. The Review screen shows it as **marked as fine by the review**, with the reason and the model that decided, and tags the paragraph **Confirmed by the review**; **Undo** brings the finding back. Your own **Mark as fine** and **Undo** still win.

### Changed

- **Books show their translated title:** when you add a book, the engine is asked for its title and authors in the language you translate into. The library, the sidebar and the book's screens show that title, and the Translate screen shows the original title and authors in parentheses, smaller and muted. Search finds a book by either title. If the engine cannot answer, the book is still added, and the first translation run asks again.
- **More glossary terms with Ollama:** the book analysis now sends a local model several shorter requests (about 6000 tokens of the book each) instead of one long one, so small models such as Gemma 4 E4B find many more names and terms. Each request is told the terms already found. Other engines still send one request; `stages.analyze.batch_tokens` in `pipeline.yaml` sets the size for any engine.
- **Importing a PDF:** the import sheet now says that support for complex PDFs is still in development: layouts with columns, tables, footnotes or scanned pages may not convert well, so check the chapters before translating.

### Fixed

- **PDF books had no cover:** a PDF imported with no cover in the library and in its exports, because a PDF has no cover image to find. The first page is now rendered as the book's cover at import (with either reader). Books imported before keep no cover: import the PDF again, or choose an image on the Export screen.
- **"Stray markup" on text between angle brackets:** an editor's notes such as `<Aqui estavam os seus cabelos>` (common in scholarly editions and drafts) were reported as markup tags the original does not have, when the original was in another script. Only HTML elements (`<em>`, `<span class="…">`, `<br/>`) count as markup now. Run the review again to clear the old warnings.

## [0.1.2] - 2026-12-06

### Added

- **Start Ollama:** when Ollama is installed but not running, its card in Settings → Engines (and the setup assistant) has a **Start Ollama** button. It opens Ollama's own program, which keeps running after you close OpenBookTranslation, and waits until Ollama answers. On Linux, where Ollama runs as a system service that needs your password, it shows the command to run instead.
- **Ollama starts when you use it:** a translation, retranslation or analysis with Ollama starts it when it is installed on this computer but not running, waits for it (up to 30 seconds) and goes on. The book's engine select also has a **Start Ollama** item, so its models can be listed and picked.

### Changed

- **Engine select:** a book's engine select lists only the engines that are set up; one that is not installed, not signed in or not answering is left out (the book's own engine stays, with what is wrong). **Set up another engine…** at the bottom opens Settings → Engines. The fake engine (for tests and demos) is no longer listed there, unless the app runs in demo mode or the book already uses it.

### Fixed

- **Windows:** installing Ollama, Claude or the Codex CLI from the app (or with `obt engines install`) no longer fails at once with "Could not start powershell.exe: Access denied". Microsoft Defender blocked the vendor's install command (`irm … | iex`) when it was passed on PowerShell's command line; it now goes in on PowerShell's standard input. When Windows still refuses to start an installer, the message says an antivirus may have blocked it.
- **Windows:** the Ollama installer no longer fails with "the module 'Microsoft.PowerShell.Security' could not be loaded" when the app was started from PowerShell 7: Windows PowerShell now runs without PowerShell 7's `PSModulePath`.
- **Windows:** installer output in Portuguese, Spanish and other languages shows its accents instead of "�" (Windows PowerShell writes in the console's code page, not UTF-8).
- **Ollama:** when Ollama is installed but not running, Settings → Engines says so, instead of offering to install it again.
- **Glossary and style:** the panel is now about half the window wide (at least 44rem); it was much narrower than intended, which cramped the glossary table.
- **Settings (Portuguese and Spanish):** the **Quality** section's name no longer breaks across two lines in the side menu.
- **Translate:** the speed, the time left and the expected finish no longer go blank after you switch screens or reload the page while a book is translating; they come back at once instead of after a few more paragraphs.
- **Import:** a long book file name no longer stretches the import sheet past the window; it is cut short, with the full name on hover.

## [0.1.1] - 2026-12-06

### Added

- **Interface in Portuguese and Spanish:** the web UI is now available in English, Portuguese (Brazil) and Spanish. Pick the language on the setup assistant's welcome step or in **Settings → Appearance → Interface language**; the change is immediate and kept in this browser. Until you choose, it follows your browser's language. Dates, numbers and language names follow it too. Messages from the server, the CLI and the logs stay in English.

### Changed

- **Ollama:** the suggested model is now `gemma4:e4b` (about 6.6 GB), checked on a whole book; it was `gemma3:4b`.
- **Ollama:** Settings → Engines can download any model by name (**Download a model**, e.g. `qwen3:8b`), with progress and **Cancel download**, not only the suggested one.
- **Book settings:** the output format, the PDF page size and the e-reader options are no longer shown there; they are chosen on the Export screen.
- **Glossary and style:** the analysis, its style notes and the glossary moved out of Book settings. A **Glossary and style** card on the Translate screen shows the glossary's size, the style notes and the last analysis, with **Run analysis** and **Edit glossary**; the panel it opens has the style notes and the glossary, now with **Filter terms** and **Save and analyze**.
- **Style instructions:** **Settings → Translation** sets the style instructions new books get; each book can change them in its Book settings (**Use the default** copies them back). Applying a preset now keeps the book's style instructions.

### Fixed

- **Book settings:** a book added as **Careful** showed **Quick** as its preset. The preset is now recognised whatever engine, model and output options the book got, with the app's defaults from Settings applied as when the book was added; applying a preset keeps the book's engine and model instead of switching to Claude.
- **Ollama:** the book analysis no longer fails with "the prompt is longer than the context length": the context window (`num_ctx`) now grows with the request, up to the model's own limit, and a request that cannot fit says which setting to lower.
- **Analysis:** an answer with a missing `style_notes` field, or with a few malformed terms, no longer throws away the whole analysis; the valid terms are kept.
- **Translation with small models:** when some blocks of a chunk lose their formatting marks (placeholders), the valid blocks are saved and only the broken ones are retried, with the reason they were rejected; nested marks around the same text (`<span><em>word</em></span>`) are sent as one; and marks a model invents are removed instead of failing the chunk.
- **Ollama:** **Quit** (and Ctrl-C, or a restart for an update) now unloads the models the app used from memory; Ollama used to keep them loaded (several GB) after the app had stopped. Ollama itself keeps running; quit it from its tray icon if you want.
- **Windows:** when the app runs from its shortcut (`obt-app`), the engines' command-line tools (`claude`, `codex`, `gemini`) no longer open console windows over the browser, which stole the focus and closed open menus.

## [0.1.0] - 2026-12-05

The first release (MVP).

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
  - **Setup buttons in Settings → Engines:** each card offers what its engine needs: **Install…** (the exact command, its vendor and documentation first, then the installer's live output with **Cancel install**; installers that need a password open in a terminal window), **Open sign-in window** (then "Waiting for you to sign in…" until the engine is ready, checked every 5 seconds for up to 10 minutes), **Download** for Ollama's suggested model, **Check again**, **Show command** (the manual steps as text) and **Use a different location…**.
- **Setup assistant:** on the first start, a short assistant asks which AI you already use (Claude Pro or Max, ChatGPT, a Google account, free and offline with Ollama, or an Anthropic API key, each with its live status), installs its tool, signs you in, asks the update question and makes it the engine of new books. Every step can be skipped; it does not open again once finished or closed (installs that already have books or a default engine never see it), and **Set up an engine…** in Settings → Engines or the command palette reopens it.
- **Pipeline:** `fast` and `quality` presets, editable as `pipeline.yaml` or in the interface; languages, model, effort, chunk size, context, style prompt and a glossary. Translations are checked for placeholders (inline formatting) and retried or split when the engine returns invalid output.
- **Quality stages** (on in the `quality` preset): an analysis before translating proposes glossary entries and style notes (`obt analyze`, or **Run analysis now**); free checks after each run flag broken formatting, odd lengths, untranslated text, unused glossary terms and stray markup (`obt qa`; language detection with the optional `qa` extra); an optional review pass lets the engine correct flagged parts, never your edits. Review filters by finding and shows the corrections as a diff.
- **Bilingual EPUB** export (EPUB and PDF books): each paragraph of the original followed by its translation (`--format bilingual-epub`).
- **EPUB exports ready for Kindle and Kobo:** the cover shows in the device library and fills the screen; page numbers (about 1850 characters per page) make Kindle show "Page x of y" instead of locations; EPUB 2 books become EPUB 3; complete table of contents, landmarks and metadata, and an identifier of their own. Choose your own cover with **Choose cover** on the Export screen or `obt export --cover`. Settings under `output.ereader` in `pipeline.yaml`.
- **PDF export** for every book ([ADR 0013](docs/adr/0013-pdf-export-with-typst.md)): `--format pdf`, or **PDF** on the Export screen. Made from the translated book with Typst (the `typst` package, about 30 MB more per install): a cover page (your chosen cover or the book's own, SVG covers included), a title page, a table of contents, justified and hyphenated text, page numbers, images, tables and notes. Page size A5, A4, Letter or 6×9 in (`output.pdf` in `pipeline.yaml`). Arabic, Hebrew, Indic and CJK text needs fonts installed on the system.
- **Translated title and authors** ([ADR 0014](docs/adr/0014-translated-title-and-export-file-names.md)): at the start of a translation the engine suggests the book's title and authors in the target language (an established title when there is one; names kept or transliterated, never translated). Edit them, ask again or go back to the original on the Export screen, with `obt metadata` or through the API (`GET/PUT/DELETE /api/projects/{slug}/metadata`, `POST .../metadata/suggest`); your edit is never replaced by a suggestion. They go inside EPUB, Word and PDF exports.
- **Export file names:** exports are named after the book's title and authors in the target language, `output/<Title> - <Authors>.<ext>` (for example `Três Fábulas de Esopo - Esopo.epub`; `.bilingual.epub` for the bilingual EPUB), the same name on disk and in the download. Text and Markdown books without a title are named after the file you imported. `--out` chooses another path.
- **Resumable jobs:** every block is tracked in a per-project SQLite database. A usage or rate limit pauses the job (with the reset time when the engine reports it); resume it later without resending finished work. Crashes and restarts are recovered.
- **Web interface** (`obt serve`, on `127.0.0.1` only): Library, Configure (with an engine health check), Run (live progress, pause, resume, cancel), Review (side-by-side editor with placeholder chips, retranslate a block), Preview (in-browser reader) and Export. Fonts and scripts are bundled; nothing is fetched from the internet.
- **Command line:** `obt translate`, `obt projects list|show|delete`, `obt export`, `obt metadata`, `obt analyze`, `obt qa`, `obt doctor`, `obt serve`, `obt version`.
- **Packaging:** one command runs everything: `uvx openbooktranslation serve`. The wheel ships the built interface, so Node.js is not needed.
- **Windows:** the tests and the wheel's install-and-serve check run on Windows in CI (and the tests on macOS). On Windows, a Codex or Gemini run that times out or is cancelled is stopped with its whole process tree, Ctrl-Break stops `obt serve` cleanly, and a busy port is never shared with another server.
- **One-line installer** for Linux, macOS (`curl -LsSf …/releases/latest/download/install.sh | sh`) and Windows (`powershell -ExecutionPolicy Bypass -c "irm …/install.ps1 | iex"`): installs uv if needed, the app with `uv tool install` (options `--with pdf,qa`, `--no-launch`, `--no-desktop`), an **OpenBookTranslation** entry in the app menu / `~/Applications` / Start menu and on the desktop, and opens the app. `obt uninstall [--purge]` removes it again (keeping your books unless `--purge`).
- **App launcher:** `obt launch` (what the icons run; `obt-app` without a console window) starts the app in the background or brings you back to the one already running; **Quit** in the sidebar's ⋯ menu or the command palette stops it. `obt shortcuts install|remove` manages the icons.
- **Updates, opt-in:** the setup assistant (or Settings → About, while there is no answer) asks once whether the app may check PyPI for new releases (at most daily, no identifier; see [ADR 0011](docs/adr/0011-opt-in-update-check.md)); **Check now** checks on demand. Installs made by the installer update with **Update and restart** (or at launch, with automatic checks on) and say "Updated to X" afterwards; other installs are shown the command to run.
- **Documentation:** a [user guide](docs/user-guide.md).

### Security

- The server binds to `127.0.0.1`, checks `Host` and `Origin`, limits upload sizes and sends a strict Content Security Policy. FastAPI's built-in OpenTelemetry support is switched off: there is no telemetry.
- The app contacts nothing by itself unless you turn on the update check; then only `pypi.org`, once a day at most.
- PDF exports are compiled in a temporary folder that holds only the book's checked images, with no Typst packages, so a book cannot make the PDF read other files or the network; book text never becomes Typst markup. SVG images lose their links to other files first.

[Unreleased]: https://github.com/AlvaroVeloso070/openbooktranslation/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/AlvaroVeloso070/openbooktranslation/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/AlvaroVeloso070/openbooktranslation/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/AlvaroVeloso070/openbooktranslation/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/AlvaroVeloso070/openbooktranslation/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/AlvaroVeloso070/openbooktranslation/releases/tag/v0.1.0
