<!--
	Run: start, pause, resume and cancel the translation; live progress from the job's event
	stream; rate-limit and sign-in banners; the quality stages (analysis, checks, review); token
	usage; failed chunks with Retry.

	Pause and cancel answer with the job as it was before the change, so the screen waits for
	`job.paused` / `job.cancelled` on the stream before it enables the controls again.
-->
<script lang="ts">
	import { ApiError, api } from '#lib/api/client.ts';
	import type { BlockOut, JobEvent, ProjectOut } from '#lib/api/types.ts';
	import { blockDocument, formatDateTime, formatNumber } from '#lib/format.ts';
	import { CHECK_LABELS, stageText } from '#lib/quality.ts';
	import { loadAutoResume, percent, runControls, saveAutoResume, type PendingAction } from '#lib/run.ts';
	import { app } from '#lib/stores/app.svelte.ts';
	import { JobStream, type FailedChunk } from '#lib/stores/jobStream.svelte.ts';
	import { toasts } from '#lib/stores/toasts.svelte.ts';
	import { onDestroy, onMount } from 'svelte';
	import Banner from './Banner.svelte';
	import Button from './Button.svelte';
	import CodeText from './CodeText.svelte';
	import ProgressBar from './ProgressBar.svelte';
	import RateLimitBanner from './RateLimitBanner.svelte';
	import StatusBadge from './StatusBadge.svelte';

	interface Props {
		project: ProjectOut;
		/** Re-reads the project (progress per chapter, usage); returns the new data. */
		refresh: () => Promise<ProjectOut | null>;
		/** EventSource implementation (tests pass a mock). */
		EventSourceImpl?: typeof EventSource;
		reconnectDelay?: (attempt: number) => number;
	}

	let { project, refresh, EventSourceImpl, reconnectDelay }: Props = $props();

	let stream = $state<JobStream | null>(null);
	let pending = $state<PendingAction>(null);
	let autoResume = $state(false);
	let storedFailures = $state<FailedChunk[]>([]);
	let retrying = $state<Record<string, boolean>>({});
	let refreshTimer: ReturnType<typeof setTimeout> | null = null;

	const job = $derived(stream?.job ?? project.latest_job);
	const status = $derived(job?.status ?? null);
	const running = $derived(stream ? stream.running : false);
	const progress = $derived(
		stream?.progress ?? {
			done: project.progress.done + project.progress.edited,
			failed: project.progress.failed,
			pending: project.progress.pending + project.progress.in_progress,
			total: project.progress.total
		}
	);
	const remaining = $derived(
		project.progress.pending + project.progress.failed + project.progress.in_progress
	);
	const controls = $derived(runControls({ status, running, remaining, pending }));
	const pause = $derived(stream?.pause ?? null);
	const engine = $derived(app.engine(project.engine.id));
	const failures = $derived(mergeFailures(stream?.failedChunks ?? [], storedFailures));
	const busyJob = $derived(status === 'running');
	const stages = $derived(
		(['analyze', 'review'] as const).flatMap((name) => {
			const state = stream?.stages[name];
			return state ? [{ name, text: stageText(name, state.status, state.data, stream?.revised ?? 0) }] : [];
		})
	);
	const findingChecks = $derived(
		Object.entries(project.findings.by_check).filter(([, count]) => count > 0) as [
			keyof typeof CHECK_LABELS,
			number
		][]
	);

	function connect(jobId: number) {
		stream?.close();
		const next = new JobStream(project.slug, jobId, {
			EventSource: EventSourceImpl,
			reconnectDelay,
			onEvent
		});
		stream = next;
		next.connect();
	}

	function onEvent(event: JobEvent) {
		if (event.type === 'job.paused' && (pending === 'pause' || pending === 'resume')) pending = null;
		if (event.type === 'job.cancelled' || event.type === 'job.completed' || event.type === 'job.failed') {
			pending = null;
			scheduleRefresh(0);
			if (event.type === 'job.completed') toasts.success('Translation run finished.');
			return;
		}
		scheduleRefresh(event.type === 'job.paused' ? 0 : 800);
	}

	function scheduleRefresh(delay: number) {
		if (refreshTimer !== null) {
			if (delay > 0) return;
			clearTimeout(refreshTimer);
		}
		refreshTimer = setTimeout(() => {
			refreshTimer = null;
			void refresh().then(() => loadStoredFailures());
		}, delay);
	}

	/** Failed blocks that are already stored (from earlier runs), grouped by error message. */
	async function loadStoredFailures() {
		const documents = project.documents.filter((d) => d.progress.failed > 0);
		const blocks: BlockOut[] = [];
		for (const doc of documents) {
			try {
				const page = await api.blocks(
					project.slug,
					doc.idx,
					{ status: 'failed', limit: 500 },
					{ toast: false }
				);
				blocks.push(...page.items);
			} catch {
				// The list is a convenience; the counts above stay right.
			}
		}
		// A local, non-reactive grouping: only the resulting array is state.
		// eslint-disable-next-line svelte/prefer-svelte-reactivity
		const groups = new Map<string, FailedChunk>();
		for (const block of blocks) {
			const key = `${block.document_idx}:${block.error ?? ''}`;
			const group = groups.get(key) ?? {
				blockIds: [],
				error: block.error ?? 'Translation failed.',
				kind: 'stored'
			};
			group.blockIds.push(block.id);
			groups.set(key, group);
		}
		storedFailures = [...groups.values()];
	}

	function mergeFailures(live: FailedChunk[], stored: FailedChunk[]): FailedChunk[] {
		const seen = new Set(stored.flatMap((f) => f.blockIds));
		const fresh = live
			.map((f) => ({ ...f, blockIds: f.blockIds.filter((id) => !seen.has(id)) }))
			.filter((f) => f.blockIds.length > 0);
		return [...stored, ...fresh];
	}

	onMount(() => {
		autoResume = loadAutoResume(project.slug);
		if (project.latest_job) connect(project.latest_job.id);
		void loadStoredFailures();
	});

	onDestroy(() => {
		stream?.close();
		if (refreshTimer !== null) clearTimeout(refreshTimer);
	});

	async function act(action: Exclude<PendingAction, null>, run: () => Promise<unknown>) {
		pending = action;
		try {
			await run();
		} catch (error) {
			pending = null;
			if (
				error instanceof ApiError &&
				(error.code === 'job_not_running' || error.code === 'job_not_paused')
			) {
				// The job changed meanwhile: the stream (or a reload) brings the real state.
				await refresh();
			}
		}
	}

	export function start() {
		return act('start', async () => {
			const created = await api.startJob(project.slug);
			connect(created.id);
			pending = null;
			toasts.info('Translation started.');
		});
	}

	export function pauseJob() {
		if (!job) return;
		const id = job.id;
		return act('pause', () => api.pauseJob(project.slug, id));
	}

	export function resume() {
		if (!job || status !== 'paused') return;
		const id = job.id;
		return act('resume', async () => {
			const resumed = await api.resumeJob(project.slug, id);
			if (!stream || stream.closed) connect(resumed.id);
			else stream.job = resumed;
			if (stream) stream.running = true;
			pending = null;
		});
	}

	export function cancel() {
		if (!job) return;
		const id = job.id;
		return act('cancel', () => api.cancelJob(project.slug, id));
	}

	function setAutoResume(on: boolean) {
		autoResume = on;
		saveAutoResume(project.slug, on);
	}

	async function retry(chunk: FailedChunk) {
		const key = chunk.blockIds.join(',');
		retrying = { ...retrying, [key]: true };
		let ok = 0;
		for (const id of chunk.blockIds) {
			try {
				await api.retranslate(project.slug, id, false);
				ok += 1;
			} catch {
				break;
			}
		}
		retrying = { ...retrying, [key]: false };
		if (ok > 0) toasts.success(`Translated ${ok} of ${chunk.blockIds.length} blocks again.`);
		if (stream) stream.failedChunks = stream.failedChunks.filter((f) => f !== chunk);
		await refresh();
		await loadStoredFailures();
	}

	const usage = $derived(project.usage);
	const chapterTitle = (idx: number) =>
		project.documents.find((d) => d.idx === idx)?.title ?? `Part ${idx + 1}`;
	const overall = $derived(percent(progress.done, progress.total));
