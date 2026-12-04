/**
 * Live state of one job, fed by its server-sent event stream
 * (`GET /api/projects/{slug}/jobs/{id}/events`, architecture §7).
 *
 * - The first message is a `snapshot` (job row, progress counts, whether it runs).
 * - Then job events, each with an `id` used to resume: after a dropped connection the store
 *   reconnects itself with `?last_event_id=<id>` (EventSource cannot set the `Last-Event-ID`
 *   header on a new connection), and the server replays what was missed.
 * - The stream ends after `job.completed`, `job.failed` or `job.cancelled`; the store closes
 *   and does not reconnect. A paused job's stream stays open.
 */
import { eventsUrl } from '#lib/api/client.ts';
import type {
	EventType,
	JobEvent,
	JobOut,
	JobProgressCounts,
	JobSnapshot,
	JobStatus
} from '#lib/api/types.ts';

export const EVENT_TYPES: readonly EventType[] = [
	'job.started',
	'job.progress',
	'chunk.completed',
	'chunk.failed',
	'job.paused',
	'job.resumed',
	'job.completed',
	'job.failed',
	'job.cancelled',
	'stage.started',
	'stage.completed',
	'stage.failed',
	'chunk.revised'
];

const TERMINAL: Partial<Record<EventType, JobStatus>> = {
	'job.completed': 'completed',
	'job.failed': 'failed',
	'job.cancelled': 'cancelled'
};

export interface FailedChunk {
	blockIds: string[];
	error: string;
	kind: string;
}

export interface PauseDetails {
	reason: string | null;
	resumeAfter: string | null;
	message: string | null;
	hint: string | null;
}

/** The quality stages a job runs around the translation (E07). */
export type StageName = 'analyze' | 'review';

export interface StageState {
	status: 'running' | 'completed' | 'failed';
	/** The event's data: counts (`added`, `findings`, `revised`, ...) or `error`. */
	data: Record<string, unknown>;
}

export interface JobStreamOptions {
	/** The EventSource implementation (tests pass a mock). */
	EventSource?: typeof EventSource;
	/** Delay before reconnect attempt `attempt` (1-based), in ms. */
	reconnectDelay?: (attempt: number) => number;
	/** Called for every job event after the store has applied it. */
	onEvent?: (event: JobEvent) => void;
}

export const defaultReconnectDelay = (attempt: number) => Math.min(1000 * 2 ** (attempt - 1), 15000);

type Data = Record<string, unknown>;

const str = (value: unknown): string | null => (typeof value === 'string' ? value : null);

function counts(data: Data): JobProgressCounts | null {
	const { done, failed, pending, total } = data;
	if ([done, failed, pending, total].every((v) => typeof v === 'number')) {
		return { done, failed, pending, total } as JobProgressCounts;
	}
	return null;
}

export class JobStream {
	job = $state<JobOut | null>(null);
	progress = $state<JobProgressCounts | null>(null);
	/** Whether this server runs the job right now (from the snapshot and later events). */
	running = $state(false);
	connected = $state(false);
	/** The stream ended for good (terminal event, or `close()`). */
	closed = $state(false);
	pause = $state<PauseDetails | null>(null);
	failedChunks = $state<FailedChunk[]>([]);
	/** The analyze and review stages seen on this stream. */
	stages = $state<Partial<Record<StageName, StageState>>>({});
	/** Blocks the LLM review corrected so far. */
	revised = $state(0);
	lastEventId: string | null = null;
	reconnects = 0;

	readonly slug: string;
	readonly jobId: number;
	#options: JobStreamOptions;
	#source: EventSource | null = null;
	#timer: ReturnType<typeof setTimeout> | null = null;
	#attempt = 0;

	constructor(slug: string, jobId: number, options: JobStreamOptions = {}) {
		this.slug = slug;
		this.jobId = jobId;
		this.#options = options;
	}

	get status(): JobStatus | null {
		return this.job?.status ?? null;
	}

	/** The URL to (re)connect to, with the last seen event id. */
	url(): string {
		const base = eventsUrl(this.slug, this.jobId);
		return this.lastEventId === null ? base : `${base}?last_event_id=${encodeURIComponent(this.lastEventId)}`;
	}

