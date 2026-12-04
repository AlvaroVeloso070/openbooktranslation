import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { JobEvent } from '#lib/api/types.ts';
import { job } from '#lib/testing/fixtures.ts';
import { asEventSource, MockEventSource } from '#lib/testing/mockEventSource.ts';
import { JobStream } from './jobStream.svelte.ts';

const progress = { done: 1, failed: 0, pending: 9, total: 10 };

function event(type: JobEvent['type'], data: Record<string, unknown> = {}, seq = 1): JobEvent {
	return { seq, type, project: 'book', job_id: 1, at: '2026-12-04T10:00:00Z', data };
}

function stream(onEvent?: (e: JobEvent) => void) {
	const s = new JobStream('book', 1, {
		EventSource: asEventSource(MockEventSource),
		reconnectDelay: () => 1000,
		onEvent
	});
	s.connect();
	return s;
}

beforeEach(() => {
	MockEventSource.reset();
	vi.useFakeTimers();
});

afterEach(() => {
	vi.useRealTimers();
});

describe('JobStream', () => {
	it('starts from the snapshot', () => {
		const s = stream();
		expect(MockEventSource.last.url).toBe('/api/projects/book/jobs/1/events');
		MockEventSource.last.open();
		MockEventSource.last.emit('snapshot', { project: 'book', job: job(), progress, running: true });
		expect(s.connected).toBe(true);
		expect(s.status).toBe('running');
		expect(s.running).toBe(true);
		expect(s.progress).toEqual(progress);
	});

	it('applies events: progress, failed chunks, pause and resume', () => {
		const seen: string[] = [];
		const s = stream((e) => seen.push(e.type));
		const source = MockEventSource.last;
		source.emit('snapshot', { project: 'book', job: job(), progress, running: true });
		source.emit(
			'job.progress',
			event('job.progress', { done: 5, failed: 1, pending: 4, total: 10 }),
			'run-2'
		);
		expect(s.progress).toEqual({ done: 5, failed: 1, pending: 4, total: 10 });
		source.emit(
			'chunk.failed',
			event('chunk.failed', { block_ids: ['0001-00001'], error: 'refused', kind: 'ContentRefused' }),
			'run-3'
		);
		expect(s.failedChunks).toEqual([{ blockIds: ['0001-00001'], error: 'refused', kind: 'ContentRefused' }]);

		source.emit(
			'job.paused',
			event('job.paused', {
				reason: 'rate_limited',
				resume_after: '2026-12-04T11:00:00Z',
				message: 'limit',
				...progress
			}),
			'run-4'
		);
		expect(s.status).toBe('paused');
		expect(s.running).toBe(false);
		expect(s.pause).toEqual({
			reason: 'rate_limited',
			resumeAfter: '2026-12-04T11:00:00Z',
			message: 'limit',
			hint: null
		});
		expect(s.job?.resume_after).toBe('2026-12-04T11:00:00Z');
		expect(s.closed).toBe(false);

		source.emit('job.resumed', event('job.resumed', {}), 'run-5');
		expect(s.status).toBe('running');
		expect(s.pause).toBeNull();
		expect(seen).toEqual(['job.progress', 'chunk.failed', 'job.paused', 'job.resumed']);
		expect(s.lastEventId).toBe('run-5');
	});

	it('reconnects with ?last_event_id= after a dropped connection', () => {
		const s = stream();
		const first = MockEventSource.last;
		first.emit('snapshot', { project: 'book', job: job(), progress, running: true });
		first.emit('job.progress', event('job.progress', progress, 7), 'ab12-7');
		first.fail();
		expect(first.readyState).toBe(MockEventSource.CLOSED);
		expect(s.connected).toBe(false);
		expect(MockEventSource.instances).toHaveLength(1);

		vi.advanceTimersByTime(1000);
		expect(MockEventSource.instances).toHaveLength(2);
		expect(MockEventSource.last.url).toBe('/api/projects/book/jobs/1/events?last_event_id=ab12-7');
		expect(s.reconnects).toBe(1);

		// Events the server replays are applied as usual.
		MockEventSource.last.emit(
			'job.progress',
			event('job.progress', { ...progress, done: 8, pending: 2 }, 8),
			'ab12-8'
		);
		expect(s.progress?.done).toBe(8);
	});

	it('closes for good after a terminal event and never reconnects', () => {
		const s = stream();
		const source = MockEventSource.last;
		source.emit('snapshot', { project: 'book', job: job(), progress, running: true });
		source.emit(
			'job.completed',
			event('job.completed', { done: 10, failed: 0, pending: 0, total: 10 }),
			'r-9'
		);
		expect(s.status).toBe('completed');
		expect(s.closed).toBe(true);
		expect(s.running).toBe(false);
		expect(source.readyState).toBe(MockEventSource.CLOSED);
		source.fail();
		vi.advanceTimersByTime(60_000);
		expect(MockEventSource.instances).toHaveLength(1);
	});

	it('closes when the snapshot already shows a finished job', () => {
		const s = stream();
		MockEventSource.last.emit('snapshot', {
			project: 'book',
			job: job({ status: 'cancelled' }),
			progress,
			running: false
		});
		expect(s.closed).toBe(true);
	});

	it('records the failure reason of job.failed', () => {
		const s = stream();
		MockEventSource.last.emit('snapshot', { project: 'book', job: job(), progress, running: true });
		MockEventSource.last.emit('job.failed', event('job.failed', { error: 'boom', ...progress }), 'r-2');
		expect(s.status).toBe('failed');
		expect(s.job?.reason).toBe('boom');
	});

	it('takes the pause details of a paused job from the snapshot', () => {
		const s = stream();
		MockEventSource.last.emit('snapshot', {
			project: 'book',
			job: job({ status: 'paused', reason: 'auth_required' }),
			progress,
			running: false
		});
		expect(s.pause?.reason).toBe('auth_required');
		expect(s.closed).toBe(false);
	});

	it('close() stops a pending reconnect', () => {
		const s = stream();
		MockEventSource.last.fail();
		s.close();
		vi.advanceTimersByTime(10_000);
		expect(MockEventSource.instances).toHaveLength(1);
	});
});