</script>

<div class="run">
	<section class="panel controls" aria-labelledby="run-status">
		<div class="controls-head">
			<div>
				<h2 id="run-status" class="row">
					Translation
					{#if job}<StatusBadge status={job.status} />{:else}<span class="badge badge-neutral">
							Not started
						</span>{/if}
				</h2>
				<p class="muted small">
					{#if job}
						Run {job.id}, started {formatDateTime(job.started_at)}{#if job.finished_at}, ended {formatDateTime(
								job.finished_at
							)}{/if}.
					{:else}
						Nothing has been translated yet.
					{/if}
					{#if stream && !stream.closed && !stream.connected}<span role="status">
							Reconnecting to the live updates…
						</span>{/if}
				</p>
			</div>
			<div class="row">
				{#if status === 'paused'}
					<Button variant="primary" disabled={!controls.resume} busy={pending === 'resume'} onclick={resume}>
						Resume
					</Button>
				{:else}
					<Button variant="primary" disabled={!controls.start} busy={pending === 'start'} onclick={start}>
						{job ? 'Start a new run' : 'Start translating'}
					</Button>
				{/if}
				<Button disabled={!controls.pause} busy={pending === 'pause'} onclick={pauseJob}>Pause</Button>
				<Button variant="danger" disabled={!controls.cancel} busy={pending === 'cancel'} onclick={cancel}>
					Cancel
				</Button>
			</div>
		</div>

		<ProgressBar
			size="lg"
			showLabel
			label="{formatNumber(progress.done)} of {formatNumber(progress.total)} blocks translated"
			done={progress.done}
			failed={progress.failed}
			total={progress.total}
		/>
		<p class="sr-progress visually-hidden" aria-live="polite">
			{overall === 100 ? 'All blocks are translated.' : ''}
		</p>
		{#if app.override}
			<p class="muted small">
				Demo mode: this server runs every job on the fake engine, which prefixes the original text with the
				target language.
			</p>
		{/if}
	</section>

	{#if status === 'paused' && pause?.reason === 'rate_limited'}
		<RateLimitBanner
			resumeAfter={pause.resumeAfter}
			message={pause.message}
			{autoResume}
			busy={pending === 'resume'}
			onresume={resume}
			onautoresume={setAutoResume}
		/>
	{:else if status === 'paused' && pause?.reason === 'auth_required'}
		<Banner tone="warn" title="Paused: the engine needs you to sign in">
			<p>{pause.message ?? 'The engine is signed out.'}</p>
			<p class="hint">
				<CodeText text={pause.hint ?? engine?.setup_hint ?? 'Sign in to the engine, then resume.'} />
			</p>
			{#snippet actions()}
				<Button variant="primary" busy={pending === 'resume'} onclick={resume}>Resume</Button>
			{/snippet}
		</Banner>
	{:else if status === 'paused'}
		<Banner tone="info" title="Paused">
			<p>Nothing is sent to the engine until you resume. Settings you change now apply when you resume.</p>
		</Banner>
	{:else if status === 'failed'}
		<Banner tone="danger" title="The run stopped because of an error">
			<p>{job?.reason ?? 'Unknown error.'} Start a new run to continue where it stopped.</p>
		</Banner>
	{:else if status === 'interrupted'}
		<Banner tone="info" title="The last run was interrupted">
			<p>The server stopped while it was running. Start a new run to continue where it stopped.</p>
		</Banner>
	{:else if status === 'completed' && remaining === 0 && progress.total > 0}
		<Banner tone="ok" title="Every block is translated">
			<p>Review the translation side by side, or export the book.</p>
			{#snippet actions()}
				<a class="btn btn-secondary" href="/projects/{project.slug}/review">Review</a>
				<a class="btn btn-primary" href="/projects/{project.slug}/export">Export</a>
			{/snippet}
		</Banner>
	{/if}

	<div class="cols">
		<section class="panel" aria-labelledby="run-chapters">
			<h2 id="run-chapters">Chapters</h2>
			<ul class="chapters">
				{#each project.documents as doc (doc.idx)}
					{@const done = doc.progress.done + doc.progress.edited}
					<li>
						<span class="chapter-title" title={doc.href}>{doc.title ?? doc.href}</span>
						<ProgressBar
							label="{doc.title ?? doc.href}: {done} of {doc.blocks} blocks"
							{done}
							failed={doc.progress.failed}
							total={doc.progress.total}
						/>
						<span class="num muted small">{done}/{doc.progress.total}</span>
					</li>
				{/each}
			</ul>
		</section>

		<div class="side">
			<section class="panel" aria-labelledby="run-usage">
				<h2 id="run-usage">Usage</h2>
				<dl class="usage">
					<div>
						<dt>Requests</dt>
						<dd class="figure">{formatNumber(usage.calls)}</dd>
					</div>
					<div>
						<dt>Input tokens</dt>
						<dd class="figure">{formatNumber(usage.input_tokens)}</dd>
					</div>
					<div>
						<dt>Output tokens</dt>
						<dd class="figure">{formatNumber(usage.output_tokens)}</dd>
					</div>
					<div>
						<dt>Cache reads</dt>
						<dd class="figure">{formatNumber(usage.cache_read_tokens)}</dd>
					</div>
					{#if usage.cost_usd != null}
						<div>
							<dt>Cost</dt>
							<dd class="figure">${usage.cost_usd.toFixed(2)}</dd>
						</div>
					{/if}
				</dl>
				{#if project.engine}
					<p class="muted small">
						Engine: {engine?.display_name ?? project.engine.id}, model {project.engine.model}.
					</p>
				{/if}
			</section>

			{#if stages.length > 0 || project.findings.total > 0}
				<section class="panel" aria-labelledby="run-quality">
					<h2 id="run-quality">Quality</h2>
					{#each stages as stage (stage.name)}
						<p class="small" role="status">{stage.text}</p>
					{/each}
					{#if project.findings.total > 0}
						<p class="small">
							{project.findings.total}
							{project.findings.total === 1 ? 'finding' : 'findings'} to look at:
							{findingChecks.map(([check, count]) => `${CHECK_LABELS[check]} ${count}`).join(', ')}.
							<a href="/projects/{project.slug}/review">Review them</a>
						</p>
					{/if}
				</section>
			{/if}

			<section class="panel" aria-labelledby="run-failed">
				<h2 id="run-failed">Failed chunks</h2>
				{#if failures.length === 0}
					<p class="muted small">None. Chunks the engine cannot translate show up here.</p>
				{:else}
					{#if busyJob}<p class="muted small">Retry is available when no run is active.</p>{/if}
					<ul class="failures">
						{#each failures as failure (failure.blockIds.join(','))}
							{@const key = failure.blockIds.join(',')}
							<li>
								<div>
									<p class="small">
										<strong>{chapterTitle(blockDocument(failure.blockIds[0]))}</strong>,
										{failure.blockIds.length}
										{failure.blockIds.length === 1 ? 'block' : 'blocks'}
									</p>
									<p class="muted small">{failure.error}</p>
								</div>
								<Button size="sm" busy={!!retrying[key]} disabled={busyJob} onclick={() => retry(failure)}>
									Retry
								</Button>
							</li>
						{/each}
					</ul>
				{/if}
			</section>
		</div>
	</div>
</div>

<style>
	.run {
		display: grid;
		gap: 1.25rem;
	}

	.controls {
		display: grid;
		gap: 1.25rem;
	}

	.controls-head {
		display: flex;
		justify-content: space-between;
		align-items: flex-start;
		gap: 1rem;
	}

	.small {
		font-size: var(--step--1);
	}

	.hint {
		margin-top: 0.35rem;
	}

	.cols {
		display: grid;
		grid-template-columns: minmax(0, 1.6fr) minmax(16rem, 1fr);
		gap: 1.25rem;
		align-items: start;
	}

	.side {
		display: grid;
		gap: 1.25rem;
	}

	.chapters {
		list-style: none;
		margin: 0.75rem 0 0;
		padding: 0;
		display: grid;
		gap: 0.7rem;
	}

	.chapters li {
		display: grid;
		grid-template-columns: minmax(0, 13rem) minmax(0, 1fr) 3.5rem;
		gap: 1rem;
		align-items: center;
	}

	.chapter-title {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font-family: var(--font-book);
	}

	.usage {
		margin: 0.75rem 0;
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: 0.75rem 1rem;
	}

	.usage dt {
		font-size: var(--step--1);
		color: var(--ink-soft);
	}

	.usage dd {
		margin: 0;
		font-size: var(--step-1);
		font-weight: 650;
	}

	.failures {
		list-style: none;
		margin: 0.75rem 0 0;
		padding: 0;
		display: grid;
		gap: 0.75rem;
	}

	.failures li {
		display: flex;
		justify-content: space-between;
		gap: 0.75rem;
		align-items: flex-start;
		padding-bottom: 0.75rem;
		border-bottom: 1px solid var(--rule);
	}

	.failures li:last-child {
		border-bottom: 0;
		padding-bottom: 0;
	}
</style>
