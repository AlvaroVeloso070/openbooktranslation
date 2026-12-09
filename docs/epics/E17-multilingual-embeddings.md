# E17 — Multilingual embeddings: meaning checks and translation memory

**Status:** In progress · **Depends on:** E04, E07, E09 · **MVP:** no

## Goal

A project can use a multilingual embedding model, placing source passages and their translations in one vector space, to:

- catch omitted and added sentences that the deterministic QA cannot see;
- show the engine similar, already translated passages from anywhere in the book;
- sample the book for the analysis by diversity instead of by chapter openings.

None of this needs PyTorch. The model runs either in the user's own Ollama (no new Python dependency) or in process on ONNX Runtime (the optional `embed` extra, about 155 MB installed, plus a model of about 127 MB downloaded on first use). Without a provider, everything works as before.

## Context

- [architecture.md](../architecture.md) §4 (pipeline, review stage) and §5 (engines).
- [ADR 0002](../adr/0002-llm-engines-via-user-owned-cli-no-credentials.md): there are no credentials here. Ollama is local, and the ONNX model is downloaded from a public URL.
- [ADR 0017](../adr/0017-optional-embeddings-without-pytorch.md): optional embeddings without PyTorch.
- E07 (quality stages) owns QA and the LLM review pass, and E09 owns the Ollama engine. This epic plugs into both.

## Scope

**In:**

- the `embeddings` package (protocol, fake, Ollama and ONNX providers, vector cache);
- the `meaning` QA check;
- similar-passage context for translate;
- diversity sampling for analyze;
- configuration;
- the ADR and docs.

**Out:**

- inflection-aware glossary matching. Embeddings are the wrong tool for single words; it is a separate follow-up.
- the settings UI for the provider (E17-7).
- installing optional extras from the UI (an E14 follow-up).

## Stories

### E17-0 Model spike

As a maintainer, I want to measure how well candidate models detect omissions and additions, so that the defaults and thresholds are chosen on evidence.

**Acceptance criteria**

- `scripts/embedding_spike.py` builds synthetic omissions and additions from a small parallel corpus (en↔pt, en↔es). It reports, per model, the ROC AUC of sentence-level detection and the CPU throughput.
- Candidates:
  - ONNX: `multilingual-e5-small`, `paraphrase-multilingual-MiniLM-L12-v2`, LaBSE;
  - Ollama: `bge-m3`, `qwen3-embedding:0.6b`.
- The results and the chosen defaults are recorded in ADR 0017.

### E17-1 Embedding providers and cache

As a user, I want to choose where embeddings come from (none, my Ollama, or the in-process ONNX model), so that the quality features work without PyTorch.

**Acceptance criteria**

- `Embedder` protocol: `model_id` and `async embed(texts, kind)`, returning unit-normalized `float` vectors. Errors come from `embeddings.errors`.
- `FakeEmbedder` is deterministic and offline.
- `OllamaEmbedder` uses `POST /api/embed`, with the same `OLLAMA_HOST` handling and no proxy (`trust_env=False`) as the Ollama engine. If the model is missing, the message says how to pull it.
- `OnnxEmbedder` runs a model from a fixed registry: download URL, SHA-256, pooling, and query/passage prefixes. The model is downloaded once to the user cache and checked against its SHA-256. Without the `embed` extra it raises `MissingExtraError("embed")`.
- Vectors are cached in the project database by `(model, text hash)`, so a text is embedded once per model.
- Configuration in `pipeline.yaml`: `embeddings.provider` (`none` | `ollama` | `onnx`) and `embeddings.model`. Both can be set app-wide through `pipeline_defaults`.

### E17-2 `meaning` QA check

As a user, I want the QA to flag sentences that were dropped or invented, so that the LLM review fixes them.

**Acceptance criteria**

- The source and the translation of each block are split into sentences and aligned in order by dynamic programming:
  - the steps are 1-1, 1-2 and 2-1 pairs, each scoring `similarity - threshold`, or leaving a sentence out, which scores 0;
  - the threshold is per model, or `stages.review.meaning.min_similarity`.
