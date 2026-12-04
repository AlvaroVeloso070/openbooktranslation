<!--
	Import a book: drop a file on the zone or pick one. The upload starts at once with the chosen
	target language and preset, shows its progress, and calls `onimported` on success. Errors
	are shown as a toast with the server's message.
-->
<script lang="ts">
	import { reportError } from '#lib/api/client.ts';
	import type { ProjectOut } from '#lib/api/types.ts';
	import { importBook } from '#lib/api/upload.ts';
	import { isLanguageTag } from '#lib/languages.ts';
	import { toasts } from '#lib/stores/toasts.svelte.ts';
	import Field from './Field.svelte';
	import LanguageInput from './LanguageInput.svelte';
	import ProgressBar from './ProgressBar.svelte';

	interface Props {
		targetLanguage: string;
		presets: string[];
		onimported: (project: ProjectOut) => void;
		/** Replaceable for tests. */
		upload?: typeof importBook;
	}

	let { targetLanguage = $bindable(), presets, onimported, upload = importBook }: Props = $props();

	const ACCEPT = '.epub,.docx,.pdf,.txt,.md,.markdown';
	let preset = $state('fast');
	let over = $state(false);
	let uploading = $state<{ name: string; fraction: number } | null>(null);
	let input: HTMLInputElement;
	const targetError = $derived(
		targetLanguage && !isLanguageTag(targetLanguage) ? 'Use a language tag such as pt-BR.' : null
	);

	const converting = $derived(uploading !== null && /\.pdf$/i.test(uploading.name));

	function supported(file: File): boolean {
		return /\.(epub|docx|pdf|txt|md|markdown)$/i.test(file.name);
	}

	export async function start(file: File) {
		if (uploading) return;
		if (!supported(file)) {
			toasts.error(
				`“${file.name}” is not a book this tool can read.`,
				'Use an .epub, .docx, .pdf, .txt or .md file.'
			);
			return;
		}
		if (!isLanguageTag(targetLanguage)) {
			toasts.error('Choose the language to translate into first.');
			return;
		}
		uploading = { name: file.name, fraction: 0 };
		try {
			const project = await upload(file, { target_language: targetLanguage, preset }, (fraction) => {
				if (uploading) uploading = { ...uploading, fraction };
			});
			toasts.success(`Imported “${project.title}”.`);
			onimported(project);
		} catch (error) {
			reportError(error);
		} finally {
			uploading = null;
			if (input) input.value = '';
		}
	}

	function ondrop(event: DragEvent) {
		event.preventDefault();
		over = false;
		const file = event.dataTransfer?.files[0];
		if (file) void start(file);
	}

	function onpick() {
		const file = input.files?.[0];
		if (file) void start(file);
	}
</script>

<section class="import panel" aria-labelledby="import-title">
	<div class="import-head">
		<h2 id="import-title">Import a book</h2>
		<p class="muted">
			EPUB, Word (DOCX), PDF, plain text or Markdown. The file is copied into a new project (a PDF is
			converted to EPUB first).
		</p>
	</div>
	<div class="import-options">
		<Field id="import-target" label="Translate into" error={targetError}>
			{#snippet children({ id, describedby, invalid })}
				<LanguageInput {id} bind:value={targetLanguage} {describedby} {invalid} />
			{/snippet}
		</Field>
		<Field id="import-preset" label="Preset" hint="You can change every setting later.">
			{#snippet children({ id, describedby })}
				<select {id} class="select" bind:value={preset} aria-describedby={describedby}>
					{#each presets as name (name)}<option value={name}>{name}</option>{/each}
				</select>
			{/snippet}
		</Field>
	</div>
	<div
		class="zone"
		class:over
		role="group"
		aria-label="Drop zone for a book"
		ondragenter={(e) => {
			e.preventDefault();
			over = true;
		}}
		ondragover={(e) => e.preventDefault()}
		ondragleave={() => (over = false)}
		{ondrop}
	>
		{#if uploading}
			<div class="zone-progress">
				<ProgressBar
					size="lg"
					showLabel
					label="Uploading {uploading.name}"
					done={Math.round(uploading.fraction * 100)}
					total={100}
				/>
				{#if uploading.fraction >= 1}
					<p class="muted">
						{converting ? 'Converting the PDF to EPUB (this can take a few minutes)…' : 'Reading the book…'}
					</p>
				{/if}
			</div>
		{:else}
			<p class="zone-text">Drop a book here, or</p>
			<button class="btn btn-primary" onclick={() => input.click()}>Choose a file</button>
		{/if}
		<input
			bind:this={input}
			type="file"
			accept={ACCEPT}
			class="visually-hidden"
			tabindex="-1"
			aria-label="Book file"
			onchange={onpick}
		/>
	</div>
</section>

<style>
	.import {
		display: grid;
		grid-template-columns: minmax(0, 1fr) minmax(0, 1.25fr);
		gap: 1rem 2rem;
		align-items: start;
	}

	.import-head {
		grid-column: 1 / -1;
	}

	.import-head p {
		margin-top: 0.25rem;
	}

	.import-options {
		display: grid;
		gap: 1rem;
	}

	.zone {
		display: grid;
		place-items: center;
		align-content: center;
		gap: 0.75rem;
		min-height: 9.5rem;
		border: 2px dashed var(--rule-strong);
		border-radius: var(--radius);
		background: var(--leaf-sunk);
		padding: 1.25rem;
		transition:
			border-color 0.15s,
			background 0.15s;
	}

	.zone.over {
		border-color: var(--accent);
		background: var(--accent-wash);
	}

	.zone-text {
		color: var(--ink-soft);
	}

	.zone-progress {
		width: 100%;
		display: grid;
		gap: 0.5rem;
	}
</style>
