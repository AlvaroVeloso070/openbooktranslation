<script lang="ts">
	import ReviewScreen from '#lib/components/ReviewScreen.svelte';
	import { current } from '#lib/stores/project.svelte.ts';

	const project = $derived(current.data!);
</script>

<svelte:head>
	<title>Review – {project.title}</title>
</svelte:head>

<div class="page page-wide">
	<div class="page-head">
		<div>
			<h1>Review</h1>
			<p>
				Read the translation next to the original and fix what needs fixing. Your edits are never overwritten
				by a run.
			</p>
		</div>
	</div>
	{#key project.slug}
		<ReviewScreen {project} refresh={() => current.refresh()} />
	{/key}
</div>

<style>
	.page-wide {
		max-width: none;
		padding-left: 1.75rem;
		padding-right: 1.75rem;
	}
</style>
