# ADR 0001: Python 3.12+ with uv as the implementation language

- **Status:** Accepted
- **Date:** 2026-12-04

## Context

The tool must:
- drive LLM engines, the MVP being the user's Claude subscription through the official Agent SDK
- parse and rewrite book formats (EPUB first, then PDF and DOCX)
- serve a local web UI

We compared Python and Go; see the [case study](../case-study.md).

## Decision

Implement the backend, the pipeline and the CLI in **Python 3.12+**, managed with **uv**: dependency management, lockfile, and `uvx` distribution.

## Consequences

**Positive:**
- We get the official `claude-agent-sdk` and `anthropic` SDKs.
- We get the strongest document ecosystem: `lxml`, `docling`, `python-docx`.
- Most prior art can be studied directly.

**Negative:**
- No single static binary. Users need `uv` (one-line install) or a packaged build later.

**Mitigation:**
- Ship as a wheel with the built frontend included, runnable with `uvx openbooktranslation`.
- PyInstaller builds can be considered in E10.

**Update (E10):**
- The build backend is **hatchling** with **hatch-vcs** (the version comes from the git tag), instead of `uv_build`: a build hook makes sure the git-ignored UI build is in the package, and `uv_build` has neither build hooks nor VCS versions. `uv` still manages the environment, the lockfile and `uv build`.
- PyInstaller or native installers were not built for the MVP; they stay a possible follow-up if users ask for a download without uv.

## Alternatives considered

- **Go:**
  - pros: single binary, great HTTP and embedding
  - cons: no official Agent SDK, weak EPUB edit-and-repack and PDF libraries
- **TypeScript (Node):** has an official Agent SDK, but its document-processing libraries are weaker than Python's, and Node is heavier to distribute.
