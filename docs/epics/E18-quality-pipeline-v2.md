# E18 — Quality pipeline v2: measure, stop introducing errors, a review that finds real ones

**Status:** In progress · **Depends on:** E07, E09, E13, E17 · **MVP:** no

## Goal

Translations come out with fewer errors, and each change to the pipeline can be measured.

- A harness scores a run with deterministic probes and an LLM judge, over several runs of the same samples.
- The pipeline no longer adds errors of its own: the dialogue rule keeps quotations, letters and thoughts between quotation marks, and the analysis glossary is vetted against the book before it is used.
- The analysis reads the whole book, in batches.
- The LLM review reads every paragraph and answers with small, checked edits instead of rewritten paragraphs.
- The analysis and the review can each use their own engine and model, chosen in a settings section of its own.

## Context

- [architecture.md](../architecture.md) §4 (pipeline: analyze, translate, review) and §5 (engines).
- E07 owns the analyze and review stages and the QA checks; E17 owns the `meaning` check and the embeddings.
- Two evaluations on the same six samples (Ollama `gemma4:e4b`, then Claude Haiku through the API, before and after the 0.3.1 quality work) found the same causes:
  - the rule "never put dialogue between quotation marks" removed the quotation marks of quotations inside a speech, quoted letters and thoughts, and the `dialogue` check plus the review turned thoughts into speech;
  - the analysis glossary imposed translated foreign phrases, transliterated realia, capitalized common nouns and entries that never occur in the text;
  - style notes that named words of the original were read as an order to keep them;
  - only 2 of 42 QA findings were real errors, so a review that only reads flagged paragraphs corrects almost nothing;
  - in five of six books the difference between two versions of the code was within the variation of two runs.
- The samples are short (about 25,000 characters) and fit the analysis whole. A real book does not: the analysis then reads only chapter openings.
- [ADR 0020](../adr/0020-review-as-checked-edits-and-an-engine-per-stage.md): the review answers with checked span edits, and the analysis and the review can each use their own engine.

## Scope

**In:**

- the evaluation harness (probes, LLM judge, report);
- the dialogue rule, the `dialogue` check, a deterministic normalizer of translations;
- vetting of analysis glossary entries, and a glossary check that only enforces names, places and the user's entries;
- whole-book analysis in batches;
- the review as span edits with guards, and a repair by retranslation;
- an engine per stage (analysis, review), in the config, the CLI and the web UI;
- the ADR and docs.

**Out:**

- a lexical check for words left in the original between languages of the same script (needs dictionaries and an ADR for their licences). The review now reads every paragraph; the harness measures how many of these it catches.
- the sentence splitter of the `meaning` check, inflection-aware glossary matching, the `<head><title>` of EPUB chapter files, usage records of the analysis and review calls.

## Stories

### E18-0 Evaluation harness

As a maintainer, I want one command that scores a version of the pipeline, so that I can tell a real improvement from the variation between runs.

**Acceptance criteria**

- `scripts/quality_eval.py run` translates every sample of a folder N times into isolated data folders.
- `probes` checks regular expressions per block (`must_match`, `must_not_match`) kept in `scripts/quality_samples/probes/`.
- `judge` asks an engine for MQM errors per block (the categories and weights of the manual evaluations: minor 1, major 5, critical 10).
- `report` gives the mean and range of weighted points per 1000 source words, per book and in total, with the probe results.
- The seed probes fail on the runs where the manual evaluations found the error and pass where they did not.
- The harness is opt-in: nothing in the default test run calls an engine.

### E18-1 Stop introducing errors

As a reader, I want quotations, letters and thoughts to stay between quotation marks and the glossary to hold only what the book supports.

**Acceptance criteria**

- With `dialogue: dashes`, the translate and review prompts apply the dash to paragraphs that open with a spoken line, and say what keeps quotation marks.
- `stages.analyze.source_dialogue` records how the original marks speech; when it uses dashes, a paragraph the original opens with a quotation mark is not flagged by the `dialogue` check, and the prompts say it is a thought or a quotation.
- A translation that opens with a dash followed by a quotation mark is normalized when the case is unambiguous, and flagged otherwise.
- An opening hyphen becomes a dash, and Markdown emphasis the original does not have is removed.
- Analysis entries are vetted: a term that does not occur in the book is dropped (a `term` needs two occurrences); a phrase in another script or language keeps its original form; a `term` is lowercased unless the book capitalizes it; a "name" that mostly follows an article becomes a `term`.
- The `glossary` check enforces names, places and the user's entries only.
- The analysis prompt leaves out foreign phrases, uses established words for realia, and never writes "keep the word X" in the style notes.

### E18-2 Whole-book analysis in batches

