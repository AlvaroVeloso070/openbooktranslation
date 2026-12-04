<script lang="ts">
	import { page } from '$app/state';
	import { current } from '#lib/stores/project.svelte.ts';
	import { untrack } from 'svelte';
	import type { LayoutProps } from './$types';

	let { children }: LayoutProps = $props();
	const slug = $derived(page.params.slug ?? '');

	$effect(() => {
		const target = slug;
		untrack(() => void current.open(target));
	});
</script>

{#if current.slug === slug && current.data}
	{@render children()}
{:else if current.error}
	<div class="page">
		<h1>Book not found</h1>
		<p class="muted" style="margin-top: 0.5rem">{current.error}</p>
		<p style="margin-top: 1rem"><a href="/">Back to the library</a></p>
	</div>
{:else}
	<div class="page"><p class="muted">Loading the book…</p></div>
{/if}
