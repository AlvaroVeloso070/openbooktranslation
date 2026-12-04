<!--
	A labelled form field: the control comes as a snippet that receives the ids to use, so the
	label, hint and error message are always connected (for/aria-describedby/aria-invalid).
-->
<script lang="ts">
	import type { Snippet } from 'svelte';

	interface Props {
		id: string;
		label: string;
		hint?: string;
		error?: string | null;
		children: Snippet<[{ id: string; describedby: string | undefined; invalid: boolean }]>;
	}

	let { id, label, hint, error = null, children }: Props = $props();
	const hintId = $derived(`${id}-hint`);
	const errorId = $derived(`${id}-error`);
	const describedby = $derived(
		[hint ? hintId : null, error ? errorId : null].filter(Boolean).join(' ') || undefined
	);
</script>

<div class="field" class:has-error={!!error}>
	<label for={id}>{label}</label>
	{@render children({ id, describedby, invalid: !!error })}
	{#if hint}<p class="field-hint" id={hintId}>{hint}</p>{/if}
	{#if error}<p class="field-error" id={errorId}>{error}</p>{/if}
</div>
