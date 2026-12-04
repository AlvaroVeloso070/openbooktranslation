/**
 * Typed client of the local API (`/api`), built on openapi-fetch and the types generated from
 * `openapi.json`. Every function resolves with the response body or rejects with an
 * {@link ApiError} that carries the server's `{"error": {...}}` details. By default, failures
 * are also shown as a toast with the server's message; pass `{ toast: false }` when the caller
 * shows the error itself (e.g. form validation next to the fields).
 */
import createClient from 'openapi-fetch';
import { toasts } from '#lib/stores/toasts.svelte.ts';
import type { paths } from './schema';
import type {
	CheckFilter,
	CheckName,
	ErrorInfo,
	FieldError,
	GlossaryEntry,
	OutputFormat,
	PipelineConfig,
	PlaceholderProblem,
	Severity,
	TranslationStatus
} from './types';

export class ApiError extends Error {
	readonly status: number;
	readonly code: string;
	readonly fields: FieldError[];
	readonly problems: PlaceholderProblem[];
	readonly hint: string | null;
	readonly resumeAfter: string | null;

	constructor(status: number, info: ErrorInfo) {
		super(info.message);
		this.name = 'ApiError';
		this.status = status;
		this.code = info.code;
		this.fields = info.fields ?? [];
		this.problems = info.problems ?? [];
		this.hint = info.hint ?? null;
		this.resumeAfter = info.resume_after ?? null;
	}
}

export const NETWORK_ERROR_MESSAGE =
	'Cannot reach the local server. Check that `obt serve` is still running.';

function isErrorInfo(value: unknown): value is ErrorInfo {
	if (typeof value !== 'object' || value === null) return false;
	const info = value as Record<string, unknown>;
	return typeof info.code === 'string' && typeof info.message === 'string';
}

/** The {@link ApiError} for an error response (`body` is the parsed JSON, if any). */
export function toApiError(status: number, body: unknown): ApiError {
	const info = typeof body === 'object' && body !== null ? (body as { error?: unknown }).error : null;
	if (isErrorInfo(info)) return new ApiError(status, info);
	return new ApiError(status, {
		code: `http_${status}`,
		message: `The server answered with an unexpected error (HTTP ${status}).`
	});
}

export function networkError(): ApiError {
	return new ApiError(0, { code: 'network_error', message: NETWORK_ERROR_MESSAGE });
}

export interface CallOptions {
	/** Show failures as a toast (default `true`). */
	toast?: boolean;
}

export function reportError(error: unknown): void {
	if (error instanceof ApiError) toasts.error(error.message, error.hint ?? undefined);
	else toasts.error(error instanceof Error ? error.message : String(error));
}

const client = createClient<paths>({
	baseUrl: typeof location === 'undefined' ? 'http://127.0.0.1' : location.origin,
	// Resolved at call time, so tests can stub `fetch`.
	fetch: (request: Request) => globalThis.fetch(request)
});

type Result<T> = { data?: T; error?: unknown; response: Response };

async function call<T>(run: () => Promise<Result<T>>, options: CallOptions = {}): Promise<T> {
	let result: Result<T>;
	try {
		result = await run();
	} catch {
		const error = networkError();
		if (options.toast !== false) reportError(error);
		throw error;
	}
	if (!result.response.ok) {
		const error = toApiError(result.response.status, result.error);
		if (options.toast !== false) reportError(error);
		throw error;
	}
	return result.data as T;
}

type Slug = { slug: string };
const at = (slug: string) => ({ params: { path: { slug } } }) as { params: { path: Slug } };

