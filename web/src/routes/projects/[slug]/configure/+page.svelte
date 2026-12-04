<script lang="ts">
	import { beforeNavigate, goto } from '$app/navigation';
	import Button from '#lib/components/Button.svelte';
	import ConfigForm from '#lib/components/ConfigForm.svelte';
	import Modal from '#lib/components/Modal.svelte';
	import { current } from '#lib/stores/project.svelte.ts';

	const project = $derived(current.data!);
	let dirty = $state(false);
	let leaveTo = $state<URL | null>(null);
	let confirmOpen = $state(false);
	let leaving = false;

	$effect(() => {
		current.dirty = dirty;
	});

	beforeNavigate((navigation) => {
		if (!dirty || leaving) return;
		if (navigation.type === 'leave') {
			// Closing the tab or leaving the app: the browser asks.
			navigation.cancel();
			return;
		}
		navigation.cancel();
		leaveTo = navigation.to?.url ?? null;
		confirmOpen = true;
	});

	function discardAndLeave() {
		const target = leaveTo;
		leaving = true;
		confirmOpen = false;
		dirty = false;
		current.dirty = false;
		if (target) void goto(target.pathname + target.search);
	}
</script>

<svelte:head>
	<title>Configure – {project.title}</title>
</svelte:head>

<div class="page">
	<div class="page-head">
		<div>
			<h1>Configure</h1>
			<p>Choose the languages, the engine and how the book is translated.</p>
		</div>
	</div>
	{#key project.slug}
		<ConfigForm {project} bind:dirty onsaved={() => current.refresh()} />
	{/key}
</div>

<Modal bind:open={confirmOpen} title="Leave without saving?">
	<p>Your changes to the settings and the glossary have not been saved.</p>
	{#snippet actions()}
		<Button onclick={() => (confirmOpen = false)}>Stay here</Button>
		<Button variant="danger" onclick={discardAndLeave}>Discard changes</Button>
	{/snippet}
</Modal>
