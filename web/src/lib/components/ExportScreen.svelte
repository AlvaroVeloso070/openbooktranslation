<!--
	Export: pick a format, build the translated book, download it, and read the report
	(untranslated, failed and edited counts; blocks whose markup could not be kept).
-->
<script lang="ts">
	import { api } from '#lib/api/client.ts';
	import type { ExportFileOut, ExportOut, OutputFormat, ProjectOut } from '#lib/api/types.ts';
	import { formatBytes, formatDateTime, formatLabel, formatNumber } from '#lib/format.ts';
	import { toasts } from '#lib/stores/toasts.svelte.ts';
	import { onMount, untrack } from 'svelte';
	import Banner from './Banner.svelte';
	import Button from './Button.svelte';

	interface Props {
		project: ProjectOut;
	}

	let { project }: Props = $props();

	let format = $state<OutputFormat>(untrack(() => project.output_formats[0] ?? 'epub'));
	let building = $state(false);
	let report = $state<ExportOut | null>(null);
	let files = $state<ExportFileOut[]>([]);

	const remaining = $derived(
		project.progress.pending + project.progress.in_progress + project.progress.failed
	);
	const download = (file: ExportFileOut) => `${file.url}?download=1`;

	async function loadFiles() {
		try {
			files = await api.exports(project.slug, { toast: false });
		} catch {
			files = [];
		}
	}

	onMount(() => void loadFiles());

	async function build() {
		building = true;
		try {
			report = await api.buildExport(project.slug, format);
			toasts.success(`Built ${report.name}.`);
			await loadFiles();
		} catch {
			// toast shown
		} finally {
			building = false;
		}
	}
</script>

<div class="export">
	{#if remaining > 0}
		<Banner tone="info" title="Some blocks are not translated yet">
			<p>
				{formatNumber(remaining)} of {formatNumber(project.progress.total)} blocks will keep the original text.
				You can export now and again later.
			</p>
		</Banner>
	{/if}

	<section class="panel build" aria-labelledby="export-build">
		<h2 id="export-build">Build the translated book</h2>
		<div class="row build-row">
			<div class="field">
				<label for="export-format">Format</label>
				<select id="export-format" class="select" bind:value={format}>
					{#each project.output_formats as f (f)}<option value={f}>{formatLabel(f)}</option>{/each}
				</select>
			</div>
			<Button variant="primary" busy={building} onclick={build}>Build export</Button>
		</div>
		{#if format === 'bilingual-epub'}
			<p class="muted small">
				Each paragraph of the original is followed by its translation. Choose how headings look in Configure.
			</p>
		{/if}
	</section>

	{#if report}
		<section class="panel report" aria-labelledby="export-report" aria-live="polite">
			<div class="report-head">
				<h2 id="export-report">{report.name}</h2>
				<a class="btn btn-primary" href={download(report)} download={report.name}>Download</a>
			</div>
			<dl class="counts">
				<div>
					<dt>Blocks</dt>
					<dd class="figure">{formatNumber(report.total)}</dd>
				</div>
				<div>
					<dt>Translated</dt>
					<dd class="figure">{formatNumber(report.translated)}</dd>
				</div>
				<div>
					<dt>Edited by you</dt>
					<dd class="figure">{formatNumber(report.edited)}</dd>
				</div>
				<div>
					<dt>Untranslated</dt>
					<dd class="figure">{formatNumber(report.untranslated)}</dd>
				</div>
				<div>
					<dt>Failed</dt>
					<dd class="figure">{formatNumber(report.failed)}</dd>
				</div>
			</dl>
			<p class="muted small">
				{formatBytes(report.size)}. Untranslated and failed blocks keep the original text.
			</p>
			{#if report.invalid.length > 0}
				<p class="field-error">
					{report.invalid.length} blocks broke the formatting and kept the original text:
					{report.invalid.slice(0, 12).join(', ')}{report.invalid.length > 12 ? ', …' : ''}. Fix them in
					Review.
				</p>
			{/if}
		</section>
	{/if}

	<section class="section" aria-labelledby="export-files">
		<h2 id="export-files">Exported files</h2>
		{#if files.length === 0}
			<p class="empty">No exports yet.</p>
		{:else}
			<table class="table">
				<thead>
					<tr>
						<th scope="col">File</th><th scope="col">Built</th><th scope="col">Size</th><th scope="col">
							<span class="visually-hidden">Download</span>
						</th>
					</tr>
				</thead>
				<tbody>
					{#each files as file (file.name)}
						<tr>
							<td>{file.name}</td>
							<td>{formatDateTime(file.modified_at)}</td>
							<td class="num">{formatBytes(file.size)}</td>
							<td>
								<a href={download(file)} download={file.name}>
									Download <span class="visually-hidden">{file.name}</span>
								</a>
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		{/if}
	</section>
</div>

<style>
	.export {
		display: grid;
		gap: 1.25rem;
	}

	.build {
		display: grid;
		gap: 1rem;
	}

	.build-row {
		align-items: flex-end;
	}

	.build-row .select {
		width: 12rem;
	}

	.report {
		display: grid;
		gap: 1rem;
	}

	.report-head {
		display: flex;
		justify-content: space-between;
		align-items: center;
		gap: 1rem;
	}

	.report-head h2 {
		font-family: var(--font-book);
		font-weight: 600;
		word-break: break-all;
	}

	.counts {
		display: grid;
		grid-template-columns: repeat(5, minmax(0, 1fr));
		gap: 1rem;
		margin: 0;
	}

	.counts dt {
		font-size: var(--step--1);
		color: var(--ink-soft);
	}

	.counts dd {
		margin: 0;
		font-size: var(--step-2);
		font-weight: 650;
	}

	.small {
		font-size: var(--step--1);
	}
</style>