	connect(): void {
		if (this.closed) return;
		const Source = this.#options.EventSource ?? globalThis.EventSource;
		const source = new Source(this.url());
		this.#source = source;
		source.addEventListener('open', () => {
			this.connected = true;
		});
		source.addEventListener('snapshot', (event) => this.#onSnapshot(event as MessageEvent));
		for (const type of EVENT_TYPES) {
			source.addEventListener(type, (event) => this.#onEvent(event as MessageEvent));
		}
		source.addEventListener('error', () => this.#onError(source));
	}

	close(): void {
		this.closed = true;
		this.connected = false;
		if (this.#timer !== null) clearTimeout(this.#timer);
		this.#timer = null;
		this.#source?.close();
		this.#source = null;
	}

	#onSnapshot(message: MessageEvent) {
		const snapshot = JSON.parse(message.data) as JobSnapshot;
		this.#attempt = 0;
		this.connected = true;
		this.job = snapshot.job;
		this.progress = snapshot.progress;
		this.running = snapshot.running;
		if (snapshot.job.status === 'paused') {
			this.pause = {
				reason: snapshot.job.reason,
				resumeAfter: snapshot.job.resume_after,
				message: this.pause?.message ?? null,
				hint: this.pause?.hint ?? null
			};
		}
		if (TERMINAL_STATUSES.has(snapshot.job.status)) this.#finish();
	}

	#onEvent(message: MessageEvent) {
		if (message.lastEventId) this.lastEventId = message.lastEventId;
		const event = JSON.parse(message.data) as JobEvent;
		this.#attempt = 0;
		this.apply(event);
		this.#options.onEvent?.(event);
		if (TERMINAL[event.type]) this.#finish();
	}

	/** Apply one event to the state (public for the Run screen's optimistic updates). */
	apply(event: JobEvent): void {
		const data = event.data as Data;
		const progress = counts(data);
		if (progress) this.progress = progress;
		const job = this.job;
		const setStatus = (status: JobStatus, reason: string | null = null) => {
			if (job) this.job = { ...job, status, reason, resume_after: str(data.resume_after) };
		};
		switch (event.type) {
			case 'job.started':
			case 'job.resumed':
				setStatus('running');
				this.running = true;
				this.pause = null;
				break;
			case 'job.paused':
				setStatus('paused', str(data.reason));
				this.running = false;
				this.pause = {
					reason: str(data.reason),
					resumeAfter: str(data.resume_after),
					message: str(data.message),
					hint: str(data.hint)
				};
				break;
			case 'chunk.failed':
				this.failedChunks = [
					...this.failedChunks,
					{
						blockIds: Array.isArray(data.block_ids) ? (data.block_ids as string[]) : [],
						error: str(data.error) ?? 'The engine could not translate this chunk.',
						kind: str(data.kind) ?? 'EngineError'
					}
				];
				break;
			case 'stage.started':
			case 'stage.completed':
			case 'stage.failed': {
				const stage = str(data.stage);
				if (stage === 'analyze' || stage === 'review') {
					const status = event.type === 'stage.started' ? 'running' : event.type.slice(6);
					this.stages = { ...this.stages, [stage]: { status, data } as StageState };
				}
				break;
			}
			case 'chunk.revised':
				this.revised += Array.isArray(data.block_ids) ? data.block_ids.length : 0;
				break;
			default: {
				const terminal = TERMINAL[event.type];
				if (terminal) {
					setStatus(terminal, event.type === 'job.failed' ? str(data.error) : null);
					this.running = false;
					this.pause = null;
				}
			}
		}
	}

	#finish() {
		this.running = false;
		this.close();
	}

	#onError(source: EventSource) {
		if (this.closed || source !== this.#source) return;
		// Take over reconnecting, so the next request carries `?last_event_id=`.
		source.close();
		this.#source = null;
		this.connected = false;
		this.#attempt += 1;
		this.reconnects += 1;
		const delay = (this.#options.reconnectDelay ?? defaultReconnectDelay)(this.#attempt);
		this.#timer = setTimeout(() => {
			this.#timer = null;
			this.connect();
		}, delay);
	}
}

const TERMINAL_STATUSES = new Set<JobStatus>(['completed', 'failed', 'cancelled', 'interrupted']);
