import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { tick } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '#lib/api/client.ts';
import type { JobEvent, JobOut, ProjectOut } from '#lib/api/types.ts';
import { app } from '#lib/stores/app.svelte.ts';
import { toasts } from '#lib/stores/toasts.svelte.ts';
import { job, project } from '#lib/testing/fixtures.ts';
import { asEventSource, MockEventSource } from '#lib/testing/mockEventSource.ts';
import RunScreen from './RunScreen.svelte';

const mocks = vi.hoisted(() => ({
	startJob: vi.fn(),
	pauseJob: vi.fn(),
	resumeJob: vi.fn(),
	cancelJob: vi.fn(),
	blocks: vi.fn(),
	retranslate: vi.fn()
}));

vi.mock('#lib/api/client.ts', async (original) => ({
	...(await original<typeof import('#lib/api/client.ts')>()),
	api: mocks
}));

const progress = { done: 4, failed: 0, pending: 6, total: 10 };

function event(type: JobEvent['type'], data: Record<string, unknown> = {}, seq = 1): JobEvent {
	return { seq, type, project: 'three-fables', job_id: 1, at: '2026-12-04T10:00:00Z', data };
}

function snapshot(source: MockEventSource, j: JobOut, running = j.status === 'running') {
	source.open();
	source.emit('snapshot', { project: 'three-fables', job: j, progress, running });
}

function setup(data: ProjectOut = project()) {
	const refresh = vi.fn(async () => data);
	const result = render(RunScreen, {
		props: {
			project: data,
			refresh,
			EventSourceImpl: asEventSource(MockEventSource),
			reconnectDelay: () => 10
		}
	});
	return { ...result, refresh };
}

const button = (name: string | RegExp) => screen.getByRole('button', { name });

beforeEach(() => {
	MockEventSource.reset();
	localStorage.clear();
	toasts.clear();
	app.health = { status: 'ok', version: '0.1.0', engine_override: null };
	app.engines = [];
	mocks.blocks.mockResolvedValue({ items: [], total: 0, offset: 0, limit: 500 });
});

afterEach(() => {
	vi.useRealTimers();
	vi.clearAllMocks();
});

describe('RunScreen controls', () => {
	it('offers Start when nothing ran yet, and connects to the new job', async () => {
		mocks.startJob.mockResolvedValue(job({ id: 7 }));
		setup();
		expect(screen.getByText('Not started')).toBeInTheDocument();
		expect(button('Pause')).toBeDisabled();
		expect(button('Cancel')).toBeDisabled();
		await fireEvent.click(button('Start translating'));
		await waitFor(() => expect(MockEventSource.instances).toHaveLength(1));
		expect(mocks.startJob).toHaveBeenCalledWith('three-fables');
		expect(MockEventSource.last.url).toBe('/api/projects/three-fables/jobs/7/events');
		snapshot(MockEventSource.last, job({ id: 7 }));
		await tick();
		expect(button('Pause')).toBeEnabled();
		expect(button('Cancel')).toBeEnabled();
		expect(button('Start a new run')).toBeDisabled();
	});

	it('Pause waits for job.paused before it enables Resume', async () => {
		// The pause endpoint answers with the job as it was (still running).
		mocks.pauseJob.mockResolvedValue(job());
		setup(project({ latest_job: job() }));
		snapshot(MockEventSource.last, job());
		await tick();

		await fireEvent.click(button('Pause'));
		await tick();
		expect(mocks.pauseJob).toHaveBeenCalledWith('three-fables', 1);
		expect(button('Pause')).toBeDisabled();
		expect(button('Pause')).toHaveAttribute('aria-busy', 'true');
		expect(button('Cancel')).toBeDisabled();

		MockEventSource.last.emit('job.paused', event('job.paused', { reason: 'user', ...progress }), 'r-2');
		await tick();
		expect(screen.getByRole('heading', { name: 'Paused' })).toBeInTheDocument();
		expect(button('Resume')).toBeEnabled();
		expect(button('Cancel')).toBeEnabled();
		expect(button('Pause')).toBeDisabled();
	});

	it('Cancel waits for job.cancelled, then offers a new run', async () => {
		mocks.cancelJob.mockResolvedValue(job());
		setup(project({ latest_job: job() }));
		snapshot(MockEventSource.last, job());
		await tick();
		await fireEvent.click(button('Cancel'));
		await tick();
		expect(button('Start a new run')).toBeDisabled();
		MockEventSource.last.emit('job.cancelled', event('job.cancelled', {}), 'r-2');
		await tick();
		expect(button('Start a new run')).toBeEnabled();
		expect(MockEventSource.last.readyState).toBe(MockEventSource.CLOSED);
	});

	it('Resume continues on the open stream', async () => {
		const paused = job({ status: 'paused', reason: 'user' });
		mocks.resumeJob.mockResolvedValue(job());
		setup(project({ latest_job: paused }));
		snapshot(MockEventSource.last, paused, false);
		await tick();
		await fireEvent.click(button('Resume'));
		await waitFor(() => expect(button('Pause')).toBeEnabled());
		expect(mocks.resumeJob).toHaveBeenCalledWith('three-fables', 1);
		expect(MockEventSource.instances).toHaveLength(1);
	});

	it('re-reads the project when the job changed under a control', async () => {
		mocks.pauseJob.mockRejectedValue(new ApiError(409, { code: 'job_not_running', message: 'not running' }));
		const { refresh } = setup(project({ latest_job: job() }));
		snapshot(MockEventSource.last, job());
		await tick();
		await fireEvent.click(button('Pause'));
		await waitFor(() => expect(refresh).toHaveBeenCalled());
		expect(button('Pause')).toBeEnabled();
	});

	it('shows reconnecting while the live updates are down', async () => {
		setup(project({ latest_job: job() }));
		snapshot(MockEventSource.last, job());
		MockEventSource.last.emit('job.progress', event('job.progress', progress, 3), 'r-3');
		await tick();
		MockEventSource.last.fail();
		await tick();
		expect(screen.getByText(/Reconnecting to the live updates/)).toBeInTheDocument();
		await waitFor(() => expect(MockEventSource.instances).toHaveLength(2));
		expect(MockEventSource.last.url).toBe('/api/projects/three-fables/jobs/1/events?last_event_id=r-3');
	});

	it('announces the fake engine in demo mode', () => {
		app.health = { status: 'ok', version: '0.1.0', engine_override: 'fake' };
		setup();
		expect(screen.getByText(/Demo mode/)).toBeInTheDocument();
	});
});