- Sentences left out become findings: an omission (a source sentence), an addition (a translation sentence), or a mismatch (both, left out at the same place).
- Findings have `check: meaning`, severity `warning`, and `data` `{kind: omission|addition|mismatch, sentence, similarity, threshold}`. The review pass receives them like any other finding.
- Without a provider, or when the provider fails, the check is skipped and the reason is logged; QA never fails because of it.

### E17-3 Similar passages in the translate context

As a user, I want each chunk to come with the most similar passages already translated anywhere in the book, so that recurring phrases and voices stay consistent.

**Acceptance criteria**

- `stages.translate.context.similar_blocks` (default 2, at most 10; used only when embeddings are on) adds the top-k translated blocks by source similarity. These exclude the chunk's own blocks and the positional context.
- They go in the request's `context` before the previous blocks. The prompt explains both kinds of context.

### E17-4 Diversity sampling for the analysis

As a user, I want the analysis to look at varied passages, not only chapter openings, so that it finds more names and terms with the same budget.

**Acceptance criteria**

- With a provider configured, `stages.analyze.sampling: diverse` keeps the headings and the opening of each chapter, then fills the rest of the budget by maximal marginal relevance over the source embeddings. `openings` (the default) is the current behaviour.

### E17-5 Docs

- ADR 0017, architecture §4, the user guide, and the README's optional features.

## Required tests

- [x] `FakeEmbedder`: deterministic, unit-normalized, and similar texts score higher than unrelated ones.
- [x] Vector encoding round-trips; cosine is computed on normalized vectors.
- [x] The cache embeds each distinct text once per model and keeps models apart.
- [x] `OllamaEmbedder` (mocked transport): request body and batching, response parsing, a 404 model-missing hint, unreachable Ollama, bad shape.
- [x] `OnnxEmbedder` (fake runtime and tokenizer): mean and CLS pooling, prefixes, download with SHA-256 check (a mismatch is refused), missing extra.
- [x] Config: defaults, unknown provider, `similar_blocks` bounds, `sampling`.
- [x] Sentence splitter: Latin and CJK punctuation, abbreviations not split, short fragments merged.
- [x] `meaning`:
  - an omitted sentence is flagged and an added sentence is flagged;
  - a faithful translation is not flagged;
  - the relative threshold is clamped;
  - small runs use the floor;
  - a provider error skips the check.
- [x] `run_qa` with an embedder stores `meaning` findings; without one it behaves as before.
- [x] Translate: similar blocks are retrieved, de-duplicated against the chunk and the previous blocks, and sent in context; with `similar_blocks: 0` nothing changes.
- [x] Analyze: diversity sampling keeps headings and openings, respects the budget, and is deterministic.
- [x] Migration 0007 applies on a fresh database and on one that already has data.

## Deliverables

- `src/openbooktranslation/embeddings/` (`__init__`, `base`, `errors`, `fake`, `ollama`, `onnx`, `cache`, `factory`)
- `src/openbooktranslation/qa/meaning.py`, `src/openbooktranslation/qa/sentences.py`
- `src/openbooktranslation/storage/migrations/0007_embeddings.sql`
- `scripts/embedding_spike.py`
- `docs/adr/0017-optional-embeddings-without-pytorch.md`

## Definition of Done

