# Architecture Decision Records

| # | Decision | Status |
|---|---|---|
| [0001](0001-python-and-uv.md) | Python 3.12+ with uv | Accepted |
| [0002](0002-llm-engines-via-user-owned-cli-no-credentials.md) | LLM engines through the user's own tools, never their credentials | Accepted |
| [0003](0003-epub-in-place-xhtml-rewrite-zip-lxml.md) | EPUB via zipfile + lxml, in-place XHTML rewrite | Accepted |
| [0004](0004-frontend-sveltekit-static-foliate-js.md) | SvelteKit static frontend + foliate-js preview | Accepted |
| [0005](0005-local-storage-project-folder-sqlite.md) | One folder + one SQLite DB per project | Accepted |
| [0006](0006-license-apache-2.md) | Apache-2.0; no copyleft deps in core | Accepted |
| [0007](0007-pdf-import-via-docling-converted-to-epub.md) | PDF import through docling (`pdf` extra), converted to EPUB at import | Accepted |
| [0008](0008-ereader-optimization-pass.md) | EPUB exports optimized for e-readers in a separate pass (cover, page list, EPUB 2 upgrade; Pillow) | Accepted |

## Format

Each ADR has these sections:
- **Status:** Proposed, Accepted, or Superseded by NNNN
- **Date**
- **Context**
- **Decision**
- **Consequences**
- **Alternatives considered** (optional)

Number new ADRs sequentially, and never rewrite an accepted ADR. Supersede it with a new one instead.
