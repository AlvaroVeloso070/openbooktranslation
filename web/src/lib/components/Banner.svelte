<script lang="ts">
	import type { Snippet } from 'svelte';

	interface Props {
		tone?: 'info' | 'warn' | 'danger' | 'ok';
		title: string;
		children?: Snippet;
		actions?: Snippet;
	}

	let { tone = 'info', title, children, actions }: Props = $props();
</script>

<section class="banner banner-{tone}" role={tone === 'danger' || tone === 'warn' ? 'alert' : 'status'}>
	<div class="banner-body">
		<h2 class="banner-title">{title}</h2>
		{#if children}<div class="banner-text">{@render children()}</div>{/if}
	</div>
	{#if actions}<div class="banner-actions">{@render actions()}</div>{/if}
</section>
