<!--
	Renders an EPUB with foliate-js: chapter navigation (from the book's table of contents),
	previous/next page and font size. Book pages are shown in sandboxed blob: frames, where the
	app's Content-Security-Policy blocks any script in the book.
-->
<script lang="ts">
	import {
		createPaginator,
		firstLinearSection,
		flattenToc,
		openEpub,
		type FoliateBook,
		type Paginator
	} from '#lib/foliate.ts';
	import { onDestroy, untrack } from 'svelte';
	import Button from './Button.svelte';

	interface Props {
		/** The EPUB file. */
		file: Blob;
		label: string;
	}

	let { file, label }: Props = $props();

	let host: HTMLDivElement;
	let paginator: Paginator | null = null;
	let book = $state<FoliateBook | null>(null);
	let toc = $state<{ label: string; index: number; href: string; depth: number }[]>([]);
	let sectionIndex = $state(0);
	let chapter = $state('');
	let fontSize = $state(100);
	let error = $state<string | null>(null);
	let loading = $state(true);

	let generation = 0;
	let destroyed = false;

	async function open(blob: Blob) {
		const token = ++generation;
		const stale = () => destroyed || token !== generation;
		loading = true;
		error = null;
		try {
			const opened = await openEpub(blob);
			const element = await createPaginator();
			if (stale()) return;
			teardown();
			element.setAttribute('margin', '32');
			element.setAttribute('max-column-count', '2');
			element.addEventListener('relocate', (event) => {
				const detail = (event as CustomEvent<{ index: number }>).detail;
				sectionIndex = detail.index;
				const entry = [...toc].reverse().find((t) => t.index <= detail.index);
				chapter = entry?.href ?? '';
			});
			element.addEventListener('load', () => applyStyles());
			// `host` is an empty container Svelte never renders into: foliate's element lives there.
			// eslint-disable-next-line svelte/no-dom-manipulating
			host.replaceChildren(element);
			paginator = element;
			book = opened;
			toc = flattenToc(opened);
			element.open(opened);
			await element.goTo({ index: firstLinearSection(opened) });
		} catch (cause) {
			if (!stale()) error = cause instanceof Error ? cause.message : String(cause);
		} finally {
			if (!stale()) loading = false;
		}
	}

	function teardown() {
		const old = paginator;
		paginator = null;
		if (!old) return;
		try {
			old.destroy();
		} catch {
			// a paginator that never rendered has nothing to tear down
		}
		old.remove();
	}

	$effect(() => {
		const blob = file;
		untrack(() => void open(blob));
	});

	onDestroy(() => {
		destroyed = true;
		teardown();
	});

	function applyStyles() {
		paginator?.setStyles(`html { font-size: ${fontSize}% !important; }`);
	}

	function setFont(delta: number) {
		fontSize = Math.max(70, Math.min(200, fontSize + delta));
		applyStyles();
	}

	async function goToChapter(href: string) {
		const target = book?.resolveHref(href);
		if (target && paginator) await paginator.goTo(target);
	}
</script>

<div class="reader" aria-busy={loading}>
	<div class="reader-tools">
		<label class="label" for="reader-chapter">Chapter</label>
		<select
			id="reader-chapter"
			class="select chapter-select"
			value={chapter}
			disabled={toc.length === 0}
			onchange={(event) => goToChapter(event.currentTarget.value)}
		>
			{#if !chapter}<option value="">Beginning</option>{/if}
			{#each toc as item (item.href + item.label)}
				<option value={item.href}>{'  '.repeat(item.depth)}{item.label}</option>
			{/each}
		</select>
		<div class="row">
			<Button size="sm" onclick={() => paginator?.prev()}>Previous page</Button>
			<Button size="sm" onclick={() => paginator?.next()}>Next page</Button>
		</div>
		<div class="row font" role="group" aria-label="Font size">
			<Button size="sm" variant="ghost" onclick={() => setFont(-10)} title="Smaller text">
				A− <span class="visually-hidden">smaller text</span>
			</Button>
			<span class="num" aria-live="polite">{fontSize}%</span>
			<Button size="sm" variant="ghost" onclick={() => setFont(10)} title="Larger text">
				A+ <span class="visually-hidden">larger text</span>
			</Button>
		</div>
	</div>
	{#if error}
		<p class="field-error">This book could not be displayed: {error}</p>
	{/if}
	<div class="reader-page" role="region" aria-label={label} data-section={sectionIndex}>
		<div class="reader-host" bind:this={host}></div>
		{#if loading}<p class="muted loading">Opening the book…</p>{/if}
	</div>
</div>

<style>
	.reader {
		display: grid;
		gap: 0.75rem;
	}

	.reader-tools {
		display: flex;
		align-items: center;
		gap: 0.75rem 1rem;
		flex-wrap: wrap;
	}

	.chapter-select {
		width: auto;
		min-width: 14rem;
		max-width: 24rem;
	}

	.font {
		margin-left: auto;
		gap: 0.25rem;
	}

	.reader-page {
		position: relative;
		height: min(72vh, 46rem);
		min-height: 24rem;
		background: #fff;
		border: 1px solid var(--rule);
		border-radius: var(--radius);
		box-shadow: var(--shadow);
		overflow: hidden;
	}

	.reader-host,
	.reader-host :global(foliate-paginator) {
		display: block;
		width: 100%;
		height: 100%;
	}

	.loading {
		position: absolute;
		inset: 0;
		display: grid;
		place-items: center;
	}
</style>
