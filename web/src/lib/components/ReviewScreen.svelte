<!--
	Review: chapter list with status counts, and a side-by-side table of the chapter's blocks
	(original and translation) with filters, inline editing and per-block retranslation. The
	quality filter shows the blocks with QA findings (one check or any) or the blocks the LLM
	review corrected.

	Blocks load in pages as the table scrolls; rows use `content-visibility: auto`, so the
	browser only lays out and paints the rows on screen.

	Shortcuts: Alt+↓ / Alt+↑ (or j / k on a row) next and previous block, Enter edit,
	Ctrl+Enter save, Esc cancel, Alt+R retranslate.
-->
<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import type { BlockOut, FindingSummary, ProjectOut, TranslationStatus } from '#lib/api/types.ts';
	import { qualityOptions, qualityQuery, type QualityFilter } from '#lib/quality.ts';
	import { tick, untrack } from 'svelte';
	import BlockRow from './BlockRow.svelte';
	import Button from './Button.svelte';
	import Modal from './Modal.svelte';

	interface Props {
		project: ProjectOut;
		refresh: () => Promise<ProjectOut | null>;
		pageSize?: number;
	}

	let { project, refresh, pageSize = 200 }: Props = $props();

	type Filter = 'all' | 'failed' | 'edited' | 'pending';
	const FILTERS: { value: Filter; label: string }[] = [
		{ value: 'all', label: 'All' },
		{ value: 'failed', label: 'Failed' },
		{ value: 'edited', label: 'Edited' },
		{ value: 'pending', label: 'Pending' }
	];

	let docIdx = $state(untrack(() => project.documents.find((d) => d.blocks > 0)?.idx ?? 0));
	let filter = $state<Filter>('all');
	let quality = $state<QualityFilter>('');
	let summary = $state<FindingSummary | null>(null);
	let blocks = $state<BlockOut[]>([]);
	let total = $state(0);
	let loading = $state(false);
	let activeIndex = $state(0);
	let rows = $state<BlockRow[]>([]);
	let sentinel = $state<HTMLElement>();
	let generation = 0;

	let confirmOpen = $state(false);
	let confirmResolve: ((answer: boolean) => void) | null = null;

	const doc = $derived(project.documents.find((d) => d.idx === docIdx));
	const options = $derived(qualityOptions(summary));
	const counts = $derived.by(() => {
		const p = doc?.progress;
		return {
			all: p?.total ?? 0,
			failed: p?.failed ?? 0,
			edited: p?.edited ?? 0,
			pending: (p?.pending ?? 0) + (p?.in_progress ?? 0)
		};
	});

	async function load(reset: boolean) {
		const token = reset ? ++generation : generation;
		if (reset) {
			blocks = [];
			total = 0;
			activeIndex = 0;
		}
		loading = true;
		try {
			const status: TranslationStatus | null = filter === 'all' ? null : filter;
			const page = await api.blocks(project.slug, docIdx, {
				status,
				...qualityQuery(quality),
				offset: blocks.length,
				limit: pageSize
			});
			if (token !== generation) return;
			blocks = [...blocks, ...page.items];
			total = page.total;
		} catch {
			// toast shown by the client
		} finally {
			if (token === generation) loading = false;
		}
	}

	/** The chapter's finding counts, for the quality filter. */
	async function loadSummary() {
		const idx = docIdx;
		try {
			const page = await api.findings(project.slug, { document: idx, limit: 1 }, { toast: false });
			if (idx === docIdx) summary = page.summary;
		} catch {
			summary = null;
		}
	}

	$effect(() => {
		// Reload when the chapter or a filter changes.
		void docIdx;
		void filter;
		void quality;
		untrack(() => void load(true));
	});

	$effect(() => {
		void docIdx;
		untrack(() => void loadSummary());
	});

	// Load the next page when the end of the table scrolls into view.
	$effect(() => {
		const el = sentinel;
		if (!el || typeof IntersectionObserver === 'undefined') return;
		const observer = new IntersectionObserver((entries) => {
			if (entries.some((e) => e.isIntersecting) && !loading && blocks.length < total) {
				void load(false);
			}
		});
		observer.observe(el);
		return () => observer.disconnect();
	});

	function changed(index: number, block: BlockOut) {
		blocks[index] = block;
		void refresh();
		void loadSummary();
	}

	async function move(delta: number) {
		const next = Math.max(0, Math.min(blocks.length - 1, activeIndex + delta));
		activeIndex = next;
		await tick();
		rows[next]?.focus();
		if (next >= blocks.length - 3 && blocks.length < total && !loading) void load(false);
	}

	function onkeydown(event: KeyboardEvent) {
		const target = event.target as HTMLElement;
		const inEditor = target.isContentEditable;
		const inField = inEditor || /^(INPUT|SELECT|TEXTAREA|BUTTON)$/.test(target.tagName);
		if (event.altKey && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
			if (inEditor) return;
			event.preventDefault();
			void move(event.key === 'ArrowDown' ? 1 : -1);
		} else if (
			!inField &&
			!event.altKey &&
			!event.ctrlKey &&
			!event.metaKey &&
			(event.key === 'j' || event.key === 'k')
		) {
			event.preventDefault();
			void move(event.key === 'j' ? 1 : -1);
		} else if (event.altKey && (event.key === 'r' || event.key === 'R' || event.code === 'KeyR')) {
			event.preventDefault();
			void rows[activeIndex]?.retranslate();
		} else if ((event.ctrlKey || event.metaKey) && event.key === 's') {
			event.preventDefault();
			void rows[activeIndex]?.save();
		}
	}

	function confirmOverwrite(): Promise<boolean> {
		confirmOpen = true;
		return new Promise((resolve) => (confirmResolve = resolve));
	}

	function answer(value: boolean) {
		const resolve = confirmResolve;
		confirmResolve = null;
		confirmOpen = false;
		resolve?.(value);
	}

	function chapterLabel(title: string | null, href: string) {
		return title ?? href;
	}
