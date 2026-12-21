# E07: Quality stages (analyze, QA, review, bilingual output)

**Status:** Done · **Depends on:** E04 (UI parts: E06) · **MVP:** no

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
- Findings are stored in a new table `qa_findings(block_id, check, severity, message)`, added by migration `0002` (shipped as `0003`: `0002` was taken by E04's source checksum).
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
- [x] **Analyze:** sampling is deterministic; merging keeps user entries; schema-invalid engine output → `InvalidOutput` handled; style notes reach the rendered translate prompt (snapshot).
- [x] **QA (one test module per check):** positive and negative cases; length-ratio bounds per pair; language detection on short strings is skipped below a minimum length.
- [x] **Migration `0002`** (shipped as `0003_quality.sql`): applies to a project created by E02 (fixture database at schema v1).
- [x] **Review pass (FakeEngine scripted):** only chunks with findings are sent; invalid corrections are discarded; edited blocks are never changed; revisions are recorded.
- [x] **Bilingual writer:** structure (each original followed by an `obt-translation` clone); CSS added to the manifest; `lang` attributes set; `@pytest.mark.epubcheck` validity.
- [x] **API:** analyze endpoint; findings listing and filters.
- [x] **UI:** Vitest for the findings filter and diff view; a Playwright flow covering analyze → translate (`quality` preset, fake engine) → findings visible → bilingual export.

## Deliverables

- the stages, the `qa/` package, the bilingual writer
- migration `0002`
- API and UI additions
- tests
- `lingua-py` as a dependency

## Definition of Done
- [x] Global [Definition of Done](README.md#definition-of-done)
- [x] The `quality` preset enables analyze and review, and the docs say so.

## Kick-off prompt
> Implement epic E07 described in `docs/epics/E07-quality-stages.md`. Read `docs/architecture.md` §4–5 first. Implement the deterministic QA checks first (pure functions, heavily tested), then the analyze stage, the review pass, the bilingual writer, and finally the API and UI integration.

## Notes / follow-ups

**Later changes (0.3.1, 2026-12-09):** the LLM review pass splits a chunk whose answer is invalid (say, truncated by a local model's length limit) into halves instead of discarding it, and gives the blocks whose findings are still unanswered after the first round (kept without a false alarm, or corrected and still flagged by the same check) one follow-up round. `stage.completed` reports `followup` and `unresolved`. Review says **Corrected, still flagged** for a block the review corrected that the checks still flag.

Also in 0.3.1, from a check of a real translation (*Brodeck*, en→pt-BR): the analysis's glossary renderings are reduced to base forms (`bare_rendering`: no added title or classifier, no leading article unless the term has one; the note keeps the proposal), the prompts say renderings are base forms to inflect and give articles or contractions, and the glossary check ignores a leading article of the rendering. The analysis also picks a dialogue style (`stages.analyze.dialogue`: `dashes` or `quotes`, editable in the Glossary and style sheet) that the translate and review prompts require and a new `dialogue` check enforces on paragraph openings. The translate and review prompts keep passages the original writes in another language (the review had translated a German song the `untranslated` check flagged).

**Done in E07:**
- `qa/` package: one pure function per check (`placeholders`, `length_ratio`, `untranslated`, `glossary`, `artifacts`), a `run_checks` runner and a `QAContext` (languages, glossary, ratio bounds, detection threshold). Built-in length bounds for Chinese, Japanese and Korean; per-pair bounds in `stages.review.length_ratio.pairs` (`"en:ja"`).
- `stages/analyze.py` + `prompts/analyze.j2`; `stages/review.py` + `prompts/review.j2`. The analysis runs before a job's first translation (once per project: `project.analyzed_at`), the checks and the LLM pass after a completed translation. New job events: `stage.started`, `stage.completed`, `stage.failed`, `chunk.revised`.
- Migration `0003_quality.sql`: `qa_findings`, `revisions`, `project.analyzed_at`.
- `formats/epub/bilingual.py` (reuses `segmenter.Target` and the writer's `apply_fragment`, `find_target`, `rewrite_xml`, `write_archive`, now public). `bilingual-epub` is valid for EPUB books in `valid_output_formats`, the CLI and rebuild; `output.bilingual` holds the heading mode and an optional CSS override. epubcheck: no errors on every fixture tree in both heading modes.
- API: `POST /analyze`, `POST /qa`, `GET /findings`; `BlockOut.findings` and `BlockOut.revision`; `check`/`revised` filters on the block listing; `ProjectOut.analyzed_at` and `ProjectOut.findings`. A manual edit or a retranslation checks the block again when the review stage is on.
- CLI: `obt analyze SLUG` and `obt qa SLUG` (the latter was not in the plan; it is the headless way to see findings).
- UI: Configure (quality toggles, LLM scope, style notes, bilingual headings, "Run analysis now", analysis entries marked in the glossary), Run (a Quality panel fed by the stage events), Review (quality filter with per-chapter counts, finding badges, word diff of the review's correction), Export (bilingual option).
- The test-only fake script (`OBT_FAKE_ENGINE_SCRIPT`) gained `analysis` and `review_suffix`; the e2e main server uses it for `quality.spec.ts`.

**Decisions**
- **`lingua-language-detector` is an optional extra (`qa`), not a core dependency.** It is Apache-2.0, but the wheel with its language models installs about 290 MB. Without it, the untranslated check still flags text identical to the source; with it (`openbooktranslation[qa]`), it also detects the source language. It is in the dev group, so tests and e2e use it. Detectors are built per language pair, lazily, and cached.
- **Glossary entries keep `kind` and `source`** (`source: user | analyze`). Entries written by hand serialize as before (defaults are left out of `glossary.yaml`).
- **Style notes survive a preset change** in the UI (like the glossary and the languages), because they describe the book.
- **The LLM review only revises `done` blocks** whose text has not changed since the pass started; it never touches `edited` ones. Its chunks are half of `chunk_tokens` (source + translation per block).
- **QA findings are not part of export reports**; they live in Review and `obt qa`.

**Later:**
- The LLM review pass can report `false_alarms` (`{check, reason}`) with each block; they mark the findings as fine with a record (`qa_dismissals.dismissed_by = 'review'`, reason, engine, model, job; migration `0006_review_dismissals.sql`), shown in Review as "marked as fine by the review" with Undo. The findings are sent as `{check, message}`. Motivation: glossary terms from the analysis that are right in one sense and wrong in another ("the house" is a room in one passage and the building in the next).

**Follow-ups**
- Done after E09: the analysis is split into several requests for engines that ask for it (`analysis_batch_tokens`, Ollama: 6000 tokens) or with `stages.analyze.batch_tokens`, because a small local model (gemma4:e4b) proposed far fewer terms than Claude from one 24 000-token request.
- A dismissal the user undid can be marked as fine again by a later review pass (the review does not remember the undo).
- Chapter summaries in the translate context (planned in architecture §4 as "optionally a chapter summary") were not built; the style notes cover the book-wide part.
- QA is not exposed per job (`GET /jobs/{id}` has no findings counts); the Run screen uses the stage events and the project's totals.
- Revisions can only be seen, not reverted with one click (the user can edit the block back; Undo works for edits and retranslations).
- The bilingual writer does not split very long blocks or pair sentences; it works per block element.