export const api = {
	health: (o?: CallOptions) => call(() => client.GET('/api/health'), o),
	engines: (o?: CallOptions) => call(() => client.GET('/api/engines'), o),
	engineHealth: (engineId: string, o?: CallOptions) =>
		call(
			() =>
				client.GET('/api/engines/{engine_id}/health', {
					params: { path: { engine_id: engineId } }
				}),
			o
		),
	presets: (o?: CallOptions) => call(() => client.GET('/api/presets'), o),

	projects: (o?: CallOptions) => call(() => client.GET('/api/projects'), o),
	project: (slug: string, o?: CallOptions) => call(() => client.GET('/api/projects/{slug}', at(slug)), o),
	deleteProject: (slug: string, o?: CallOptions) =>
		call(() => client.DELETE('/api/projects/{slug}', at(slug)), o),

	blocks: (
		slug: string,
		idx: number,
		query: {
			status?: TranslationStatus | null;
			check?: CheckFilter | null;
			revised?: boolean | null;
			offset?: number;
			limit?: number;
		} = {},
		o?: CallOptions
	) =>
		call(
			() =>
				client.GET('/api/projects/{slug}/documents/{idx}/blocks', {
					params: { path: { slug, idx }, query }
				}),
			o
		),
	block: (slug: string, blockId: string, o?: CallOptions) =>
		call(
			() =>
				client.GET('/api/projects/{slug}/blocks/{block_id}', {
					params: { path: { slug, block_id: blockId } }
				}),
			o
		),
	editBlock: (slug: string, blockId: string, text: string, o?: CallOptions) =>
		call(
			() =>
				client.PATCH('/api/projects/{slug}/blocks/{block_id}', {
					params: { path: { slug, block_id: blockId } },
					body: { text }
				}),
			o
		),
	retranslate: (slug: string, blockId: string, force = false, o?: CallOptions) =>
		call(
			() =>
				client.POST('/api/projects/{slug}/blocks/{block_id}/retranslate', {
					params: { path: { slug, block_id: blockId } },
					body: { force }
				}),
			o
		),

	pipeline: (slug: string, o?: CallOptions) =>
		call(() => client.GET('/api/projects/{slug}/pipeline', at(slug)), o),
	savePipeline: (slug: string, config: PipelineConfig, o?: CallOptions) =>
		call(() => client.PUT('/api/projects/{slug}/pipeline', { ...at(slug), body: config }), o),
	glossary: (slug: string, o?: CallOptions) =>
		call(() => client.GET('/api/projects/{slug}/glossary', at(slug)), o),
	saveGlossary: (slug: string, entries: GlossaryEntry[], o?: CallOptions) =>
		call(() => client.PUT('/api/projects/{slug}/glossary', { ...at(slug), body: { entries } }), o),

	startJob: (slug: string, scope: number[] | null = null, o?: CallOptions) =>
		call(() => client.POST('/api/projects/{slug}/jobs', { ...at(slug), body: { scope } }), o),
	jobs: (slug: string, o?: CallOptions) => call(() => client.GET('/api/projects/{slug}/jobs', at(slug)), o),
	job: (slug: string, jobId: number, o?: CallOptions) =>
		call(
			() =>
				client.GET('/api/projects/{slug}/jobs/{job_id}', {
					params: { path: { slug, job_id: jobId } }
				}),
			o
		),
	pauseJob: (slug: string, jobId: number, o?: CallOptions) =>
		call(
			() =>
				client.POST('/api/projects/{slug}/jobs/{job_id}/pause', {
					params: { path: { slug, job_id: jobId } }
				}),
			o
		),
	resumeJob: (slug: string, jobId: number, o?: CallOptions) =>
		call(
			() =>
				client.POST('/api/projects/{slug}/jobs/{job_id}/resume', {
					params: { path: { slug, job_id: jobId } }
				}),
			o
		),
	cancelJob: (slug: string, jobId: number, o?: CallOptions) =>
		call(
			() =>
				client.POST('/api/projects/{slug}/jobs/{job_id}/cancel', {
					params: { path: { slug, job_id: jobId } }
				}),
			o
		),

	analyze: (slug: string, o?: CallOptions) =>
		call(() => client.POST('/api/projects/{slug}/analyze', at(slug)), o),
	runQa: (slug: string, o?: CallOptions) => call(() => client.POST('/api/projects/{slug}/qa', at(slug)), o),
	findings: (
		slug: string,
		query: {
			document?: number | null;
			check?: CheckName | null;
			severity?: Severity | null;
			offset?: number;
			limit?: number;
		} = {},
		o?: CallOptions
	) => call(() => client.GET('/api/projects/{slug}/findings', { params: { path: { slug }, query } }), o),

	buildExport: (slug: string, format: OutputFormat | null = null, o?: CallOptions) =>
		call(() => client.POST('/api/projects/{slug}/exports', { ...at(slug), body: { format } }), o),
	exports: (slug: string, o?: CallOptions) =>
		call(() => client.GET('/api/projects/{slug}/exports', at(slug)), o),
	uploadCover: (slug: string, file: File, o?: CallOptions) =>
		call(
			() =>
				client.PUT('/api/projects/{slug}/cover', {
					...at(slug),
					// The generated type says `string` (binary); the form carries the File.
					body: { file: '' },
					bodySerializer: () => {
						const form = new FormData();
						form.append('file', file, file.name);
						return form;
					}
				}),
			o
		),
	deleteCover: (slug: string, o?: CallOptions) =>
		call(() => client.DELETE('/api/projects/{slug}/cover', at(slug)), o)
};

/** URL of a project's original book file. */
export const sourceUrl = (slug: string) => `/api/projects/${encodeURIComponent(slug)}/source`;

/** URL of a job's event stream. */
export const eventsUrl = (slug: string, jobId: number) =>
	`/api/projects/${encodeURIComponent(slug)}/jobs/${jobId}/events`;
