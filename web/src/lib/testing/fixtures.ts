// Sample API objects for component tests.
import type { JobOut, LibraryBook, PipelineConfig, ProjectOut, StatusCounts } from '@/lib/api/types'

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
    findings: { total: 0, blocks: 0, by_check: {}, by_severity: {} },
    ...overrides,
  }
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
      analyze: { enabled: false, sample_tokens: 600, max_total_tokens: 24000, style_notes: '' },
      translate: {
        chunk_tokens: 1500,
        max_retries: 2,
        context: { previous_blocks: 3 },
        style_prompt: 'archaic',
      },
      review: {
        enabled: false,
        llm_pass: false,
        llm_scope: 'findings',
        length_ratio: { min: 0.5, max: 2, pairs: {} },
        min_detect_chars: 40,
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
    },
    segmentation: { skip_selectors: [] },
    ...overrides,
  }
}
