<!--
	Preview: read the original book or the latest export in the browser (foliate-js for EPUB,
	plain text for TXT and Markdown). Without an export, it offers to build one. A Word (DOCX)
	original cannot be shown here: it is offered as a download, and its preview is an EPUB export.
-->
<script lang="ts">
	import { api, sourceUrl } from '#lib/api/client.ts';
	import type { ExportFileOut, OutputFormat, ProjectOut } from '#lib/api/types.ts';
	import { formatDateTime } from '#lib/format.ts';
	import { toasts } from '#lib/stores/toasts.svelte.ts';
	import { onMount, untrack } from 'svelte';
	import BookReader from './BookReader.svelte';
	import Button from './Button.svelte';

	interface Props {
		project: ProjectOut;
	}

	let { project }: Props = $props();

	type Version = 'original' | 'export';
	let version = $state<Version>('original');
	let latest = $state<ExportFileOut | null>(null);
	let exportsLoaded = $state(false);
	let building = $state(false);
	let file = $state<Blob | null>(null);
	let text = $state<string | null>(null);
	let error = $state<string | null>(null);

	type Kind = 'epub' | 'text' | null;

	/** How the browser shows a file of this name: foliate-js, plain text, or not at all. */
	function kindOf(name: string): Kind {
		if (/\.epub$/i.test(name)) return 'epub';
		if (/\.(txt|md|markdown)$/i.test(name)) return 'text';
		return null;
	}

	const sourceKind = $derived(kindOf(`.${project.source_format}`));
	// The export to preview: the book's own format when it can be shown, else an EPUB (DOCX).
	const exportExtension = $derived(sourceKind ? `.${project.source_format}` : '.epub');
	const exportFormat = $derived<OutputFormat | null>(sourceKind ? null : 'epub');

	async function loadExports() {
		try {
			const files = await api.exports(project.slug, { toast: false });
			latest = files.find((f) => f.name.endsWith(exportExtension)) ?? null;
		} catch {
			latest = null;
		}
		exportsLoaded = true;
	}

	async function fetchBook(url: string, as: Kind) {
		error = null;
		file = null;
		text = null;
		if (as === null) return;
		try {
			const response = await fetch(url);
			if (!response.ok) throw new Error(`HTTP ${response.status}`);
			const blob = await response.blob();
			if (as === 'epub') file = blob;
			else text = await blob.text();
		} catch (cause) {
			error = `Could not load the book (${cause instanceof Error ? cause.message : cause}).`;
		}
	}

	$effect(() => {
		const v = version;
		const target = latest;
		untrack(() => {
			if (v === 'original') void fetchBook(sourceUrl(project.slug), sourceKind);
			else if (target) void fetchBook(target.url, kindOf(target.name));
			else {
				file = null;
				text = null;
			}
		});
	});

	onMount(() => void loadExports());

	async function build() {
		building = true;
		try {
			const report = await api.buildExport(project.slug, exportFormat);
			toasts.success(`Built ${report.name}.`);
			await loadExports();
			version = 'export';
		} catch {
			// toast shown
		} finally {
			building = false;
		}
	}
</script>

<div class="preview">
	<div class="preview-head">
		<div class="segmented" role="radiogroup" aria-label="Version to show">
			<label><input type="radio" name="version" value="original" bind:group={version} /> Original</label>
			<label><input type="radio" name="version" value="export" bind:group={version} /> Latest export</label>
		</div>
		{#if version === 'export' && latest}
			<p class="muted small">
				{latest.name}, built {formatDateTime(latest.modified_at)}.
				<button class="linklike" onclick={build} disabled={building}>Build a fresh export</button>
			</p>
		{/if}
	</div>

	{#if version === 'export' && exportsLoaded && !latest}
		<div class="empty">
			<p>There is no export yet. Build one to read the translated book.</p>
			<div style="margin-top: 1rem">
				<Button variant="primary" busy={building} onclick={build}>Build an export</Button>
			</div>
		</div>
	{:else if error}
		<p class="field-error">{error}</p>
	{:else if version === 'original' && sourceKind === null}
		<div class="empty">
			<p>
				The original {project.source_format.toUpperCase()} file cannot be shown in the browser.
				<a href={sourceUrl(project.slug)} download={project.original_filename}>Download it</a>, or read the
				latest export.
			</p>
		</div>
	{:else if file}
		<BookReader {file} label={version === 'original' ? 'Original book' : 'Translated book'} />
	{:else if text !== null}
		<!-- svelte-ignore a11y_no_noninteractive_tabindex (a scrollable region must be focusable) -->
		<div
			class="text-book panel book-text"
			role="region"
			aria-label={version === 'original' ? 'Original book' : 'Translated book'}
			tabindex="0"
		>
			{text}
		</div>
	{:else}
		<p class="muted">Loading the book…</p>
	{/if}
</div>

<style>
	.preview {
		display: grid;
		gap: 1rem;
	}

	.preview-head {
		display: flex;
		align-items: center;
		gap: 1rem;
		flex-wrap: wrap;
	}

	.small {
		font-size: var(--step--1);
	}

	.linklike {
		border: 0;
		background: none;
		padding: 0;
		font: inherit;
		color: var(--accent);
		text-decoration: underline;
		cursor: pointer;
	}

	.text-book {
		white-space: pre-wrap;
		max-height: 72vh;
		overflow: auto;
		max-width: 75ch;
	}
</style>
