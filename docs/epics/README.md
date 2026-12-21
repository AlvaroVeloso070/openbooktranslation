# Epics: implementation plan

The implementation is split into epics. Each one is sized for one or a few focused coding sessions. Start a session by pointing it at one epic file; each file has a ready-made **kick-off prompt**.

## Index

| Epic | Title | Depends on | MVP | Status |
|---|---|---|---|---|
| [E00](E00-foundation.md) | Foundation: tooling, CI, CLI skeleton | none | ✅ | Done |
| [E01](E01-document-model-and-formats.md) | Document model and formats (EPUB, TXT, MD) | E00 | ✅ | Done |
| [E02](E02-project-storage.md) | Project storage (folder + SQLite) | E01 | ✅ | Done |
| [E03](E03-engines.md) | Engine abstraction, fake and Claude engines | E00 | ✅ | Done |
| [E04](E04-pipeline-core-and-cli.md) | Pipeline core, jobs and CLI | E02, E03 | ✅ | Done |
| [E05](E05-web-api.md) | Web API (FastAPI + SSE) | E04 | ✅ | Done |
| [E06](E06-web-ui.md) | Web UI (SvelteKit + foliate-js) | E05 | ✅ | Done |
| [E07](E07-quality-stages.md) | Quality stages: analyze, QA, review, bilingual | E04 (UI parts: E06) | | Done |
| [E08](E08-more-input-formats.md) | More input formats: PDF, DOCX | E01, E04 | | Done |
| [E09](E09-more-engines.md) | More engines: Codex CLI, Gemini CLI, Ollama | E03 | | Done |
| [E10](E10-packaging-and-release.md) | Packaging, release, user guide | E06 | ✅ (last) | Done |
| [E11](E11-ereader-optimized-export.md) | E-reader optimized EPUB export (Kindle, Kobo) | E04, E06, E08 | | Done |
| [E12](E12-api-for-ui-v2.md) | API for the v2 web UI: models, settings, API key in the keychain, covers, dismissals | E05, E07, E09, E11 | | Done |
| [E13](E13-web-ui-v2.md) | Web UI v2 (React + shadcn/ui), replacing SvelteKit | E06, E07, E11, E12 | | Done |
| [E14](E14-installer-and-updates.md) | One-line installer, desktop launcher and opt-in self-update | E10 (released), E15-1 | | In progress |
| [E15](E15-guided-engine-setup.md) | Guided engine setup (install, sign-in) and first-run assistant | E09, E13 | | In progress (all stories done; waiting for the clean-machine demonstration) |
| [E16](E16-pdf-export-and-translated-titles.md) | PDF export (Typst), and the translated title and authors in the exports and their file names | E04, E05, E07, E08, E11, E13 | | In progress (all stories done; the manual checks remain) |
| [E17](E17-multilingual-embeddings.md) | Multilingual embeddings (Ollama or ONNX, no PyTorch): meaning QA check, similar passages, diverse sampling | E04, E07, E09 | | In progress |
| [E18](E18-quality-pipeline-v2.md) | Quality pipeline v2: evaluation harness, vetted glossary, review as checked edits, an engine per stage | E07, E09, E13, E17 | | In progress |

Status values: `Not started`, `In progress`, `Done`. Update this table when an epic changes status.

## Dependency graph

```
E00 ──┬──► E01 ──► E02 ──┐
      │                  ├──► E04 ──► E05 ──► E06 ──► E10
      └──► E03 ──────────┘     │                │
             │                 ├──► E07 ◄───────┘ (UI parts)
             └──► E09          └──► E08 (also needs E01)
```

- **MVP:** E00 → E01 → E02 → E03 → E04 → E05 → E06 → E10. E03 can run in parallel with E01 and E02.
- **After the MVP:** E07, E08 and E09 are independent of each other. E11 builds on the export stage (E04), the web UI (E06) and the EPUB builder (E08).
- **UI v2:** E12 (backend) and E13 (React UI, [ADR 0009](../adr/0009-frontend-react-shadcn.md)) replace the MVP UI with the design of `prototype/web-v2`. E13's foundation (scaffold, shell, client, library) can start alongside E12; its screens need E12's endpoints.
- **Distribution:** E14 (installer, launcher, self-update; [ADR 0011](../adr/0011-opt-in-update-check.md)) needs a published release with Windows in CI (E10 follow-ups) and E15-1's tool lookup outside `PATH`. E15 (guided engine setup; [ADR 0012](../adr/0012-guided-engine-setup.md)) can start with E15-1; its assistant asks E14's update question. Order: finish E10 → E15-1 → E14 → rest of E15.
- **Exports:** E16 (PDF export, [ADR 0013](../adr/0013-pdf-export-with-typst.md); the translated title and the export file names, [ADR 0014](../adr/0014-translated-title-and-export-file-names.md)) builds on the export stage (E04), the formats (E08), the e-reader pass and covers (E11) and the v2 UI (E13).

## Definition of Done

This applies to every epic and every story:

- [ ] All stories' acceptance criteria are met and demonstrated (command output, screenshots for UI).
- [ ] **Every item in the epic's *Required tests* section exists and passes.** New behaviour without tests is not done.
- [ ] `uv run pytest` is green and offline; branch coverage on `src/` is ≥ 85%.
- [ ] `uv run ruff check .`, `uv run ruff format --check .` and `uv run pyright` are clean (and `pnpm -C web check` / `test` for web epics).
- [ ] No code reads, stores, logs or forwards LLM credentials ([ADR 0002](../adr/0002-llm-engines-via-user-owned-cli-no-credentials.md)), except the Anthropic API key the user saves in the OS keychain, handled only as [ADR 0010](../adr/0010-api-key-in-os-keychain.md) allows.
- [ ] No new GPL or AGPL dependency ([ADR 0006](../adr/0006-license-apache-2.md)).
- [ ] [architecture.md](../architecture.md), [testing.md](../testing.md) and the ADRs are updated wherever reality diverged from the plan.
- [ ] The epic file's checklist is ticked and its status updated in the index above.
- [ ] Follow-ups discovered along the way are written down in the epic file's *Notes / follow-ups* section, not silently dropped.

## Epic file template

```markdown
# EXX — Title

**Status:** Not started · **Depends on:** … · **MVP:** yes/no

## Goal
One paragraph: what exists after this epic that didn't before.

## Context
Links to architecture sections and ADRs.

## Scope
**In:** …
**Out:** … (and which epic owns it)

## Stories
### EXX-1 Title
As a …, I want …, so that …
**Acceptance criteria**
- …

## Required tests
- [ ] concrete test case …

## Deliverables
Files and modules expected.

## Definition of Done
- [ ] Global DoD (docs/epics/README.md#definition-of-done)
- [ ] Epic-specific items …

## Kick-off prompt
> Implement epic EXX following docs/epics/EXX-….md …

## Notes / follow-ups
```
