<script lang="ts">
	import ExportScreen from '#lib/components/ExportScreen.svelte';
	import { current } from '#lib/stores/project.svelte.ts';

	const project = $derived(current.data!);
</script>

<svelte:head>
	<title>Export – {project.title}</title>
</svelte:head>

<div class="page">
	<div class="page-head">
		<div>
			<h1>Export</h1>
			<p>Write the translated book. Edited blocks keep your edits.</p>
		</div>
	</div>
	{#key project.slug}
		<ExportScreen {project} />
	{/key}
</div>