As a user translating a long book, I want the glossary to cover the whole book, not only chapter openings.

**Acceptance criteria**

- `stages.analyze.coverage: full` (the `quality` preset) reads every section, in batches of `batch_tokens`.
- Batches run up to `engine.concurrency` at a time; the result is the same whatever order they finish in (first occurrence in reading order wins).
- The vetting of E18-1 runs over the merged proposals and the whole book.

### E18-3 Review as checked span edits

As a user, I want the review to correct real errors without rewriting what was right.

**Acceptance criteria**

- The reviewer answers, per block, with edits `{quote, fix, category, severity, reason}` and false alarms. An edit applies only when `quote` occurs exactly once in the current translation.
- An edit is refused when it breaks placeholders, brings back a word of the source block that the translation did not have (glossary renderings excepted), or adds a deterministic QA finding.
- A block reported with an omission or left untranslated, or whose edits could not be applied, is translated again on its own with the reviewer's reason as a note.
- Each revision records its category, severity and reason.
- QA findings are sent as hints; each one still ends up fixed or dismissed, and the follow-up round still works.
- The `quality` preset reviews every block (`llm_scope: all`).

### E18-4 An engine per stage

As a user, I want to translate with one model and analyze or review with another.

**Acceptance criteria**

- `stages.analyze.engine` and `stages.review.engine` (`{id, model, effort}`, optional) choose the engine of each stage; unset, the translation engine is used.
- A rate limit or a sign-in problem of a stage engine pauses the job like the translation engine's.
- `obt translate` takes `--analyze-engine`, `--analyze-model`, `--review-engine`, `--review-model`.
- The settings window has a "Models" section: translation (the default engine and model), analysis and review, the last two with "Same as translation". A book's settings have the same three choices.
- The UI text exists in English, Portuguese (Brazil) and Spanish.

### E18-5 Measure and decide the defaults

**Acceptance criteria**

- Each story is measured on both engines (Claude Haiku through the API, `gemma4:e4b`) with three runs.
- A change stays on by default when no probe fails, the total drops by at least 10% on one engine and does not rise by more than 5% on the other; otherwise it is off by default and the result is written here.
- Docs updated: architecture §4, testing, user guide, ADR.

## Required tests

- [x] probes: match, no match, `*` blocks, invalid regular expression; the checked-in probe files load.
- [x] MQM: weights, points per 1000 words, mean and range over runs.
- [x] judge: chunking, invalid output retried then reported, bounded concurrency (fake engine).
- [x] normalizer: each rule, idempotence, placeholders kept, the cases that must not change.
- [x] `dialogue` check: a thought between quotation marks in a book that speaks with dashes is not flagged; dash plus quotation mark is.
- [x] vetting: a foreign phrase in a Cyrillic book, kinship words as names in German, capitalized terms, an entry that never occurs, a term with one occurrence, a name left alone.
- [x] `glossary` check: an analysis `term` is not enforced; a user entry is.
- [x] prompts: the new dialogue rule, `source_dialogue`, the analysis rules (snapshots updated).
- [x] analyze: `source_dialogue` computed and saved; `coverage: full`; parallel batches merged in reading order.
- [x] review: `apply_edits` with zero, one and two occurrences of `quote`; each guard; repair by retranslation; dismissals, follow-up and resume after a pause.
- [x] storage: the `revisions` migration.
- [x] jobs: a job whose review engine differs from the translation engine; a paused stage engine.
- [x] settings and API: `pipeline_defaults.stages.{analyze,review}.engine` validated and applied to new projects.
- [x] web: the Models panel (three rows, "Same as translation", disabled row, reset), the book settings, one Playwright spec.

## Deliverables

- `src/openbooktranslation/evaluation/`, `scripts/quality_eval.py`, `scripts/quality_samples/`.
- `pipeline/postprocess.py`, glossary vetting, changes in `pipeline/stages/{analyze,translate,review}.py`, `pipeline/prompts/`, `qa/`.
- A storage migration for `revisions`.
- `web/src/features/settings/panels/ModelsPanel.tsx` and the book settings.
- ADR 0020; architecture, testing and user-guide updates.

## Definition of Done

