<script lang="ts">
	import PreviewScreen from '#lib/components/PreviewScreen.svelte';
	import { current } from '#lib/stores/project.svelte.ts';

	const project = $derived(current.data!);
</script>

<svelte:head>
	<title>Preview – {project.title}</title>
</svelte:head>

<div class="page">
	<div class="page-head">
		<div>
			<h1>Preview</h1>
			<p>Read the book as a reader will see it: the original, or your latest export.</p>
		</div>
	</div>
	{#key project.slug}
		<PreviewScreen {project} />
	{/key}
</div>
