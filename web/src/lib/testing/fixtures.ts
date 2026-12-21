// Sample API objects for component tests.
import type { AnalysisRunOut, AnalyzeOut, JobOut, LibraryBook, PipelineConfig, ProjectOut, StatusCounts } from '@/lib/api/types'

export function counts(overrides: Partial<StatusCounts> = {}): StatusCounts {
  return { pending: 10, in_progress: 0, done: 0, failed: 0, edited: 0, total: 10, ...overrides }
}

/** A library entry (`GET /api/projects`). */
export function summary(overrides: Partial<LibraryBook> = {}): LibraryBook {
  return {
    slug: 'three-fables',
    title: 'Three Fables',
    authors: ['Aesop'],
    source_format: 'epub',
    original_filename: 'fables.epub',
    source_language: 'en',
    target_language: 'pt-BR',
    created_at: '2026-12-04T09:00:00Z',
    updated_at: '2026-12-04T09:00:00Z',
    progress: counts(),
    latest_job: null,
    cover_url: null,
    cover: null,
    chapters: 2,
    translated_title: null,
    translated_authors: null,
    ...overrides,
  }
}

export function job(overrides: Partial<JobOut> = {}): JobOut {
  return {
    id: 1,
    status: 'running',
    reason: null,
    resume_after: null,
    started_at: '2026-12-04T10:00:00Z',
    finished_at: null,
    scope: null,
    blocks: null,
    engine: 'fake',
    model: 'm',
    ...overrides,
  }
}

export function project(overrides: Partial<ProjectOut> = {}): ProjectOut {
  const counts = { pending: 6, in_progress: 0, done: 4, failed: 0, edited: 0, total: 10 }
  return {
    slug: 'three-fables',
    title: 'Three Fables',
    authors: ['Aesop'],
    source_format: 'epub',
    original_filename: 'fables.epub',
    source_language: 'en',
    target_language: 'pt-BR',
    created_at: '2026-12-04T09:00:00Z',
    updated_at: '2026-12-04T09:00:00Z',
    progress: counts,
    latest_job: null,
    cover_url: null,
    cover: null,
    chapters: 2,
    translated_title: null,
    translated_authors: null,
    tokens: 1000,
    tokens_done: 400,
    book_language: 'en',
    engine: { id: 'fake', model: 'm' },
    output_formats: ['epub'],
    documents: [
      {
        idx: 0,
        href: 'a.xhtml',
        title: 'One',
        blocks: 5,
        progress: { ...counts, pending: 3, done: 2, total: 5 },
        tokens: 500,
        tokens_done: 200,
      },
      {
        idx: 1,
        href: 'b.xhtml',
        title: 'Two',
        blocks: 5,
        progress: { ...counts, pending: 3, done: 2, total: 5 },
        tokens: 500,
        tokens_done: 200,
      },
    ],
    usage: {
      calls: 2,
      input_tokens: 100,
      output_tokens: 50,
      cache_read_tokens: 0,
      cache_write_tokens: 0,
      cost_usd: null,
    },
    analyzed_at: null,
    analysis: null,
    findings: { total: 0, blocks: 0, by_check: {}, by_severity: {} },
    durations: { analyze_ms: 0, translate_ms: 0, review_ms: 0, current_stage: null, current_started_at: null },
    metadata: {
      language: 'pt-BR',
      title: 'Three Fables',
      authors: ['Aesop'],
      origin: null,
      updated_at: null,
      file_stem: 'Three Fables - Aesop',
    },
    ...overrides,
  }
}

/** An analysis started with `POST .../analyze`: running by default. */
export function analysisRun(overrides: Partial<AnalysisRunOut> = {}): AnalysisRunOut {
  return { status: 'running', started_at: '2026-12-05T14:30:00Z', finished_at: null, result: null, error: null, kind: null, hint: null, ...overrides }
}

/** The same analysis, completed with `result`. */
export function analysisDone(result: Partial<AnalyzeOut> = {}, overrides: Partial<AnalysisRunOut> = {}): AnalysisRunOut {
  return analysisRun({
    status: 'completed',
    finished_at: '2026-12-05T14:32:00Z',
    result: { added: [], proposed: 0, style_notes: '', sampled_blocks: 4, sampled_tokens: 300, batches: 1, ...result },
    ...overrides,
  })
}

export function jsonResponse(status: number, body: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })
}

export function config(overrides: Partial<PipelineConfig> = {}): PipelineConfig {
  return {
    version: 1,
    source_language: 'auto',
    target_language: 'pt-BR',
    engine: { id: 'claude-subscription', model: 'claude-opus-5-5', effort: 'medium', concurrency: 1 },
    stages: {
      analyze: {
        enabled: false,
        sample_tokens: 600,
        max_total_tokens: 24000,
        batch_tokens: null,
        style_notes: '',
        dialogue: null,
        coverage: 'sample',
        sampling: 'openings',
      },
      translate: {
        chunk_tokens: 1500,
        max_retries: 2,
        context: { previous_blocks: 3, similar_blocks: 2 },
        style_prompt: 'archaic',
      },
      review: {
        enabled: false,
        llm_pass: false,
        llm_scope: 'auto',
        length_ratio: { min: 0.5, max: 2, pairs: {} },
        min_detect_chars: 40,
        meaning: { enabled: true, min_similarity: null },
      },
    },
    output: {
      format: 'epub',
      bilingual: { headings: 'both', css: null },
      ereader: {
        enabled: true,
        page_numbers: 'synthetic',
        chars_per_page: 1850,
        normalize_cover: true,
        upgrade_epub2: true,
      },
      pdf: { page_size: 'a5', toc: true },
    },
    segmentation: { skip_selectors: [] },
    embeddings: { provider: 'none', model: null },
    ...overrides,
  }
}

type BlockOut = import('@/lib/api/types').BlockOut
type FindingOut = import('@/lib/api/types').FindingOut

/** A block of chapter `doc` (`GET .../documents/{idx}/blocks`), translated, with an `em` span. */
export function block(seq: number, overrides: Partial<BlockOut> = {}, doc = 0): BlockOut {
  return {
    id: `${String(doc).padStart(4, '0')}-${String(seq).padStart(5, '0')}`,
    document_idx: doc,
    seq,
    kind: 'paragraph',
    locator: `/p[${seq + 1}]`,
    source: `The ⟦1⟧fox⟦/1⟧ ran ${seq}.`,
    spans: [{ n: 1, tag: '{http://www.w3.org/1999/xhtml}em', attrs: {}, void: false, nsmap: {}, raw: null }],
    translation: `A ⟦1⟧raposa⟦/1⟧ correu ${seq}.`,
    status: 'done',
    error: null,
    attempts: 1,
    engine: 'fake',
    model: 'm',
    updated_at: '2026-12-04T10:00:00Z',
    findings: [],
    revision: null,
    ...overrides,
  }
}

/** A QA finding of a block (E12-6: a message for readers, `data` and `dismissed`). */
export function finding(blockId: string, overrides: Partial<FindingOut> = {}): FindingOut {
  return {
    id: 1,
    block_id: blockId,
    document_idx: Number(blockId.split('-')[0]) || 0,
    check: 'glossary',
    severity: 'warning',
    message: '“fox” should be translated as “raposa”.',
    data: { term: 'fox', rendering: 'raposa' },
    dismissed: false,
    created_at: '2026-12-04T10:00:00Z',
    ...overrides,
  }
}