- [ ] Global DoD ([README](README.md#definition-of-done))
- [ ] Every probe passes on both engines.
- [x] Weighted points per 1000 words below the baseline on both engines (three runs each), with the numbers recorded below.
- [x] The `quality` preset costs at most twice the baseline in time.

## Kick-off prompt

> Implement epic E18 following docs/epics/E18-quality-pipeline-v2.md, one story at a time, in order. Start with E18-0 and record a baseline before changing the pipeline.

## Measurements

Six samples (about 25,000 characters each), three runs per configuration, preset `quality`, `engine.concurrency: 4`, embeddings `bge-m3`. Judge: `claude-opus-5-5`. Points are weighted MQM points per 1000 source words (minor 1, major 5, critical 10): mean, then (min–max) over the three runs. The baseline is commit `e1f8dac`.

Calibration: on the two runs of the manual Haiku evaluation of 2026-12-10, the judge agreed with the human direction in five books of six and tied the sixth. It weighs systematic errors less (48 French honorifics counted far less), so its totals are not comparable with the manual reports, only with each other.

| Configuration | Points/1000 | Majors per round | Failed probes (18 runs) | Stage time | Translate output tokens |
|---|---|---|---|---|---|
| Haiku, baseline | 6.0 (5.1–6.8) | 14.3 | 36 | 1068 s | 234k |
| Haiku, E18-0..3 | 5.1 (5.0–5.3) | 10.0 | 22 | 1233 s | 249k |
| Haiku translates, Opus analyzes and reviews (E18-4) | 4.7 (4.4–4.8) | 8.7 | 18 | 1708 s | 257k |

Per book (Haiku): Ivan Ilyich 13.7 → 7.4 → 6.3 (thoughts no longer turned into speech, the French phrase kept); Le Horla 3.9 → 3.0 → 2.8; Les Misérables 7.8 → 7.3 → 6.0; Pinocchio 2.9 → 3.5 → 2.8; Don Quijote 5.0 → 4.7 → 4.8; Die Verwandlung 4.9 → 5.7 → 5.7. The run-to-run range of the baseline total is about ±15%, so single books within ±1.5 points are noise.

Still failing on Haiku after E18-0..3: Russian « » kept instead of “ ” (3/3), the quoted senator letter and French honorifics in Les Misérables (2/3), "pannikhída" (2/3), German » « in the English Kafka (2/3).

The review applies about 16 edits per round of six books (Haiku reviewing itself) and 20 with Opus reviewing, against about 20 errors per book the judge finds: it is safe, but its recall stays low.

| Configuration | Points/1000 | Majors per round | Failed probes (18 runs) | Stage time | Translate output tokens |
|---|---|---|---|---|---|
| gemma4:e4b, baseline | 36.1 (34.2–38.7) | 114.7 | 41 | 1640 s | 140k |
| gemma4:e4b, E18-0..4 | 34.4 (33.6–35.0) | 113.7 | 18 | 1677 s | 155k |

Per book (gemma): Le Horla 21.5 → 21.5; Ivan Ilyich 50.1 → 49.7; Les Misérables 42.7 → 40.7; Pinocchio 23.5 → 17.4; Don Quijote 45.9 → 45.2; Die Verwandlung 29.8 → 28.6. The baseline already reviewed every paragraph with a local model (`e1f8dac`), so the time hardly changes. The errors the pipeline introduced are gone (thoughts turned into speech, quoted speeches and letters, the French phrase in Ivan Ilyich), and the run-to-run range narrowed, but the model's own mistranslations dominate the total: about 115 majors per round with or without E18.

Still failing on gemma: Russian « » (3/3), "Шебек" written "Shebek" (3/3), French honorifics in Les Misérables (3/3), "quijada" left in Portuguese (3/3), straight quotation marks in the Kafka translation (3/3).

**Decision (E18-5).** The total drops 15% (E18-0..3) and 22% (with Opus analyzing and reviewing) on Haiku and 5% on gemma, so the changes stay on by default and the `quality` preset keeps `coverage: full` and `llm_scope: all`. The probe criterion is not met yet: what still fails is mostly quotation marks of the target language (see follow-ups) and the model's own lexical choices. The stage engines default to the translation engine; choosing a stronger reviewer is left to the user.

## Notes / follow-ups

- Quotation marks of the target language: done after the measurements. The normalizer turns `« »`, `» «`, `„ “` and ASCII `"` into `“ ”` (`‘ ’` inside a quotation) for English (not en-GB) and Brazilian Portuguese. Replayed on the measured translations, it clears every quotation-mark probe failure without unbalancing a paragraph: gemma 18 → 11 failed probes, Haiku with Opus stages 18 → 14, Haiku 22 → 17. Not yet measured with the judge.
- Not measured yet: gemma translating with Claude analyzing and reviewing, the setup where a stronger stage engine should matter most.
- Review recall: measure the share of judged errors that the review corrected, per category, once the judgements and the revisions are joined by block.
- Lexical leftover check for same-script pairs: open the ADR if the judge shows the review catches fewer than half of the `accuracy_untranslated` errors.
- Usage records for analysis and review calls (`complete_json` does not report usage).
