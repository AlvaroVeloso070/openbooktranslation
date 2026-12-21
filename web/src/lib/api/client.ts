/**
 * Typed client of the local API (`/api`), built on openapi-fetch and the types generated from
 * `openapi.json` (`pnpm gen:api`). Every function resolves with the response body or rejects
 * with an {@link ApiError} that carries the server's `{"error": {...}}` details. By default,
 * failures are also shown as a toast with the server's message (and its hint as the second
 * line); pass `{ toast: false }` when the caller shows the error itself (e.g. form validation
 * next to the fields, or a 404 the screen explains).
 *
 * Endpoints that are not in {@link api} yet can be called the same way:
 *
 *     call(() => client.GET('/api/some/path', { params: { ... } }), options)
 */
import createClient from 'openapi-fetch'
import { toast } from 'sonner'
import { getT } from '@/i18n'
import type { paths } from './schema'
import type {
  BookMetadataIn,
  CheckFilter,
  CheckName,
  ErrorInfo,
  FieldError,
  GlossaryEntry,
  OutputFormat,
  PipelineConfig,
  PlaceholderProblem,
  Severity,
  TranslationStatus,
} from './types'

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly fields: FieldError[]
  readonly problems: PlaceholderProblem[]
  readonly hint: string | null
  readonly resumeAfter: string | null
  /** For `missing_extra`: the add-on that would fix it, which the UI offers to install (ADR 0019). */
  readonly addon: string | null

  constructor(status: number, info: ErrorInfo) {
    super(info.message)
    this.name = 'ApiError'
    this.status = status
    this.code = info.code
    this.fields = info.fields ?? []
    this.problems = info.problems ?? []
    this.hint = info.hint ?? null
    this.resumeAfter = info.resume_after ?? null
    this.addon = info.addon ?? null
  }
}

/** The message of a network failure, in English (see {@link networkErrorMessage} for the current language). */
export const NETWORK_ERROR_MESSAGE = 'Cannot reach the local server. Check that `obt serve` is still running.'

/** The message of a network failure in the current language. */
export function networkErrorMessage(): string {
  return getT().lib.network
}

function isErrorInfo(value: unknown): value is ErrorInfo {
  if (typeof value !== 'object' || value === null) return false
  const info = value as Record<string, unknown>
  return typeof info.code === 'string' && typeof info.message === 'string'
}

/** The {@link ApiError} for an error response (`body` is the parsed JSON, if any). */
export function toApiError(status: number, body: unknown): ApiError {
  const info = typeof body === 'object' && body !== null ? (body as { error?: unknown }).error : null
  if (isErrorInfo(info)) return new ApiError(status, info)
  return new ApiError(status, {
    code: `http_${status}`,
    message: getT().lib.httpError(status),
  })
}

export function networkError(): ApiError {
  return new ApiError(0, { code: 'network_error', message: networkErrorMessage() })
}

export interface CallOptions {
  /** Show failures as a toast (default `true`). */
  toast?: boolean
}

/** Show an error as a toast: the server's message, and its hint (what to do) as the description. */
export function reportError(error: unknown): void {
  if (error instanceof ApiError) toast.error(error.message, error.hint ? { description: error.hint } : undefined)
  else toast.error(error instanceof Error ? error.message : String(error))
}

/** The raw openapi-fetch client; wrap its calls in {@link call}. */
export const client = createClient<paths>({
  baseUrl: typeof location === 'undefined' ? 'http://127.0.0.1' : location.origin,
  // Resolved at call time, so tests can stub `fetch`.
  fetch: (request: Request) => globalThis.fetch(request),
})

type Result<T> = { data?: T; error?: unknown; response: Response }

/** Run an openapi-fetch call: resolve with its data, or reject (and toast) with an {@link ApiError}. */
export async function call<T>(run: () => Promise<Result<T>>, options: CallOptions = {}): Promise<T> {
  let result: Result<T>
  try {
    result = await run()
  } catch {
    const error = networkError()
    if (options.toast !== false) reportError(error)
    throw error
  }
  if (!result.response.ok) {
    const error = toApiError(result.response.status, result.error)
    if (options.toast !== false) reportError(error)
    throw error
  }
  return result.data as T
}

