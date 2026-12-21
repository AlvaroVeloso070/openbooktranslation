# ADR 0017: Optional multilingual embeddings, from Ollama or ONNX Runtime, without PyTorch

- **Status:** Accepted (defaults and thresholds from the E17-0 spike, below; the `embed` extra installs from the UI in one click since [ADR 0019](0019-no-shell-commands-in-the-ui.md))
- **Date:** 2026-12-08

## Context

Translation quality depends on three things:

- the positional context: the previous blocks of the same chapter;
- a glossary matched by literal regex;
- deterministic QA: placeholders, length ratio, language, glossary, and stray markup.

**Nothing checks meaning.** An omitted or invented sentence that keeps the length and the placeholders passes QA. The LLM review only catches it if it happens to look at that block. There is no translation memory either, and the analysis only reads chapter openings.

A multilingual embedding model maps a sentence and its translation to nearby vectors. That allows comparing meaning across languages without an LLM call, retrieving similar passages, and choosing varied samples.

The common way to run such models is `sentence-transformers` on PyTorch, at about 1 GB. That weight is the reason the docling PDF reader is an extra ([ADR 0016](0016-built-in-pdf-reader-pypdfium2.md)), and the default install must stay light.

## Decision

- **Embeddings are optional and off by default.** `embeddings.provider` in `pipeline.yaml` (also settable app-wide through `pipeline_defaults`) takes one of these values:
  - `none`;
  - `ollama`: the user's Ollama, `POST /api/embed`. No new Python dependency. Same `OLLAMA_HOST` handling as the Ollama engine, and no proxy;
  - `onnx`: in process, on ONNX Runtime;
  - `fake`: tests and demos.

  Every feature that uses embeddings goes on without them, with a log line, when the provider is `none`, missing or failing.
- **No PyTorch.** The `onnx` provider needs the new `embed` extra:
  - `onnxruntime` (MIT), `tokenizers` (Apache-2.0) and `numpy` (BSD), imported lazily;
  - the model comes from a fixed registry: int8-quantized ONNX graphs from the model authors' own Hugging Face repositories, at a pinned revision, with the size and SHA-256 of each file;
  - the files are downloaded on first use (or ahead of time) into `$OBT_MODELS_DIR`, else the user cache folder, and checked before they are used;
  - the files are fetched with our own HTTP client. `huggingface_hub` comes in as a dependency of `tokenizers`, but nothing imports or calls it, so it sends no telemetry.
- **Vectors are cached** in the project database (`embeddings` table, migration 0007), keyed by the model id and the SHA-256 of the text. A text is embedded once per model, and a changed translation simply has a new hash.
- **Arithmetic is pure Python** (`list[float]`): a book's thousands of blocks of a few hundred dimensions do not justify a numeric library in the core.
- **Uses, in order of value:**
  1. **the `meaning` QA check.**
     - Source and translation are split into sentences and **aligned in order** by dynamic programming:
       - 1-1, 1-2 and 2-1 pairs score `similarity - threshold`; leaving a sentence out scores 0;
       - each translation sentence serves one source sentence only.
     - Sentences left out are omissions, additions or mismatches.
     - The threshold is per model (`MODEL_THRESHOLDS`).
     - Findings go to the LLM review pass like any other;
  2. **similar passages:** `stages.translate.context.similar_blocks` adds already translated blocks from anywhere in the book to the translate context;
  3. **diverse sampling:** `stages.analyze.sampling: diverse` for the analysis.
- **Models.** What matters for (1) is cross-lingual alignment (bitext mining), not general retrieval rankings.

  | Provider | Default | Alternatives |
  |---|---|---|
  | onnx | `paraphrase-multilingual-minilm-l12-v2` (Apache-2.0, 118M parameters, ~118 MB int8 + 9 MB tokenizer, 50+ languages) | `multilingual-e5-small` (MIT, ~118 MB int8 + 17 MB tokenizer, ~100 languages) |
  | ollama | `bge-m3` (MIT, 568M, ~1.2 GB, 100+ languages) | `qwen3-embedding:0.6b` (Apache-2.0), `snowflake-arctic-embed2` (Apache-2.0), `granite-embedding:278m` (Apache-2.0): not measured yet |

  The following are excluded:
  - non-commercial licences (jina v3/v5);
  - `embeddinggemma`, whose Gemma terms are not an open licence, as a default;
  - static embeddings (model2vec): they are light, but weak across languages.

  LaBSE has the best record for sentence alignment, but its ONNX exports drop the dense projection layer, so it is left for the spike to assess through other runtimes.

## Spike (E17-0), 2026-12-08

`scripts/embedding_spike.py` scores six literary paragraphs (18 sentences) translated into Portuguese and Spanish, in three versions each:

- faithful;
- one sentence omitted;
- one sentence from another paragraph inserted.

The scoring logic is the `meaning` check's. The run covered 216 sentence scores, 24 of them on edited sentences. Throughput was measured on CPU after the model was loaded; Ollama was local.

