/**
 * Shapes of the data the UI consumes. They mirror the backend's response models in
 * `src/openbooktranslation/server/schemas.py` so the mock layer can later be swapped for the real
 * API (generated types via openapi-typescript). Fields marked PROPOSED do not exist in the backend
 * yet: the prototype assumes them and the README lists them as follow-ups.
 */

export type BookFormat = 'epub' | 'txt' | 'md' | 'pdf' | 'docx'
export type OutputFormat = 'epub' | 'bilingual-epub' | 'md' | 'txt' | 'docx'
export type JobStatus = 'running' | 'paused' | 'completed' | 'failed' | 'cancelled' | 'interrupted'
export type EngineId = 'claude-subscription' | 'anthropic-api' | 'codex-cli' | 'gemini-cli' | 'ollama'
export type HealthStatus = 'ok' | 'not_installed' | 'auth_required' | 'error'
export type Effort = 'low' | 'medium' | 'high'

export interface StatusCounts {
  pending: number
  in_progress: number
  done: number
  failed: number
  edited: number
  total: number
}

export interface JobOut {
  id: number
  status: JobStatus
  reason: string | null
  resume_after: string | null
  started_at: string
  finished_at: string | null
  engine: string | null
  model: string | null
}

export interface ProjectSummaryOut {
  slug: string
  title: string
  authors: string[]
  source_format: BookFormat
  original_filename: string
  source_language: string | null
  target_language: string
  created_at: string
  updated_at: string
  progress: StatusCounts
  latest_job: JobOut | null
  /** PROPOSED: today only `ProjectOut` has it, so the library would need one request per book. */
  cover_url: string | null
  /** PROPOSED: number of chapters, for the library card. */
  chapters: number
}

export interface DocumentOut {
  idx: number
  href: string
  title: string | null
  blocks: number
  progress: StatusCounts
  /** PROPOSED: source tokens in the chapter, so the time-left estimate can weight by size. */
  tokens: number
}

export interface UsageSummary {
  calls: number
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
  cache_write_tokens: number
  cost_usd: number | null
}

export interface ProjectOut extends ProjectSummaryOut {
  book_language: string | null
  engine: { id: EngineId; model: string; effort: Effort; concurrency: number }
  output_formats: OutputFormat[]
  documents: DocumentOut[]
  usage: UsageSummary
}

export interface ExportFileOut {
  name: string
  size: number
  modified_at: string
  url: string
}

export interface ExportOut extends ExportFileOut {
  format: OutputFormat
  total: number
  translated: number
  untranslated: number
  failed: number
  edited: number
  pages: number | null
  cover: 'found' | 'custom' | 'none' | null
  warnings: string[]
}

export interface EngineModel {
  id: string
  label: string
  hint?: string
}

export interface EngineOut {
  id: EngineId
  display_name: string
  /** How it is paid for, in the user's words. */
  kind: 'subscription' | 'api' | 'local'
  setup_hint: string
  supports_effort: boolean
}

export interface EngineHealthOut {
  engine: EngineId
  status: HealthStatus
  message: string | null
  hint: string | null
}

/** Events of `GET /projects/{slug}/jobs/{id}/events` (SSE). */
export type JobEvent =
  | { type: 'job.started'; at: number }
  | { type: 'job.progress'; at: number; data: { done: number; failed: number; pending: number; total: number } }
  | {
      type: 'chunk.completed'
      at: number
      data: { document_idx: number; blocks: number; tokens: number; output_tokens: number }
    }
  | { type: 'chunk.failed'; at: number; data: { document_idx: number; blocks: number; error: string } }
  | { type: 'job.paused'; at: number; data: { reason: 'user' | 'rate_limit'; resume_after: number | null } }
  | { type: 'job.resumed'; at: number }
  | { type: 'job.completed'; at: number }
  | { type: 'job.cancelled'; at: number }

// ------------------------------------------------------------------ review (blocks and QA, E07)

export type TranslationStatus = 'pending' | 'in_progress' | 'done' | 'failed' | 'edited'
export type BlockKind = 'heading' | 'paragraph' | 'list_item' | 'table_cell' | 'caption' | 'toc_label' | 'other'
export type CheckName = 'placeholders' | 'length_ratio' | 'untranslated' | 'glossary' | 'artifacts'
export type Severity = 'info' | 'warning' | 'error'

/** What a placeholder stands for (`InlineSpan` in `model.py`). */
export interface InlineSpan {
  n: number
  /** Clark notation, e.g. `{http://www.w3.org/1999/xhtml}em`. */
  tag: string
  attrs?: Record<string, string>
  void?: boolean
  /** The original XML of an opaque span. */
  raw?: string | null
  nsmap?: Record<string, string>
}

export interface PlaceholderProblem {
  kind: 'stray_bracket' | 'unknown' | 'duplicated' | 'missing' | 'bad_nesting'
  n: number | null
  message: string
}

export interface FindingOut {
  id: number
  block_id: string
  document_idx: number
  check: CheckName
  severity: Severity
  message: string
  created_at: string
}

/** A correction the LLM review pass made to a block. */
export interface RevisionOut {
  old_text: string
  new_text: string
  job_id: number | null
  engine: string | null
  model: string | null
  created_at: string
}

export interface BlockOut {
  id: string
  document_idx: number
  seq: number
  kind: BlockKind
  locator: string
  /** Source text with placeholders (`⟦1⟧…⟦/1⟧`, `⟦2/⟧`). */
  source: string
  spans: InlineSpan[]
  translation: string | null
  status: TranslationStatus
  error: string | null
  attempts: number
  engine: string | null
  model: string | null
  updated_at: string | null
  findings: FindingOut[]
  revision: RevisionOut | null
}
