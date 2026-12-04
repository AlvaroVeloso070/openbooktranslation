<!--
	A modal dialog on the native <dialog> (focus is trapped and Escape closes it).
	Open it by setting `open`; `onclose` runs when it closes for any reason.
-->
<script lang="ts">
	import type { Snippet } from 'svelte';

	interface Props {
		open: boolean;
		title: string;
		onclose?: () => void;
		children: Snippet;
		actions?: Snippet;
	}

	let { open = $bindable(), title, onclose, children, actions }: Props = $props();
	let dialog: HTMLDialogElement;
	const titleId = `modal-${Math.random().toString(36).slice(2, 9)}`;

	$effect(() => {
		if (open && !dialog.open) dialog.showModal();
		else if (!open && dialog.open) dialog.close();
	});

	function closed() {
		open = false;
		onclose?.();
	}
</script>

<dialog bind:this={dialog} class="modal" aria-labelledby={titleId} onclose={closed}>
	<h2 id={titleId} class="modal-title">{title}</h2>
	<div class="modal-body">{@render children()}</div>
	{#if actions}<div class="modal-actions">{@render actions()}</div>{/if}
</dialog>