describe('RunScreen pause banners', () => {
	it('shows the sign-in hint when the engine is signed out', async () => {
		const paused = job({ status: 'paused', reason: 'auth_required' });
		setup(project({ latest_job: paused }));
		snapshot(MockEventSource.last, paused, false);
		MockEventSource.last.emit(
			'job.paused',
			event('job.paused', {
				reason: 'auth_required',
				message: 'signed out',
				hint: 'Run `claude`, then `/login`.',
				...progress
			})
		);
		await tick();
		expect(screen.getByRole('heading', { name: /needs you to sign in/ })).toBeInTheDocument();
		expect(screen.getByText('/login', { selector: 'code' })).toBeInTheDocument();
	});

	it('rate limit: counts down and resumes automatically when the toggle is on', async () => {
		vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] });
		vi.setSystemTime(new Date('2026-12-04T10:00:00Z'));
		const paused = job({ status: 'paused', reason: 'rate_limited', resume_after: '2026-12-04T10:01:15Z' });
		mocks.resumeJob.mockResolvedValue(job());
		setup(project({ latest_job: paused }));
		snapshot(MockEventSource.last, paused, false);
		MockEventSource.last.emit(
			'job.paused',
			event('job.paused', {
				reason: 'rate_limited',
				resume_after: '2026-12-04T10:01:15Z',
				message: 'limit',
				...progress
			})
		);
		await tick();
		expect(screen.getByRole('heading', { name: /usage limit was reached/ })).toBeInTheDocument();
		expect(screen.getByText('1:15')).toBeInTheDocument();

		await fireEvent.click(screen.getByRole('checkbox', { name: 'Resume automatically' }));
		expect(localStorage.getItem('obt.autoResume.three-fables')).toBe('1');
		await vi.advanceTimersByTimeAsync(10_000);
		expect(screen.getByText('1:05')).toBeInTheDocument();
		expect(mocks.resumeJob).not.toHaveBeenCalled();

		await vi.advanceTimersByTimeAsync(66_000);
		expect(mocks.resumeJob).toHaveBeenCalledTimes(1);
	});

	it('rate limit: without auto-resume the countdown ends and waits for Resume now', async () => {
		vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] });
		vi.setSystemTime(new Date('2026-12-04T10:00:00Z'));
		const paused = job({ status: 'paused', reason: 'rate_limited', resume_after: '2026-12-04T10:00:05Z' });
		mocks.resumeJob.mockResolvedValue(job());
		setup(project({ latest_job: paused }));
		snapshot(MockEventSource.last, paused, false);
		MockEventSource.last.emit(
			'job.paused',
			event('job.paused', { reason: 'rate_limited', resume_after: '2026-12-04T10:00:05Z', ...progress })
		);
		await tick();
		await vi.advanceTimersByTimeAsync(6_000);
		expect(screen.getByText(/The limit should be lifted now/)).toBeInTheDocument();
		expect(mocks.resumeJob).not.toHaveBeenCalled();
		await fireEvent.click(button('Resume now'));
		await vi.advanceTimersByTimeAsync(0);
		expect(mocks.resumeJob).toHaveBeenCalledTimes(1);
	});

	it('remembers the auto-resume choice per book', async () => {
		localStorage.setItem('obt.autoResume.three-fables', '1');
		const paused = job({ status: 'paused', reason: 'rate_limited', resume_after: '2099-01-01T00:00:00Z' });
		setup(project({ latest_job: paused }));
		snapshot(MockEventSource.last, paused, false);
		MockEventSource.last.emit(
			'job.paused',
			event('job.paused', { reason: 'rate_limited', resume_after: '2099-01-01T00:00:00Z', ...progress })
		);
		await tick();
		expect(screen.getByRole('checkbox', { name: 'Resume automatically' })).toBeChecked();
	});
});

