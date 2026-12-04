<!--
	Top bar engine status: the open project's engine and its last known health. Health is only
	checked when the user asks (a subscription engine's check sends one tiny request).
-->
<script lang="ts">
	import { app } from '#lib/stores/app.svelte.ts';
	import { current } from '#lib/stores/project.svelte.ts';
	import Spinner from './Spinner.svelte';

	const engineId = $derived(current.data?.engine.id ?? null);
	const engine = $derived(app.engine(engineId));
	const health = $derived(engineId ? app.engineHealth[engineId] : undefined);
	const checking = $derived(engineId ? !!app.checking[engineId] : false);

	const STATE: Record<string, string> = {
		ok: 'Ready',
		not_installed: 'Not installed',
		auth_required: 'Sign-in needed',
		error: 'Not available'
	};
</script>

<div class="engine-status">
	{#if app.override}
		<span class="dot dot-demo" aria-hidden="true"></span>
		<span>
			<strong>Fake engine</strong>
			<span class="muted">demo mode: every job runs on the built-in fake engine</span>
		</span>
	{:else if app.offline}
		<span class="dot dot-bad" aria-hidden="true"></span>
		<span>
			<strong>Server unreachable</strong> <span class="muted">is <code>obt serve</code> running?</span>
		</span>
	{:else if engineId}
		<span class="dot dot-{health?.status ?? 'unknown'}" aria-hidden="true"></span>
		<span>
			<strong>{engine?.display_name ?? engineId}</strong>
			<span class="muted">{health ? STATE[health.status] : 'Not checked yet'}</span>
		</span>
		<button
			class="btn btn-ghost btn-sm"
			onclick={() => app.checkEngine(engineId)}
			disabled={checking}
			aria-busy={checking}
		>
			{#if checking}<Spinner />{/if}
			Check engine
		</button>
	{:else}
		<span class="muted">Open a book to see its engine</span>
	{/if}
</div>

<style>
	.engine-status {
		display: flex;
		align-items: center;
		gap: 0.6rem;
		font-size: var(--step--1);
	}

	.dot {
		width: 0.6rem;
		height: 0.6rem;
		border-radius: 50%;
		background: var(--ink-faint);
		flex: none;
	}

	.dot-ok {
		background: var(--ok);
	}

	.dot-demo {
		background: var(--accent);
	}

	.dot-auth_required,
	.dot-not_installed {
		background: var(--warn);
	}

	.dot-error,
	.dot-bad {
		background: var(--danger);
	}

	.dot-unknown {
		background: transparent;
		border: 2px solid var(--ink-faint);
	}
</style>