type Slug = { slug: string }
const at = (slug: string) => ({ params: { path: { slug } } }) as { params: { path: Slug } }
const atJob = (slug: string, jobId: number) => ({ params: { path: { slug, job_id: jobId } } })
const atBlock = (slug: string, blockId: string) => ({ params: { path: { slug, block_id: blockId } } })

export const api = {
  health: (o?: CallOptions) => call(() => client.GET('/api/health'), o),
  engines: (o?: CallOptions) => call(() => client.GET('/api/engines'), o),
  /** `fresh`: skip the server's 30-second cache (while waiting for a sign-in). */
  engineHealth: (engineId: string, o?: CallOptions, fresh = false) =>
    call(() => client.GET('/api/engines/{engine_id}/health', { params: { path: { engine_id: engineId }, query: fresh ? { fresh: true } : {} } }), o),
  models: (engineId: string, o?: CallOptions) => call(() => client.GET('/api/engines/{engine_id}/models', { params: { path: { engine_id: engineId } } }), o),
  presets: (o?: CallOptions) => call(() => client.GET('/api/presets'), o),

  projects: (o?: CallOptions) => call(() => client.GET('/api/projects'), o),
  project: (slug: string, o?: CallOptions) => call(() => client.GET('/api/projects/{slug}', at(slug)), o),
  deleteProject: (slug: string, o?: CallOptions) => call(() => client.DELETE('/api/projects/{slug}', at(slug)), o),
  documents: (slug: string, o?: CallOptions) => call(() => client.GET('/api/projects/{slug}/documents', at(slug)), o),

  blocks: (
    slug: string,
    idx: number,
    query: {
      status?: TranslationStatus | null
      check?: CheckFilter | null
      revised?: boolean | null
      offset?: number
      limit?: number
    } = {},
    o?: CallOptions,
  ) => call(() => client.GET('/api/projects/{slug}/documents/{idx}/blocks', { params: { path: { slug, idx }, query } }), o),
  block: (slug: string, blockId: string, o?: CallOptions) => call(() => client.GET('/api/projects/{slug}/blocks/{block_id}', atBlock(slug, blockId)), o),
  editBlock: (slug: string, blockId: string, text: string, o?: CallOptions) =>
    call(() => client.PATCH('/api/projects/{slug}/blocks/{block_id}', { ...atBlock(slug, blockId), body: { text } }), o),
  retranslate: (slug: string, blockId: string, force = false, o?: CallOptions) =>
    call(() => client.POST('/api/projects/{slug}/blocks/{block_id}/retranslate', { ...atBlock(slug, blockId), body: { force } }), o),

  pipeline: (slug: string, o?: CallOptions) => call(() => client.GET('/api/projects/{slug}/pipeline', at(slug)), o),
  savePipeline: (slug: string, config: PipelineConfig, o?: CallOptions) =>
    call(() => client.PUT('/api/projects/{slug}/pipeline', { ...at(slug), body: config }), o),
  glossary: (slug: string, o?: CallOptions) => call(() => client.GET('/api/projects/{slug}/glossary', at(slug)), o),
  saveGlossary: (slug: string, entries: GlossaryEntry[], o?: CallOptions) =>
    call(() => client.PUT('/api/projects/{slug}/glossary', { ...at(slug), body: { entries } }), o),

  startJob: (slug: string, scope: number[] | null = null, o?: CallOptions) =>
    call(() => client.POST('/api/projects/{slug}/jobs', { ...at(slug), body: { scope } }), o),
  jobs: (slug: string, o?: CallOptions) => call(() => client.GET('/api/projects/{slug}/jobs', at(slug)), o),
  job: (slug: string, jobId: number, o?: CallOptions) => call(() => client.GET('/api/projects/{slug}/jobs/{job_id}', atJob(slug, jobId)), o),
  /** Answers with the job *before* the pause: wait for `job.paused` on the stream. */
  pauseJob: (slug: string, jobId: number, o?: CallOptions) => call(() => client.POST('/api/projects/{slug}/jobs/{job_id}/pause', atJob(slug, jobId)), o),
  resumeJob: (slug: string, jobId: number, o?: CallOptions) => call(() => client.POST('/api/projects/{slug}/jobs/{job_id}/resume', atJob(slug, jobId)), o),
  /** Answers with the job *before* the cancel: wait for `job.cancelled` on the stream. */
  cancelJob: (slug: string, jobId: number, o?: CallOptions) => call(() => client.POST('/api/projects/{slug}/jobs/{job_id}/cancel', atJob(slug, jobId)), o),

  /** Start the analysis in the background (202 with `status: running`); follow it with {@link api.analysis}. */
  analyze: (slug: string, o?: CallOptions) => call(() => client.POST('/api/projects/{slug}/analyze', at(slug)), o),
  /** The analysis started last (404 `analysis_not_found` when none was, since the server started). */
  analysis: (slug: string, o?: CallOptions) => call(() => client.GET('/api/projects/{slug}/analysis', at(slug)), o),
  runQa: (slug: string, o?: CallOptions) => call(() => client.POST('/api/projects/{slug}/qa', at(slug)), o),
  findings: (
    slug: string,
    query: {
      document?: number | null
      check?: CheckName | null
      severity?: Severity | null
      offset?: number
      limit?: number
    } = {},
    o?: CallOptions,
  ) => call(() => client.GET('/api/projects/{slug}/findings', { params: { path: { slug }, query } }), o),

  buildExport: (slug: string, format: OutputFormat | null = null, o?: CallOptions) =>
    call(() => client.POST('/api/projects/{slug}/exports', { ...at(slug), body: { format } }), o),
  exports: (slug: string, o?: CallOptions) => call(() => client.GET('/api/projects/{slug}/exports', at(slug)), o),
  uploadCover: (slug: string, file: File, o?: CallOptions) =>
    call(
      () =>
        client.PUT('/api/projects/{slug}/cover', {
          ...at(slug),
          // The generated type says `string` (binary); the form carries the File.
          body: { file: '' },
          bodySerializer: () => {
            const form = new FormData()
            form.append('file', file, file.name)
            return form
          },
        }),
      o,
    ),
  deleteCover: (slug: string, o?: CallOptions) => call(() => client.DELETE('/api/projects/{slug}/cover', at(slug)), o),

  /** The title and authors in the target language (E16), and the name the exports get. */
  metadata: (slug: string, o?: CallOptions) => call(() => client.GET('/api/projects/{slug}/metadata', at(slug)), o),
  saveMetadata: (slug: string, body: BookMetadataIn, o?: CallOptions) => call(() => client.PUT('/api/projects/{slug}/metadata', { ...at(slug), body }), o),
  /** Ask the engine now. Rejects with 409 `metadata_edited` when the user edited them, unless `replaceEdit`. */
  suggestMetadata: (slug: string, replaceEdit = false, o?: CallOptions) =>
    call(() => client.POST('/api/projects/{slug}/metadata/suggest', { ...at(slug), body: { replace_edit: replaceEdit } }), o),
  /** Back to the original title and authors (the next job suggests them again). */
  resetMetadata: (slug: string, o?: CallOptions) => call(() => client.DELETE('/api/projects/{slug}/metadata', at(slug)), o),
}

const enc = encodeURIComponent

/** URL of a project's original book file. */
export const sourceUrl = (slug: string) => `/api/projects/${enc(slug)}/source`

/** URL of a job's event stream. */
export const eventsUrl = (slug: string, jobId: number) => `/api/projects/${enc(slug)}/jobs/${jobId}/events`
