<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { HTMLButtonAttributes } from 'svelte/elements';
	import Spinner from './Spinner.svelte';

	interface Props extends HTMLButtonAttributes {
		variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
		size?: 'md' | 'sm';
		busy?: boolean;
		children: Snippet;
	}

	let {
		variant = 'secondary',
		size = 'md',
		busy = false,
		type = 'button',
		disabled = false,
		children,
		...rest
	}: Props = $props();
</script>

<button
	{type}
	class="btn btn-{variant} btn-{size}"
	disabled={disabled || busy}
	aria-busy={busy || undefined}
	{...rest}
>
	{#if busy}<Spinner />{/if}
	{@render children()}
</button>
