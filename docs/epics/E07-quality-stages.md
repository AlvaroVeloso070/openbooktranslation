# E07: Quality stages (analyze, QA, review, bilingual output)

**Status:** Not started · **Depends on:** E04 (UI parts: E06) · **MVP:** no

## Goal

Raise translation quality and consistency:
- an **analyze** stage builds an editable glossary and style notes before translating
- deterministic **QA checks** and an optional **LLM review pass** run after translating
- a **bilingual EPUB** output (original paragraph followed by its translation)

## Context

- [architecture.md §4](../architecture.md#4-pipeline): analyze, review and rebuild stages; `quality` preset
- [architecture.md §5](../architecture.md#5-engines): `complete_json`

## Scope

**In:**
- `pipeline/stages/{analyze,review}.py`
- `pipeline/prompts/{analyze,review}.j2`
- the `qa/` package
- the `bilingual-epub` writer
- API endpoints and UI panels for analysis results and QA findings

**Out:**
- New engines (E09)
- New input formats (E08)

## Stories

### E07-1 Analyze stage
As a user, I want names and key terms identified up front, so that they are translated consistently across the book.

**Acceptance criteria**
- Samples blocks: the first N tokens of each chapter (configurable) plus headings.
- Calls `engine.complete_json` with a schema `{terms: [{term, translation, note, kind: name|place|term}], style_notes: str}`.
- Merges the results into `glossary.yaml` without overwriting user entries; new entries are marked `source: analyze`.
- Style notes are stored in `pipeline.yaml` under `stages.analyze.style_notes`, and the translate prompt includes them.
- Can run alone (`obt analyze SLUG`; `POST /api/projects/{slug}/analyze`) so the user can review before translating.

### E07-2 Deterministic QA checks
As a reviewer, I want automatic flags on suspicious translations, so that I know where to look.

**Acceptance criteria**
- **Checks** in `qa/`:
  - placeholder integrity (re-validation)
  - length ratio outside configurable bounds per language pair
  - untranslated or same-as-source detection (language detection via `lingua-py` plus an identical-text check)
  - glossary violations (the source contains a term but the translation lacks the required rendering)
  - leftover JSON or markup artifacts
- Findings are stored in a new table `qa_findings(block_id, check, severity, message)`, added by migration `0002`.
- Exposed through the API, and shown as badges and filters in Review.

### E07-3 LLM review pass
As a user who wants the best quality, I want an optional second pass that fixes errors, so that the output reads naturally.

**Acceptance criteria**
- For chunks with findings (or all chunks, if configured), sends the source, the translation and the findings, and asks for corrected translations under the same JSON contract.
- Applies a correction only when it passes validation. Never touches `edited` blocks.
- Records which blocks were revised, and the Review UI shows a diff.

### E07-4 Bilingual EPUB
As a language learner, I want each paragraph followed by its translation, so that I can read both.

**Acceptance criteria**
- The `bilingual-epub` writer inserts a translated clone after each original block element, with class `obt-translation` and `lang`/`xml:lang` attributes.
- Adds a small CSS file referenced from each modified document. It adds the file to the manifest, and the CSS can be configured.
- Headings and the TOC use "Original / Translation", or the translation only (configurable).

### E07-5 UI integration
As a user, I want these features in the interface.

**Acceptance criteria**
- Configure: toggles for analyze and review, a "Run analysis now" button, and a glossary showing analyze-sourced entries.
- Review: QA badges and filters, and a revision diff view.
- Export: the bilingual option.

## Required tests
- [ ] **Analyze:** sampling is deterministic; merging keeps user entries; schema-invalid engine output → `InvalidOutput` handled; style notes reach the rendered translate prompt (snapshot).
- [ ] **QA (one test module per check):** positive and negative cases; length-ratio bounds per pair; language detection on short strings is skipped below a minimum length.
- [ ] **Migration `0002`:** applies to a project created by E02 (fixture database at schema v1).
- [ ] **Review pass (FakeEngine scripted):** only chunks with findings are sent; invalid corrections are discarded; edited blocks are never changed; revisions are recorded.
- [ ] **Bilingual writer:** structure (each original followed by an `obt-translation` clone); CSS added to the manifest; `lang` attributes set; `@pytest.mark.epubcheck` validity.
- [ ] **API:** analyze endpoint; findings listing and filters.
- [ ] **UI:** Vitest for the findings filter and diff view; a Playwright flow covering analyze → translate (`quality` preset, fake engine) → findings visible → bilingual export.

## Deliverables

- the stages, the `qa/` package, the bilingual writer
- migration `0002`
- API and UI additions
- tests
- `lingua-py` as a dependency

## Definition of Done
- [ ] Global [Definition of Done](README.md#definition-of-done)
- [ ] The `quality` preset enables analyze and review, and the docs say so.

## Kick-off prompt
> Implement epic E07 described in `docs/epics/E07-quality-stages.md`. Read `docs/architecture.md` §4–5 first. Implement the deterministic QA checks first (pure functions, heavily tested), then the analyze stage, the review pass, the bilingual writer, and finally the API and UI integration.

## Notes / follow-ups
-
