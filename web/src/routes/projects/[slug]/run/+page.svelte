<script lang="ts">
	import RunScreen from '#lib/components/RunScreen.svelte';
	import { languagePair } from '#lib/format.ts';
	import { current } from '#lib/stores/project.svelte.ts';

	const project = $derived(current.data!);
</script>

<svelte:head>
	<title>Run – {project.title}</title>
</svelte:head>

<div class="page">
	<div class="page-head">
		<div>
			<h1>Run</h1>
			<p>{languagePair(project.source_language, project.target_language)}. Progress updates live.</p>
		</div>
	</div>
	{#key project.slug}
		<RunScreen {project} refresh={() => current.refresh()} />
	{/key}
</div>