- [ ] Global DoD (docs/epics/README.md#definition-of-done)
- [x] The spike has run and its numbers are in ADR 0017
- [ ] A book translated with the fake engine and `FakeEmbedder` shows `meaning` findings end to end

## Kick-off prompt

> Implement epic E17 following docs/epics/E17-multilingual-embeddings.md. Read ADR 0017, architecture §4 and the E07 epic first.

## Notes / follow-ups

- **End-to-end check, 2026-12-08** (*Смерть Ивана Ильича*, chapters VI and X, ru → pt-BR with Ollama `gemma4:e4b`; details in ADR 0017):
  - The first version of the check (best match per sentence, with a batch-relative threshold) flagged 8 sentences in real translations, all of them false. It also missed a sentence removed by hand.
  - The in-order alignment flags only the removed sentence and one real mistranslation. The LLM review restored the removed sentence.
- Done: the `embed` extra is declared (and in the dev group). The spike ran on 2026-12-08 (results in ADR 0017). MiniLM became the in-process default, and `MODEL_BOUNDS` holds the measured values.
- Spike follow-ups: measure `qwen3-embedding`, `granite-embedding` and `snowflake-arctic-embed2`, a CJK pair, and partial omissions.
- `obt embeddings list|pull` manage the in-process models (`OBT_MODELS_DIR` overrides the folder).
- Migration 0007 is covered by the storage tests on a fresh project. Existing projects get the table on their next open, the same way as every earlier migration.

- E17-6, consistency finding: near-identical source blocks with very different translations.
- Old spellings (2026-12-08): drafts in pre-1918 Russian spelling drew false meaning findings (99 in about 130 blocks). `embeddings/normalize.py` modernizes that spelling before embedding (13 left). Covered by `test_normalize.py` and `test_meaning_qa.py`; details in ADR 0017.
- Shifted blocks (2026-12-09, 0.3.1): in *Смерть Ивана Ильича* (ru → en-US, `gemma4:e4b`), chapter VII came back with every id answered but drifted by one paragraph (`0012-00001..00028`). The meaning check now compares each block as a whole with its neighbours' sources and reports a run of blocks that lean the same way as an `alignment` finding (an error that says to retranslate; a check of its own, so an earlier `meaning` dismissal does not hide it). On that book it flags exactly the 29 shifted blocks (the heading and a one-line reply included), and nothing else. **Follow-up:** a translate-stage guard that rejects (and retries) a chunk whose answers are shifted, before they are saved.
- Cross-model check (2026-12-09): the same chapter and a whole unshifted novel (*Brodeck*, en → pt-BR, Claude Haiku 5.5, 1358 blocks) with the three models. `alignment`: MiniLM and `bge-m3` find 29/29 shifted blocks, E5 28/29 once its margin is 0.03 (`MODEL_SHIFT_MARGINS`; 4/29 at 0.10); no false alarm with any model. `meaning` on *Brodeck* after the review: MiniLM flags 48 blocks, `bge-m3` 29, E5 341 (its 0.02 margin, ADR 0017); the 8 blocks all three flag are all false alarms on short sentences ("I'd swear to it!" → "Juraria!"). `bge-m3` is the quietest; E5 is not usable for the meaning check on literary prose at its threshold.
- E17-8, first-run assistant (done 2026-12-08): the step **Also check the meaning?** sits between Sign in and Updates, and shows only when an engine was picked (`steps.ts`, `MeaningStep`).
  - Three cards: In the app (recommended), In Ollama, Not now.
  - The preselected card is what new books already use; otherwise the in-app model when its add-on is installed; otherwise Ollama when it already has `bge-m3`.
  - The chosen model's state and Download come from the settings group (`EmbeddingModelState`).
  - **Continue** saves `pipeline_defaults.embeddings` and turns on `stages.review.enabled`, which runs the checks.
  - Covered by `steps.test.ts`, `Onboarding.test.tsx` and `e2e/onboarding.spec.ts`, which also runs the axe scan.
- E17-7, settings UI (done 2026-12-08): **Settings → Quality → Meaning checks** (`EmbeddingsGroup`).
  - What it sets: the provider and model of new books (`pipeline_defaults.embeddings`), the similar passages per request and the varied sampling.
  - Model state: downloaded or in Ollama; if not, a **Download** with progress. In-app models download through `/api/embeddings/models/download`, Ollama models through the Ollama download routes.
  - It offers **Install add-on** when ONNX Runtime is missing (0.3.1, [ADR 0019](../adr/0019-no-shell-commands-in-the-ui.md); 0.3.0 showed a command), and says when Ollama is not running.
  - Covered by `tests/api/test_embeddings.py` and `EmbeddingsGroup.test.tsx`.
- Follow-up: per-book embedding settings in the book's own settings (the app-wide defaults cover new books today).
- Glossary matching that tolerates inflections (fuzzy or prefix matching, no model needed).
- Done in 0.3.1 ([ADR 0019](../adr/0019-no-shell-commands-in-the-ui.md)): install the optional extras (`embed`, `pdf`) from the UI in one click, through the update helper. The setup assistant queues the `embed` install until it finishes.
