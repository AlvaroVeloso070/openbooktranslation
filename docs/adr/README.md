# Architecture Decision Records

| # | Decision | Status |
|---|---|---|
| [0001](0001-python-and-uv.md) | Python 3.12+ with uv | Accepted |
| [0002](0002-llm-engines-via-user-owned-cli-no-credentials.md) | LLM engines through the user's own tools, never their credentials | Accepted (amended by 0010, 0012) |
| [0003](0003-epub-in-place-xhtml-rewrite-zip-lxml.md) | EPUB via zipfile + lxml, in-place XHTML rewrite | Accepted |
| [0004](0004-frontend-sveltekit-static-foliate-js.md) | SvelteKit static frontend + foliate-js preview | Superseded by 0009 |
| [0005](0005-local-storage-project-folder-sqlite.md) | One folder + one SQLite DB per project | Accepted (amended by 0014) |
| [0006](0006-license-apache-2.md) | Apache-2.0; no copyleft deps in core | Accepted |
| [0007](0007-pdf-import-via-docling-converted-to-epub.md) | PDF import through docling (`pdf` extra), converted to EPUB at import | Accepted (amended by 0013, 0016) |
| [0008](0008-ereader-optimization-pass.md) | EPUB exports optimized for e-readers in a separate pass (cover, page list, EPUB 2 upgrade; Pillow) | Accepted |
| [0009](0009-frontend-react-shadcn.md) | React + shadcn/ui frontend (Vite, Tailwind), foliate-js kept | Accepted |
| [0010](0010-api-key-in-os-keychain.md) | The Anthropic API key can be saved in the OS keychain (`keyring`) | Accepted |
| [0011](0011-opt-in-update-check.md) | Opt-in update check against PyPI; self-update for installer-based installs | Accepted |
| [0012](0012-guided-engine-setup.md) | Guided installation (official vendor installers, on explicit click) and sign-in (terminal window) of engine tools | Accepted |
| [0013](0013-pdf-export-with-typst.md) | PDF export with Typst (`typst` core dependency), rendered from the translated EPUB | Accepted |
| [0014](0014-translated-title-and-export-file-names.md) | The engine suggests the title and authors in the target language (editable, stored per language); exports are named `<Title> - <Authors>.<ext>` | Accepted |
| [0015](0015-web-ui-translations.md) | The web UI in English, Portuguese and Spanish: typed message catalogs (no i18n library), the language kept in the browser | Accepted |
| [0016](0016-built-in-pdf-reader-pypdfium2.md) | Built-in PDF reader with pypdfium2 (core dependency); docling is used when the `pdf` extra is installed, `OBT_PDF_READER` forces one | Accepted |
| [0017](0017-optional-embeddings-without-pytorch.md) | Optional multilingual embeddings from Ollama or ONNX Runtime (`embed` extra), no PyTorch: `meaning` QA check, similar passages, diverse sampling | Accepted |
| [0018](0018-app-window-via-chromium-app-mode.md) | `obt launch` opens the app in its own window (a Chromium-based browser in app mode, with its own profile); closing the last window stops the app | Accepted |
| [0019](0019-no-shell-commands-in-the-ui.md) | The UI never asks the user to run a command: add-ons (`embed`, `pdf`) install and the app restarts in one click, through the update helper | Accepted |
| [0020](0020-review-as-checked-edits-and-an-engine-per-stage.md) | The LLM review answers with span edits, each checked before it is applied; the analysis and the review can each use their own engine and model | Accepted |

## Format

Each ADR has these sections:
- **Status:** Proposed, Accepted, or Superseded by NNNN
- **Date**
- **Context**
- **Decision**
- **Consequences**
- **Alternatives considered** (optional)

Number new ADRs sequentially, and never rewrite an accepted ADR. Supersede it with a new one instead.
