<!--
	What the LLM review changed in a block: the earlier translation and the correction as a
	word diff (removed words struck through, added words underlined; formatting markers are
	left out).
-->
<script lang="ts">
	import type { RevisionOut } from '#lib/api/types.ts';
	import { stripPlaceholders } from '#lib/placeholders.ts';
	import { diffWords } from '#lib/quality.ts';

	let { revision }: { revision: RevisionOut } = $props();

	// Removed words are struck through, added ones underlined; unchanged text stays plain.
	const TAGS = { removed: 'del', added: 'ins', same: 'span' } as const;

	const parts = $derived(
		diffWords(stripPlaceholders(revision.old_text), stripPlaceholders(revision.new_text))
	);
</script>

<details class="revision">
	<summary>Corrected by the review</summary>
	<p class="diff" aria-label="Changes made by the review">
		{#each parts as part, index (index)}
			<svelte:element this={TAGS[part.kind]}>{part.text}</svelte:element>
		{/each}
	</p>
	<p class="muted small">
		Earlier translation: “{stripPlaceholders(revision.old_text)}”{#if revision.model}
			· {revision.model}{/if}
	</p>
</details>

<style>
	.revision {
		margin-top: 0.5rem;
		font-family: var(--font-ui);
		font-size: var(--step--1);
	}

	.revision summary {
		cursor: pointer;
		width: fit-content;
		color: var(--accent);
	}

	.diff {
		margin: 0.4rem 0 0.25rem;
		font-family: var(--font-book);
		font-size: var(--step-0);
		white-space: pre-wrap;
	}

	del {
		color: var(--danger);
		text-decoration: line-through;
	}

	ins {
		color: var(--ok);
		text-decoration: underline;
	}

	.small {
		font-size: var(--step--1);
	}
</style>