| Model | AUC | Faithful p5 / median | Edited median / p95 | Gap (faithful p5 - edited p95) | Texts/s |
|---|---|---|---|---|---|
| `paraphrase-multilingual-minilm-l12-v2` (onnx) | 1.000 | 0.767 / 0.892 | 0.292 / 0.456 | **0.311** | 312 |
| `bge-m3` (ollama) | 1.000 | 0.802 / 0.898 | 0.497 / 0.575 | 0.227 | 147 |
| `multilingual-e5-small` (onnx) | 0.999 | 0.859 / 0.907 | 0.811 / 0.839 | 0.020 | 287 |

- All three separate edited from faithful sentences almost perfectly on this corpus. Where they differ is the **margin**. E5 squeezes every similarity into a narrow, high band, so its threshold has 0.02 of room, while MiniLM and bge-m3 have 0.2–0.3. A wide margin is what survives real translations, which paraphrase more than this corpus does, so **MiniLM is the in-process default**. E5 remains available for languages MiniLM does not cover.
- `MODEL_THRESHOLDS` (`qa/meaning.py`) puts each model's threshold midway between the edited sentences' median and the faithful sentences' 5th percentile. The models the spike did not run have estimates.
- Cost: a 5,000-block book is roughly 50,000 texts (sentences, adjacent pairs, both sides). That is about 3 minutes in process and about 6 minutes with bge-m3 on this machine, paid once, since vectors are cached.
- Limits: the corpus is small, and the insertions come from unrelated paragraphs, which is the easy case. A partial omission (half a sentence) scores closer to faithful. Re-run the spike when adding a model or a language family.

## End-to-end check on a real book, 2026-12-08

The book was *Смерть Ивана Ильича* (Tolstoy), chapters VI and X: 21 blocks, translated from Russian into pt-BR by Ollama `gemma4:e4b` in 72 s. A sentence was then removed from one translated paragraph.

- **The first version of the check failed.** It scored each sentence by its best match on the other side, against a batch-relative threshold (median - z·MAD, clamped). Two things went wrong:
  - It flagged 8 sentences in genuine translations, all of them false. The cause was uneven sentence splitting: «Неужели?» and «К чему всё?» are short enough to be merged into the previous sentence, while «Não pode ser?» and «Para que serve tudo isso?» are not, so they had no counterpart.
  - It missed the removed sentence, which scored 0.701 against a threshold of 0.702. The other sentences of the paragraph are about the same thing (the court, the colleagues), so the dropped one still found a near-match.
- **In-order alignment fixed both.** A merge is only taken when it raises the similarity, and a translation sentence can serve only one source sentence. With the alignment:

  | Model | Findings | True | False |
  |---|---|---|---|
  | `paraphrase-multilingual-minilm-l12-v2` | 2 | 2 | 0 |
  | `bge-m3` | 4 | 2 | 2 |
  | `multilingual-e5-small` | 6 | 2 | 4 |

  The two true findings for MiniLM were the removed sentence and a real mistranslation: «морщины сафьяна», the creases of the morocco leather, became «os vincos do sapato de camurça», the creases of the suede shoe. This confirms the margin ranking of the spike and MiniLM as the default.
- **The full loop works.** The LLM review pass received the omission finding, restored the sentence in 15 s, and the QA that followed was clean. The same reviewer judged the leather finding a false alarm (wrongly), and the dismissal records its reason, as designed.

## Older spellings, 2026-12-08

The full volume of *Смерть Ивана Ильича* (Russian into pt-BR, Claude Haiku) includes drafts printed in the spelling used before 1918 (узналъ, судѣ, Ѳедоровны). Before the drafts were normalized, 677 translated blocks drew 132 meaning findings, 99 of them in about 130 draft blocks, and those were almost all false. MiniLM reads the old spelling as a different language.

`embeddings/normalize.py` now modernizes that spelling before embedding: ѣ→е, і→и, ѳ→ф, ѵ→и, and a word-final ъ after a consonant is dropped. It applies only to a text that shows those marks, so Ukrainian і and Bulgarian ъ are left alone. The findings still quote the book's own text. With it, the same blocks drew 44 findings (13 in the drafts), and the novel's 17 are unchanged. Every feature gets it through `project_embedder` (normalization, then the cache).

## Consequences

- The default install is unchanged.
  - The `embed` extra costs about 155 MB installed: ONNX Runtime 73 MB, numpy 55 MB, tokenizers 12 MB, and huggingface_hub/hf_xet 15 MB pulled in by tokenizers. That is still several times lighter than the PyTorch route.
  - The default model costs about 127 MB of download.
  - Ollama users need only `ollama pull bge-m3`.
- QA can now find omissions and additions. The LLM review pass then looks at exactly those blocks.
- Thresholds are heuristics. Findings are warnings, can be dismissed, and the LLM reviewer can mark them as false alarms.
- A model download happens inside a job (where the user opted in), never inside a quick API request: there, a missing model only skips the check.

## Alternatives considered

- **`sentence-transformers` / PyTorch.** Rejected: about 1 GB, the very weight this ADR avoids.
- **`fastembed`.** It also uses ONNX Runtime, but adds `loguru`, `mmh3`, `pillow` pins and its own model cache (downloaded through `huggingface_hub`). We need one pooling function and a pinned, checked download.
- **An LLM-only check** (ask the engine whether anything is missing). It costs a request per block and is what the review pass already does for flagged blocks. Embeddings make that pass target the right blocks.
- **A vector database.** Not needed at book scale; a brute-force scan over thousands of vectors is fast enough.
