# ADR 0003: Handle EPUB with zipfile + lxml and rewrite XHTML in place

- **Status:** Accepted
- **Date:** 2026-12-04

## Context

The translated book should look like the original: same CSS, fonts, images, links, footnotes and table of contents. The usual Python EPUB library, `ebooklib`, rebuilds the package from its own object model, which can drop or alter resources. It is also AGPL-licensed, which conflicts with our permissive license ([ADR 0006](0006-license-apache-2.md)).

## Decision

- **Read:** treat the EPUB as a zip. Parse `META-INF/container.xml`, then the OPF (manifest, spine, metadata), then each spine XHTML document, all with `lxml`.
- **Segment:** extract blocks with stable locators (xpath) and inline placeholders.
- **Write:** copy every zip entry unchanged, except:
  - the spine XHTML documents (and `nav.xhtml` and `toc.ncx`) whose blocks were translated, which are rewritten in place
  - the OPF, where `dc:language` is updated
- **Packaging rules:**
  - `mimetype` must be the first entry, stored uncompressed
  - preserve the original entry order and compression where possible
  - never follow paths outside the archive (zip-slip protection)

## Consequences

- Maximum fidelity: unknown or vendor-specific files pass through untouched.
- No AGPL dependency.
- We own a small amount of EPUB plumbing (container, OPF, NCX), covered by round-trip tests and optional epubcheck runs.
- Encrypted or DRM-protected EPUBs are detected (`META-INF/encryption.xml` with encrypted spine items) and rejected.
