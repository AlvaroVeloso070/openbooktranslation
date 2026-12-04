<script lang="ts">
	import { toasts } from '#lib/stores/toasts.svelte.ts';
</script>

<div class="toaster" role="region" aria-label="Notifications">
	<div aria-live="polite" aria-atomic="false">
		{#each toasts.items.filter((t) => t.kind !== 'error') as toast (toast.id)}
			<div class="toast toast-{toast.kind}" role="status">
				<div class="toast-text">
					<p>{toast.message}</p>
					{#if toast.detail}<p class="toast-detail">{toast.detail}</p>{/if}
				</div>
				<button class="toast-close" aria-label="Dismiss" onclick={() => toasts.dismiss(toast.id)}>×</button>
			</div>
		{/each}
	</div>
	<div aria-live="assertive">
		{#each toasts.items.filter((t) => t.kind === 'error') as toast (toast.id)}
			<div class="toast toast-error" role="alert">
				<div class="toast-text">
					<p>{toast.message}</p>
					{#if toast.detail}<p class="toast-detail">{toast.detail}</p>{/if}
				</div>
				<button class="toast-close" aria-label="Dismiss" onclick={() => toasts.dismiss(toast.id)}>×</button>
			</div>
		{/each}
	</div>
</div>
