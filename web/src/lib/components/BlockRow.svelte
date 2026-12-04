<!--
	One block of the Review table: the original, the translation (or the chip editor while
	editing), its status, its QA findings and review correction, and Edit / Retranslate / Undo.
-->
<script lang="ts">
	import { ApiError, api } from '#lib/api/client.ts';
	import type { BlockOut, PlaceholderProblem } from '#lib/api/types.ts';
	import { blockNumber } from '#lib/format.ts';
	import { describeProblem, validate } from '#lib/placeholders.ts';
	import { CHECK_LABELS, SEVERITY_TONE } from '#lib/quality.ts';
	import { toasts } from '#lib/stores/toasts.svelte.ts';
	import { tick } from 'svelte';
	import Button from './Button.svelte';
	import ChipEditor from './ChipEditor.svelte';
	import Badge from './Badge.svelte';
	import MarkedText from './MarkedText.svelte';
	import RevisionDiff from './RevisionDiff.svelte';
	import Spinner from './Spinner.svelte';
	import StatusBadge from './StatusBadge.svelte';

	interface Props {
		slug: string;
		block: BlockOut;
		active: boolean;
		onchange: (block: BlockOut) => void;
		onactivate: () => void;
		/** Asks the user to confirm replacing a manual edit; resolves to their answer. */
		confirmOverwrite: () => Promise<boolean>;
	}

	let { slug, block, active, onchange, onactivate, confirmOverwrite }: Props = $props();

	let editing = $state(false);
	let draft = $state('');
	let saving = $state(false);
	let retranslating = $state(false);
	let serverProblems = $state<PlaceholderProblem[]>([]);
	let undo = $state<{ text: string } | null>(null);
	let row: HTMLTableRowElement;
	let editor = $state<ChipEditor>();

	const problems = $derived(editing ? validate(draft, block.spans) : []);
	const shown = $derived(serverProblems.length > 0 ? serverProblems : problems);
	const problemsId = $derived(`problems-${block.id}`);

	export async function edit() {
		draft = block.translation ?? block.source;
		serverProblems = [];
		editing = true;
		onactivate();
		await tick();
		editor?.focus();
	}

	export function cancel() {
		editing = false;
		serverProblems = [];
		row?.focus();
	}

	export async function save() {
		if (!editing || saving) return;
		if (problems.length > 0) {
			toasts.error('Fix the formatting markers before saving.');
			return;
		}
		saving = true;
		try {
			const previous = block.translation;
			const updated = await api.editBlock(slug, block.id, draft, { toast: false });
			undo = previous != null && previous !== draft ? { text: previous } : null;
			editing = false;
			serverProblems = [];
			onchange(updated);
			toasts.success('Saved.');
			await tick();
			row?.focus();
		} catch (error) {
			if (error instanceof ApiError && error.problems.length > 0) serverProblems = error.problems;
			else if (error instanceof ApiError) toasts.error(error.message, error.hint ?? undefined);
		} finally {
			saving = false;
		}
	}

	export async function retranslate() {
		if (retranslating || editing) return;
		let force = false;
		if (block.status === 'edited') {
			if (!(await confirmOverwrite())) return;
			force = true;
		}
		retranslating = true;
		const previous = block.translation;
		try {
			const result = await api.retranslate(slug, block.id, force);
			undo = previous != null && previous !== result.block.translation ? { text: previous } : null;
			onchange(result.block);
			toasts.success(`Block ${blockNumber(block.id) + 1} translated again.`);
		} catch {
			// The toast carries the server's message (rate limit, sign-in, job running, ...).
		} finally {
			retranslating = false;
		}
	}

	export async function undoChange() {
		if (!undo) return;
		try {
			const restored = await api.editBlock(slug, block.id, undo.text);
			undo = null;
			onchange(restored);
			toasts.info('Restored the previous translation.');
		} catch {
			// toast shown
		}
	}

	export function focus() {
		row?.focus();
	}

	function onkeydown(event: KeyboardEvent) {
		if (event.target !== row) return;
		if (event.key === 'Enter' && !event.altKey) {
			event.preventDefault();
			void edit();
		}
	}
</script>

<tr
	bind:this={row}
	class="block-row"
	class:active
	class:editing
	tabindex={active ? 0 : -1}
	aria-label="Block {blockNumber(block.id) + 1}, {block.status}"
	data-block={block.id}
	onfocusin={onactivate}
	{onkeydown}