describe('RunScreen failed chunks', () => {
	it('lists live failures and retries them block by block', async () => {
		const done = job({ status: 'completed', finished_at: '2026-12-04T10:05:00Z' });
		mocks.retranslate.mockResolvedValue({});
		const { refresh } = setup(project({ latest_job: done }));
		snapshot(MockEventSource.last, job());
		MockEventSource.last.emit(
			'chunk.failed',
			event('chunk.failed', {
				block_ids: ['0001-00001', '0001-00002'],
				error: 'refused',
				kind: 'ContentRefused'
			})
		);
		await tick();
		expect(screen.getByText('refused')).toBeInTheDocument();
		// Retry waits until no run is active.
		expect(button('Retry')).toBeDisabled();

		MockEventSource.last.emit('job.completed', event('job.completed', {}), 'r-9');
		await tick();
		await fireEvent.click(button('Retry'));
		await waitFor(() => expect(refresh).toHaveBeenCalled());
		expect(mocks.retranslate.mock.calls).toEqual([
			['three-fables', '0001-00001', false],
			['three-fables', '0001-00002', false]
		]);
		expect(toasts.items.map((t) => t.message)).toContain('Translated 2 of 2 blocks again.');
	});

	it('loads failures stored by earlier runs, grouped by error', async () => {
		const data = project();
		data.documents[1].progress.failed = 2;
		const block = (id: string, error: string) => ({ id, document_idx: 1, error });
		mocks.blocks.mockResolvedValue({
			items: [block('0001-00001', 'timeout'), block('0001-00003', 'timeout'), block('0001-00004', 'refused')],
			total: 3,
			offset: 0,
			limit: 500
		});
		setup(data);
		await waitFor(() => expect(screen.getByText('timeout')).toBeInTheDocument());
		expect(mocks.blocks).toHaveBeenCalledWith(
			'three-fables',
			1,
			{ status: 'failed', limit: 500 },
			{ toast: false }
		);
		expect(screen.getAllByRole('button', { name: 'Retry' })).toHaveLength(2);
		expect(screen.getByText(/2\s+blocks/)).toBeInTheDocument();
	});
});

describe('RunScreen quality stages', () => {
	it('shows the analysis and the review as they run', async () => {
		setup(project({ latest_job: job() }));
		const source = MockEventSource.last;
		snapshot(source, job());
		await tick();
		expect(screen.queryByRole('heading', { name: 'Quality' })).not.toBeInTheDocument();

		source.emit('stage.started', event('stage.started', { stage: 'analyze' }), 'r-1');
		await tick();
		expect(screen.getByRole('heading', { name: 'Quality' })).toBeInTheDocument();
		expect(screen.getByText(/Analyzing the book/)).toBeInTheDocument();
		source.emit('stage.completed', event('stage.completed', { stage: 'analyze', added: 2 }), 'r-2');
		source.emit('stage.started', event('stage.started', { stage: 'review', llm_pass: true }), 'r-3');
		source.emit('chunk.revised', event('chunk.revised', { block_ids: ['0000-00001'] }), 'r-4');
		await tick();
		expect(screen.getByText('Analysis: 2 new glossary entries.')).toBeInTheDocument();
		expect(screen.getByText('Reviewing the translation (1 block corrected so far)…')).toBeInTheDocument();
		source.emit(
			'stage.completed',
			event('stage.completed', { stage: 'review', llm_pass: true, findings: 3, flagged: 2, revised: 1 }),
			'r-5'
		);
		await tick();
		expect(
			screen.getByText('Checks: 3 findings in 2 blocks; the engine corrected 1 block.')
		).toBeInTheDocument();
	});

	it("lists the book's findings with a link to Review", () => {
		setup(
			project({
				findings: {
					total: 3,
					blocks: 2,
					by_check: { glossary: 2, artifacts: 1 },
					by_severity: { warning: 3 }
				}
			})
		);
		expect(screen.getByText(/3\s+findings to look at: Glossary 2, Stray markup 1\./)).toBeInTheDocument();
		expect(screen.getByRole('link', { name: 'Review them' })).toHaveAttribute(
			'href',
			'/projects/three-fables/review'
		);
	});
});
