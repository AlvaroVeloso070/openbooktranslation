<!-- Text where `backticked` parts are shown as code (engine setup hints use them). -->
<script lang="ts">
	let { text }: { text: string } = $props();
	const parts = $derived(text.split('`'));
</script>

{#each parts as part, i (i)}{#if i % 2 === 1}<code>{part}</code>{:else}{part}{/if}{/each}
