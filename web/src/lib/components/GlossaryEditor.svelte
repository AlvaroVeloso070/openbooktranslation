<!--
	Glossary table editor: add, remove and edit terms inline; import and export CSV
	(`term,translation,note`). Imported terms replace existing ones with the same term. Entries
	the analysis proposed are marked, so they are easy to review.
-->
<script lang="ts">
	import type { GlossaryEntry } from '#lib/api/types.ts';
	import { CsvError, csvToGlossary, glossaryToCsv } from '#lib/csv.ts';
	import { toasts } from '#lib/stores/toasts.svelte.ts';
	import { tick } from 'svelte';

	interface Props {
		entries: GlossaryEntry[];
		/** Errors by `glossary.<row>.<column>`. */
		errors?: Record<string, string>;
		filename?: string;
	}

	let { entries = $bindable(), errors = {}, filename = 'glossary.csv' }: Props = $props();
	let fileInput: HTMLInputElement;
	let table = $state<HTMLTableElement>();

	async function add() {
		entries.push({ term: '', translation: '', note: '', kind: null, source: 'user' });
		await tick();
		table?.querySelector<HTMLInputElement>(`#glossary-${entries.length - 1}-term`)?.focus();
	}

	function remove(index: number) {
		entries.splice(index, 1);
	}

	/** Merge imported entries: same term (case-insensitive) replaces, new terms are appended. */
	export function merge(imported: GlossaryEntry[]): { added: number; replaced: number } {
		let added = 0;
		let replaced = 0;
		for (const entry of imported) {
			const index = entries.findIndex((e) => e.term.trim().toLowerCase() === entry.term.toLowerCase());
			if (index >= 0) {
				entries[index] = entry;
				replaced += 1;
			} else {
				entries.push(entry);
				added += 1;
			}
		}
		return { added, replaced };
	}

	export async function importFile(file: File) {
		try {
			const imported = csvToGlossary(await file.text());
			const { added, replaced } = merge(imported);
			toasts.success(`Imported ${imported.length} terms (${added} new, ${replaced} replaced).`);
		} catch (error) {
			const message = error instanceof CsvError ? error.message : String(error);
			toasts.error(`Could not import “${file.name}”.`, message);
		}
	}

	function onpick() {
		const file = fileInput.files?.[0];
		if (file) void importFile(file).finally(() => (fileInput.value = ''));
	}

	function exportCsv() {
		const blob = new Blob([glossaryToCsv(entries)], { type: 'text/csv;charset=utf-8' });
		const url = URL.createObjectURL(blob);
		const link = document.createElement('a');
		link.href = url;
		link.download = filename;
		link.click();
		setTimeout(() => URL.revokeObjectURL(url), 1000);
	}

	const cell = (index: number, column: string) => `glossary.${index}.${column}`;
</script>

<div class="glossary">
	<div class="row glossary-tools">
		<button class="btn btn-secondary btn-sm" onclick={add}>Add term</button>
		<button class="btn btn-ghost btn-sm" onclick={() => fileInput.click()}>Import CSV</button>
		<button class="btn btn-ghost btn-sm" onclick={exportCsv} disabled={entries.length === 0}>
			Export CSV
		</button>
		<input
			bind:this={fileInput}
			type="file"
			accept=".csv,text/csv"
			class="visually-hidden"
			tabindex="-1"
			aria-label="Glossary CSV file"
			onchange={onpick}
		/>
	</div>
	{#if entries.length === 0}
		<p class="empty">
			No terms yet. Add names and recurring terms so they are translated the same way every time.
		</p>
	{:else}
		<table class="table" bind:this={table}>
			<thead>
				<tr>
					<th scope="col">Term</th>
					<th scope="col">Translation</th>
					<th scope="col">Note</th>
					<th scope="col"><span class="visually-hidden">Actions</span></th>
				</tr>
			</thead>
			<tbody>
				{#each entries as entry, index (index)}
					<tr>
						{#each ['term', 'translation', 'note'] as const as column (column)}
							{@const error = errors[cell(index, column)]}
							<td>
								<input
									id="glossary-{index}-{column}"
									class="input"
									bind:value={entry[column]}
									aria-label="{column === 'term'
										? 'Term'
										: column === 'translation'
											? 'Translation'
											: 'Note'} {index + 1}"
									aria-invalid={!!error}
									aria-describedby={error ? `glossary-${index}-${column}-error` : undefined}
								/>
								{#if column === 'term' && entry.source === 'analyze'}
									<span class="from-analysis">From the analysis{entry.kind ? ` · ${entry.kind}` : ''}</span>
								{/if}
								{#if error}
									<p class="field-error" id="glossary-{index}-{column}-error">{error}</p>
								{/if}
							</td>
						{/each}
						<td class="actions">
							<button class="btn btn-ghost btn-sm" onclick={() => remove(index)}>
								Remove <span class="visually-hidden">{`term ${index + 1}`}</span>
							</button>
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
	{/if}
</div>

<style>
	.glossary {
		display: grid;
		gap: 0.75rem;
	}

	.table td {
		padding: 0.4rem 0.5rem;
	}

	.actions {
		width: 1%;
	}

	.from-analysis {
		display: block;
		margin-top: 0.2rem;
		font-size: var(--step--1);
		color: var(--accent);
	}
</style>