>
	<td class="meta">
		<span class="seq num">{blockNumber(block.id) + 1}</span>
		<StatusBadge status={block.status} />
		{#if block.findings.length > 0}
			<span class="qa-count"><Badge tone="warn">QA {block.findings.length}</Badge></span>
		{/if}
	</td>
	<td class="source book-text"><MarkedText text={block.source} spans={block.spans} /></td>
	<td class="target book-text">
		{#if editing}
			<ChipEditor
				bind:this={editor}
				value={draft}
				spans={block.spans}
				label="Translation of block {blockNumber(block.id) + 1}"
				describedby={shown.length ? problemsId : undefined}
				invalid={shown.length > 0}
				oninput={(text) => {
					draft = text;
					serverProblems = [];
				}}
				onsubmit={save}
				oncancel={cancel}
			/>
			{#if shown.length}
				<ul class="problems" id={problemsId}>
					{#each shown as problem (problem.kind + problem.n)}
						<li>{describeProblem(problem, block.spans)}</li>
					{/each}
				</ul>
			{/if}
			<div class="row tools">
				<Button size="sm" variant="primary" busy={saving} disabled={problems.length > 0} onclick={save}>
					Save
				</Button>
				<Button size="sm" onclick={cancel}>Cancel</Button>
				<span class="muted keys"><kbd>Ctrl</kbd>+<kbd>Enter</kbd> saves, <kbd>Esc</kbd> cancels</span>
			</div>
		{:else}
			{#if retranslating}
				<span class="muted row working"><Spinner label="Translating" /> Translating again…</span>
			{:else if block.translation != null}
				<MarkedText text={block.translation} spans={block.spans} />
			{:else}
				<span class="muted not-yet">Not translated yet</span>
			{/if}
			{#if block.status === 'failed' && block.error}
				<p class="block-error">{block.error}</p>
			{/if}
			{#if block.findings.length > 0}
				<ul class="findings" aria-label="Quality findings">
					{#each block.findings as finding (finding.id)}
						<li>
							<Badge tone={SEVERITY_TONE[finding.severity]}>{CHECK_LABELS[finding.check]}</Badge>
							{finding.message}
						</li>
					{/each}
				</ul>
			{/if}
			{#if block.revision}
				<RevisionDiff revision={block.revision} />
			{/if}
			<div class="row tools">
				<Button size="sm" onclick={edit}>Edit</Button>
				<Button size="sm" variant="ghost" busy={retranslating} onclick={retranslate}>Retranslate</Button>
				{#if undo}<Button size="sm" variant="ghost" onclick={undoChange}>Undo</Button>{/if}
			</div>
		{/if}
	</td>
</tr>

<style>
	.block-row {
		content-visibility: auto;
		contain-intrinsic-size: auto 6rem;
	}

	.block-row:focus-visible {
		outline: 2px solid var(--focus);
		outline-offset: -2px;
	}

	.block-row.active td {
		background: color-mix(in srgb, var(--accent-wash) 45%, var(--leaf));
	}

	.block-row.editing td {
		background: var(--accent-wash);
	}

	.meta {
		width: 7.5rem;
	}

	.meta .seq {
		display: block;
		color: var(--ink-faint);
		font-size: var(--step--1);
		margin-bottom: 0.3rem;
	}

	.source,
	.target {
		width: 50%;
	}

	.tools {
		margin-top: 0.5rem;
		gap: 0.35rem;
		flex-wrap: wrap;
		font-family: var(--font-ui);
	}

	.working {
		font-family: var(--font-ui);
		font-size: var(--step--1);
	}

	.not-yet {
		font-family: var(--font-ui);
		font-size: var(--step--1);
	}

	.block-error {
		margin-top: 0.4rem;
		font-family: var(--font-ui);
		font-size: var(--step--1);
		color: var(--danger);
	}

	.qa-count {
		display: block;
		margin-top: 0.3rem;
	}

	.findings {
		list-style: none;
		margin: 0.5rem 0 0;
		padding: 0;
		display: grid;
		gap: 0.3rem;
		font-family: var(--font-ui);
		font-size: var(--step--1);
		color: var(--ink-soft);
	}

	.problems {
		margin: 0.5rem 0 0;
		padding-left: 1.1rem;
		font-family: var(--font-ui);
		font-size: var(--step--1);
		color: var(--danger);
	}

	.keys {
		font-size: var(--step--1);
	}
</style>