</script>

<div class="review">
	<nav class="chapters panel" aria-label="Chapters">
		<h2>Chapters</h2>
		<ul>
			{#each project.documents as d (d.idx)}
				{@const translated = d.progress.done + d.progress.edited}
				<li>
					<button
						class="chapter"
						aria-current={d.idx === docIdx ? 'true' : undefined}
						onclick={() => (docIdx = d.idx)}
					>
						<span class="chapter-title">{chapterLabel(d.title, d.href)}</span>
						<span class="chapter-counts num">
							{translated}/{d.progress.total}
							{#if d.progress.failed}<span class="count-failed">{d.progress.failed} failed</span>{/if}
							{#if d.progress.edited}<span class="count-edited">{d.progress.edited} edited</span>{/if}
						</span>
					</button>
				</li>
			{/each}
		</ul>
	</nav>

	<section class="blocks" aria-labelledby="review-title">
		<div class="blocks-head">
			<h2 id="review-title" class="chapter-heading">{doc ? chapterLabel(doc.title, doc.href) : ''}</h2>
			<div class="segmented" role="radiogroup" aria-label="Show blocks">
				{#each FILTERS as f (f.value)}
					<label>
						<input type="radio" name="filter" value={f.value} bind:group={filter} />
						{f.label} <span class="num">{counts[f.value]}</span>
					</label>
				{/each}
			</div>
		</div>
		<div class="quality row">
			<label for="quality-filter">Quality</label>
			<select id="quality-filter" class="select" bind:value={quality}>
				{#each options as option (option.value)}
					<option value={option.value}>{option.label}</option>
				{/each}
			</select>
		</div>
		<details class="shortcuts">
			<summary>Keyboard shortcuts</summary>
			<p>
				<kbd>Alt</kbd>+<kbd>↓</kbd> / <kbd>Alt</kbd>+<kbd>↑</kbd> (or <kbd>j</kbd> / <kbd>k</kbd>) next and
				previous block,
				<kbd>Enter</kbd> edit, <kbd>Ctrl</kbd>+<kbd>Enter</kbd> save, <kbd>Esc</kbd> cancel,
				<kbd>Alt</kbd>+<kbd>R</kbd> retranslate.
			</p>
		</details>

		<!-- svelte-ignore a11y_no_static_element_interactions -->
		<div class="table-wrap" {onkeydown}>
			<table class="table review-table">
				<caption class="visually-hidden">Original and translation, block by block</caption>
				<thead>
					<tr>
						<th scope="col" class="col-block">Block</th>
						<th scope="col">Original</th>
						<th scope="col">Translation</th>
					</tr>
				</thead>
				<tbody>
					{#each blocks as block, index (block.id)}
						<BlockRow
							bind:this={rows[index]}
							slug={project.slug}
							{block}
							active={index === activeIndex}
							onactivate={() => (activeIndex = index)}
							onchange={(b) => changed(index, b)}
							{confirmOverwrite}
						/>
					{/each}
				</tbody>
			</table>
			{#if !loading && blocks.length === 0}
				<p class="empty">
					{quality !== ''
						? 'No blocks in this chapter match these filters.'
						: filter === 'all'
							? 'This chapter has nothing to translate.'
							: `No ${filter} blocks in this chapter.`}
				</p>
			{/if}
			<div bind:this={sentinel} class="sentinel">
				{#if loading}<p class="muted">Loading blocks…</p>{:else if blocks.length < total}
					<Button size="sm" onclick={() => load(false)}>Load more ({total - blocks.length} left)</Button>
				{/if}
			</div>
		</div>
	</section>
</div>

<Modal bind:open={confirmOpen} title="Replace your edit?" onclose={() => answer(false)}>
	<p>This block was edited by hand. Translating it again replaces your edit (you can undo it).</p>
	{#snippet actions()}
		<Button onclick={() => answer(false)}>Keep my edit</Button>
		<Button variant="primary" onclick={() => answer(true)}>Translate again</Button>
	{/snippet}
</Modal>

<style>
	.review {
		display: grid;
		grid-template-columns: minmax(10rem, 13rem) minmax(0, 1fr);
		gap: 1.25rem;
		align-items: start;
	}

	.chapters {
		position: sticky;
		top: 4.25rem;
		padding: 1rem 0.5rem;
		max-height: calc(100vh - 5.5rem);
		overflow-y: auto;
	}

	.chapters h2 {
		padding: 0 0.6rem 0.5rem;
	}

	.chapters ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 0.15rem;
	}

	.chapter {
		display: grid;
		gap: 0.15rem;
		width: 100%;
		text-align: left;
		font: inherit;
		color: var(--ink);
		background: none;
		border: 0;
		border-radius: var(--radius);
		padding: 0.45rem 0.6rem;
		cursor: pointer;
	}

	.chapter:hover {
		background: var(--leaf-sunk);
	}

	.chapter[aria-current='true'] {
		background: var(--accent-wash);
		color: var(--accent);
	}

	.chapter-title {
		font-family: var(--font-book);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.chapter-counts {
		font-size: var(--step--1);
		color: var(--ink-soft);
		display: flex;
		gap: 0.5rem;
		flex-wrap: wrap;
	}

	.count-failed {
		color: var(--danger);
	}

	.count-edited {
		color: var(--edited);
	}

	.review-table {
		table-layout: fixed;
		width: 100%;
	}

	.review-table .col-block {
		width: 7.5rem;
	}

	.review-table :global(td) {
		overflow-wrap: break-word;
	}

	.blocks-head {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		align-items: center;
		gap: 1rem;
		margin-bottom: 0.6rem;
	}

	.chapter-heading {
		font-family: var(--font-book);
		font-size: var(--step-2);
		font-weight: 600;
	}

	.quality {
		gap: 0.6rem;
		margin-bottom: 0.6rem;
		font-size: var(--step--1);
	}

	.quality .select {
		width: auto;
		min-width: 16rem;
	}

	.shortcuts {
		margin-bottom: 0.75rem;
		font-size: var(--step--1);
		color: var(--ink-soft);
	}

	.shortcuts summary {
		cursor: pointer;
		width: fit-content;
	}

	.shortcuts p {
		margin-top: 0.4rem;
	}

	.sentinel {
		padding: 1rem 0;
		display: flex;
		justify-content: center;
	}
</style>
