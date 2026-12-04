# ADR 0006: Apache-2.0 license; no copyleft dependencies in the core

- **Status:** Accepted
- **Date:** 2026-12-04

## Context

This is a personal open-source project that others may reuse or embed. Some convenient libraries are AGPL (`ebooklib`, `PyMuPDF`/`pymupdf4llm`). Depending on them would force the whole project under the AGPL.

## Decision

- License the project under **Apache-2.0**.
- Core and default extras must use permissive dependencies (MIT, BSD, Apache-2.0, PSF, MPL-2.0).
- Adding a GPL or AGPL dependency requires a new ADR, and it must be an isolated optional extra.

## Consequences

- EPUB is handled with `zipfile` + `lxml` ([ADR 0003](0003-epub-in-place-xhtml-rewrite-zip-lxml.md)); PDF with `docling` (MIT).
- CI checks dependency licenses (e.g. `pip-licenses` with an allowlist) starting in E00.
